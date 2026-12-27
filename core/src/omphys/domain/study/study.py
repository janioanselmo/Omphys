"""Studies and their steps."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum

from omphys.domain.shared import Identifier, InvariantViolationError, Quantity
from omphys.domain.study.adaptive import AdaptiveStepping
from omphys.domain.study.settings import (
    CouplingSettings,
    CouplingStrategy,
    EigenSolverSettings,
    LinearSolver,
    SolverSettings,
    TimeScheme,
    TimeSpan,
)


def _check_unique_physics(physics: tuple[Identifier, ...], step: str) -> None:
    repeated = sorted(str(p) for p, count in Counter(physics).items() if count > 1)
    if repeated:
        msg = f"{step} step lists physics more than once: {', '.join(repeated)}"
        raise InvariantViolationError(msg)


@dataclass(frozen=True, slots=True)
class Stationary:
    """Steady-state step: solve without time derivatives.

    Parameters
    ----------
    physics : tuple of Identifier, optional
        Labels of the physics setups to solve; empty means all of them. Their
        order is the order in which the physics of a coupled group are swept
        (ADR 0018).
    solver : SolverSettings, optional
        Solver settings.
    coupling_strategy : CouplingStrategy or None, optional
        How the coupled groups of this step are solved; ``None`` (the default)
        takes the study's.
    coupling : CouplingSettings, optional
        Settings of the segregated loop (ADR 0018).
    """

    physics: tuple[Identifier, ...] = ()
    solver: SolverSettings = field(default_factory=SolverSettings)
    coupling_strategy: CouplingStrategy | None = None
    coupling: CouplingSettings = field(default_factory=CouplingSettings)

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "physics", tuple(self.physics))
        _check_unique_physics(self.physics, "stationary")


@dataclass(frozen=True, slots=True)
class Transient:
    """Time-dependent step, with a fixed or an adaptive time step.

    Parameters
    ----------
    span : TimeSpan
        Start, end and step. With ``adaptive`` the step is the output interval:
        ``span.times`` are the output instants, hit exactly, and the controller
        chooses the time steps between them (ADR 0023).
    physics : tuple of Identifier, optional
        Labels of the physics setups to solve; empty means all of them.
    scheme : TimeScheme, optional
        Backward Euler by default.
    solver : SolverSettings, optional
        Solver settings.
    output_every : int, optional
        Write results every this many instants of ``span.times``; at least 1.
    adaptive : AdaptiveStepping, optional
        Adaptive time stepping; ``None`` (the default) keeps the fixed step.
    coupling_strategy : CouplingStrategy or None, optional
        How the coupled groups of this step are solved; ``None`` (the default)
        takes the study's.
    coupling : CouplingSettings, optional
        Settings of the segregated loop, which iterates inside each time step
        (ADR 0018).
    spectral_radius : float, optional
        Spectral radius at infinite frequency, ``rho_inf`` in [0, 1], of the
        generalized-alpha scheme of second-order fields (ADR 0028); 0.8 by
        default. 1 conserves the energy (average acceleration); smaller values
        damp the high, mesh-dependent frequencies. Not used by first-order fields.

    Raises
    ------
    InvariantViolationError
        If ``output_every`` is not a positive integer, a physics repeats,
        ``spectral_radius`` is outside [0, 1], or the adaptive ``min_step`` or
        ``initial_step`` exceeds the output interval.
    """

    span: TimeSpan
    physics: tuple[Identifier, ...] = ()
    scheme: TimeScheme = TimeScheme.BACKWARD_EULER
    solver: SolverSettings = field(default_factory=SolverSettings)
    output_every: int = 1
    adaptive: AdaptiveStepping | None = None
    coupling_strategy: CouplingStrategy | None = None
    coupling: CouplingSettings = field(default_factory=CouplingSettings)
    spectral_radius: float = 0.8

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "physics", tuple(self.physics))
        _check_unique_physics(self.physics, "transient")
        radius = self.spectral_radius
        if type(radius) not in (int, float) or not 0.0 <= radius <= 1.0:
            msg = f"spectral_radius must be a number in [0, 1], got {radius!r}"
            raise InvariantViolationError(msg)
        if type(self.output_every) is not int or self.output_every < 1:
            msg = f"output_every must be a positive integer, got {self.output_every!r}"
            raise InvariantViolationError(msg)
        if self.adaptive is None:
            return
        interval = self.span.step
        for name in ("min_step", "initial_step"):
            value = getattr(self.adaptive, name)
            if value is not None and value.si_value > interval.si_value:
                msg = f"adaptive {name} ({value}) exceeds span.step ({interval})"
                raise InvariantViolationError(msg)


class Normalization(Enum):
    """How the mode shapes of an eigenvalue step are scaled (ADR 0028).

    Attributes
    ----------
    MASS
        ``phi^T M phi = 1`` with the formulation's mass matrix (the default):
        the scaling modal masses and participation factors need. A
        displacement mode is then in 1/sqrt(kg).
    MAX
        The largest nodal value (over every component) is 1: easy to read.
    """

    MASS = "mass"
    MAX = "max"
    STIFFNESS = "stiffness"
    """``phi^T K phi = 1`` with the stiffness: buckling steps only (ADR 0051)."""


class Prestress(Enum):
    """Initial stress of an eigenfrequency step (ADR 0051, section 3).

    Attributes
    ----------
    NONE
        The stiffness of the unloaded body (the default).
    PREVIOUS
        The stiffness about the previous step's solution of the physics, with
        its geometric stiffness, or the tangent of a nonlinear physics at that
        solution (prestressed modes; ADR 0051, PR 4).
    """

    NONE = "none"
    PREVIOUS = "previous"


def _check_modes(step: Eigenfrequency | Eigenvalue | Buckling, kind: str) -> None:
    """Validate what both eigenvalue steps share."""
    object.__setattr__(step, "physics", tuple(step.physics))
    _check_unique_physics(step.physics, kind)
    if type(step.modes) is not int or step.modes < 1:
        msg = f"{kind} modes must be a positive integer, got {step.modes!r}"
        raise InvariantViolationError(msg)
    if step.solver.linear_solver is not LinearSolver.DIRECT:
        msg = (
            f"{kind} steps use shift-and-invert with a direct solver (MUMPS); an iterative "
            "eigensolver (LOBPCG) comes later (ADR 0028)"
        )
        raise InvariantViolationError(msg)


@dataclass(frozen=True, slots=True)
class Eigenfrequency:
    """Natural frequencies and mode shapes of second-order physics (ADR 0028).

    Solves ``K phi = omega^2 M phi`` for the ``modes`` eigenvalues closest to
    ``(2 pi around)^2`` with the stiffness ``K`` of the stationary forms and the
    mass ``M`` of the formulation (inertia). Loads, sources and the values of
    Dirichlet conditions are ignored (a homogeneous problem); Robin terms stay
    in ``K``. A mode shape is not a state: the next step starts from the fields
    of the steps before this one.

    Parameters
    ----------
    modes : int, optional
        Number of modes wanted; 6 by default.
    around : Quantity, optional
        Frequency the modes are sought around (the shift of shift-and-invert),
        in Hz; 0 Hz (the lowest modes) by default.
    normalization : Normalization, optional
        Scaling of the mode shapes; mass by default.
    physics : tuple of Identifier, optional
        Labels of the physics setups; empty means all of them. Each must have
        second-order fields (``FieldVariable.time_order == 2``).
    solver : SolverSettings, optional
        Only the direct solver is offered.
    coupling_strategy : CouplingStrategy or None, optional
        Kept for the shape every step shares; coupled groups are refused.
    coupling : CouplingSettings, optional
        As ``coupling_strategy``.
    eigensolver : EigenSolverSettings, optional
        Tolerance, iteration limit and raw options of the eigensolver
        (ADR 0051, section 5); the model file gives them under ``solver``.
    prestress : Prestress, optional
        Initial stress; none by default (ADR 0051, section 3). With
        ``previous``, ``K`` becomes ``K + K_sigma`` (or the tangent of a
        nonlinear physics) about the physics' solution of an earlier step,
        which the model requires.
    damped : bool, optional
        Give each mode the damped eigenvalue that the physics' Rayleigh damping leads to
        (ADR 0051); false by default: the undamped modes. A damping of the equation itself
        (a ``pde`` with ``damping``) does not wait for it.

    Raises
    ------
    InvariantViolationError
        If ``modes`` is not a positive integer, a physics repeats, the solver
        is iterative, ``around`` is negative, the normalisation is
        ``stiffness`` or ``damped`` comes with a prestress.
    UnitError
        If ``around`` is not a frequency.
    """

    modes: int = 6
    around: Quantity = field(default_factory=lambda: Quantity.of(0, "Hz"))
    normalization: Normalization = Normalization.MASS
    physics: tuple[Identifier, ...] = ()
    solver: SolverSettings = field(default_factory=SolverSettings)
    coupling_strategy: CouplingStrategy | None = None
    coupling: CouplingSettings = field(default_factory=CouplingSettings)
    eigensolver: EigenSolverSettings = field(default_factory=EigenSolverSettings)
    prestress: Prestress = Prestress.NONE
    damped: bool = False

    def __post_init__(self) -> None:
        """Validate the invariants."""
        _check_modes(self, "eigenfrequency")
        _check_mass_normalization(self, "eigenfrequency")
        self.around.require_dimension("Hz", name="eigenfrequency around")
        if self.around.si_value < 0:
            msg = f"eigenfrequency around must not be negative, got {self.around}"
            raise InvariantViolationError(msg)
        if self.damped and self.prestress is not Prestress.NONE:
            msg = (
                "eigenfrequency damped: true does not take prestress: previous yet (ADR 0051); "
                "without damped the step gives the undamped modes about that state"
            )
            raise InvariantViolationError(msg)

    @property
    def time_order(self) -> int:
        """Time order of the fields this step accepts: 2."""
        return 2

    @property
    def target(self) -> float:
        """The shift as an eigenvalue, ``(2 pi f)^2``, in 1/s^2."""
        return (2 * math.pi * self.around.si_value) ** 2


@dataclass(frozen=True, slots=True)
class Eigenvalue:
    """Decay rates and modes of first-order physics (ADR 0028).

    Solves ``K phi = lambda M phi`` for the ``modes`` eigenvalues closest to
    ``around``, where ``M`` multiplies ``du/dt``: the field decays as
    ``phi exp(-lambda t)``, with the time constant ``1/lambda``. Loads,
    sources and the values of Dirichlet conditions are ignored; Robin terms
    (convection) stay in ``K``. A mode is not a state, as in
    :class:`Eigenfrequency`.

    Parameters
    ----------
    modes : int, optional
        Number of modes wanted; 6 by default.
    around : Quantity, optional
        Decay rate the modes are sought around, in 1/s; 0 1/s by default.
    normalization : Normalization, optional
        Scaling of the modes; mass by default.
    physics : tuple of Identifier, optional
        Labels of the physics setups; empty means all of them. Each must have
        first-order fields and a time derivative (not quasi-static).
    solver, coupling_strategy, coupling, eigensolver
        As in :class:`Eigenfrequency`.

    Raises
    ------
    InvariantViolationError
        If ``modes`` is not a positive integer, a physics repeats or the solver
        is iterative.
    UnitError
        If ``around`` is not a rate (1/s).
    """

    modes: int = 6
    around: Quantity = field(default_factory=lambda: Quantity.of(0, "1/s"))
    normalization: Normalization = Normalization.MASS
    physics: tuple[Identifier, ...] = ()
    solver: SolverSettings = field(default_factory=SolverSettings)
    coupling_strategy: CouplingStrategy | None = None
    coupling: CouplingSettings = field(default_factory=CouplingSettings)
    eigensolver: EigenSolverSettings = field(default_factory=EigenSolverSettings)

    def __post_init__(self) -> None:
        """Validate the invariants."""
        _check_modes(self, "eigenvalue")
        _check_mass_normalization(self, "eigenvalue")
        self.around.require_dimension("1/s", name="eigenvalue around")

    @property
    def time_order(self) -> int:
        """Time order of the fields this step accepts: 1."""
        return 1

    @property
    def target(self) -> float:
        """The shift as an eigenvalue, in 1/s."""
        return self.around.si_value


@dataclass(frozen=True, slots=True)
class Buckling:
    """Linear buckling load factors and modes (ADR 0051, section 3).

    Solves ``K phi = -lambda K_sigma phi``, where ``K`` is the stiffness of the
    stationary forms and ``K_sigma`` the geometric stiffness of the stress of
    the previous step's solution (the reference load): the reference loads
    times ``lambda`` buckle the body. The ``modes`` smallest positive factors
    are reported, then the negative ones found below the largest of them
    (buckling under the reversed load, flagged). A mode is not a state, as in
    :class:`Eigenfrequency`.

    Parameters
    ----------
    modes : int, optional
        Number of load factors wanted; 4 by default.
    normalization : Normalization, optional
        Scaling of the modes: ``max`` (the default) or ``stiffness``
        (``phi^T K phi = 1``).
    physics : tuple of Identifier, optional
        Labels of the physics setups; empty means all of them. Each must be
        solved by an earlier step of the study and offer a geometric stiffness.
    solver, coupling_strategy, coupling, eigensolver
        As in :class:`Eigenfrequency`.

    Raises
    ------
    InvariantViolationError
        If ``modes`` is not a positive integer, a physics repeats, the solver
        is iterative or the normalisation is ``mass``.
    """

    modes: int = 4
    normalization: Normalization = Normalization.MAX
    physics: tuple[Identifier, ...] = ()
    solver: SolverSettings = field(default_factory=SolverSettings)
    coupling_strategy: CouplingStrategy | None = None
    coupling: CouplingSettings = field(default_factory=CouplingSettings)
    eigensolver: EigenSolverSettings = field(default_factory=EigenSolverSettings)

    def __post_init__(self) -> None:
        """Validate the invariants."""
        _check_modes(self, "buckling")
        if self.normalization is Normalization.MASS:
            msg = "buckling normalization must be max or stiffness (a buckling mode has no mass)"
            raise InvariantViolationError(msg)


def _check_mass_normalization(step: Eigenfrequency | Eigenvalue, kind: str) -> None:
    """Refuse the stiffness normalisation, which only buckling steps use."""
    if step.normalization is Normalization.STIFFNESS:
        msg = f"{kind} normalization must be mass or max (stiffness is for buckling steps)"
        raise InvariantViolationError(msg)


EigenStep = Eigenfrequency | Eigenvalue | Buckling
"""A step that solves an eigenvalue problem instead of marching (ADR 0028, ADR 0051)."""

Step = Stationary | Transient | Eigenfrequency | Eigenvalue | Buckling
"""One step of a study."""


@dataclass(frozen=True, slots=True)
class Study:
    """A sequence of steps solved in order; each step starts from the previous result.

    Parameters
    ----------
    name : Identifier
        Name of the study in the model.
    steps : tuple of Step
        At least one step.
    coupling_strategy : CouplingStrategy, optional
        Segregated (default, ADR 0018) or monolithic.

    Raises
    ------
    InvariantViolationError
        If there is no step.
    """

    name: Identifier
    steps: tuple[Step, ...]
    coupling_strategy: CouplingStrategy = CouplingStrategy.SEGREGATED

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "steps", tuple(self.steps))
        if not self.steps:
            msg = f"study {self.name} needs at least one step"
            raise InvariantViolationError(msg)

    def strategy_of(self, step: Step) -> CouplingStrategy:
        """Return how the coupled groups of a step are solved: its own strategy or the study's."""
        return step.coupling_strategy or self.coupling_strategy
