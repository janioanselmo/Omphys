"""Value objects that say how a study is solved: time span, schemes and solver settings."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from enum import Enum

from omphys.domain.shared import Identifier, InvariantViolationError, Quantity

_RELATIVE_SLACK = 1e-9


@dataclass(frozen=True, slots=True)
class TimeSpan:
    """Time interval of a transient step, with a fixed time step.

    Parameters
    ----------
    end : Quantity
        Final time, in s.
    step : Quantity
        Time step, in s; positive and not longer than the interval.
    start : Quantity, optional
        Initial time, in s; 0 s by default.

    Raises
    ------
    UnitError
        If a value is not a time.
    InvariantViolationError
        If ``end <= start``, or the step is not positive or exceeds the interval.
    """

    end: Quantity
    step: Quantity
    start: Quantity = field(default_factory=lambda: Quantity.of(0, "s"))

    def __post_init__(self) -> None:
        """Validate the invariants."""
        for name in ("start", "end", "step"):
            getattr(self, name).require_dimension("s", name=f"time span {name}")
        if self.end.si_value <= self.start.si_value:
            msg = f"time span end ({self.end}) must be after start ({self.start})"
            raise InvariantViolationError(msg)
        if self.step.si_value <= 0:
            msg = f"time step must be positive, got {self.step}"
            raise InvariantViolationError(msg)
        if self.step.si_value > self.duration * (1 + _RELATIVE_SLACK):
            msg = f"time step ({self.step}) exceeds the time span ({self.duration:g} s)"
            raise InvariantViolationError(msg)

    @property
    def duration(self) -> float:
        """Length of the interval, in s."""
        return self.end.si_value - self.start.si_value

    @property
    def number_of_steps(self) -> int:
        """Number of steps to reach ``end``; the last one may be shorter."""
        return max(1, math.ceil(self.duration / self.step.si_value * (1 - _RELATIVE_SLACK)))

    @property
    def times(self) -> tuple[float, ...]:
        """Instants of the step, in s: start, start + step, ..., end.

        There are ``number_of_steps + 1`` instants; the last interval may be
        shorter than ``step`` so that the step ends exactly at ``end``.
        """
        start, step = self.start.si_value, self.step.si_value
        inner = tuple(start + k * step for k in range(self.number_of_steps))
        return (*inner, self.end.si_value)


class TimeScheme(Enum):
    """Time integration scheme of a transient step.

    Attributes
    ----------
    BACKWARD_EULER
        First order, unconditionally stable, damps oscillations. The default.
    CRANK_NICOLSON
        Second order. The first two steps are each taken as two backward Euler
        half-steps (Rannacher start-up), which damps the oscillations that sharp
        initial data would otherwise cause and keeps the second order.
    BDF2
        Second order, one solve per step, damps the high frequencies; its first step
        is backward Euler. For physics that solve several fields together, one of
        them algebraic (the pressure of a flow, ADR 0033).
    GENERALIZED_ALPHA
        Generalized-alpha (Chung and Hulbert, 1993), second order, with numerical
        dissipation of the high frequencies set by ``Transient.spectral_radius``;
        for fields with a second time derivative (ADR 0028), which always use
        it whatever the step's scheme.
    """

    BACKWARD_EULER = "backward_euler"
    CRANK_NICOLSON = "crank_nicolson"
    BDF2 = "bdf2"
    GENERALIZED_ALPHA = "generalized_alpha"


SEVERAL_FIELDS_SCHEMES = (TimeScheme.BACKWARD_EULER, TimeScheme.BDF2)
"""Schemes of a physics that solves several fields together (ADR 0033)."""


class LinearSolver(Enum):
    """Kind of linear solver.

    Attributes
    ----------
    DIRECT
        LU factorisation (MUMPS). Robust; memory grows fast with problem size.
    ITERATIVE
        Krylov method with a preconditioner. Scales to large problems. For the
        block system of a monolithic coupled group, ``FIELDSPLIT`` with its defaults.
    FIELDSPLIT
        For the block system of a monolithic coupled group: GMRES preconditioned
        by blocks, one per physics (PETSc ``PCFIELDSPLIT``, see
        :class:`FieldSplitSettings`). A physics of the step solved on its own
        uses the iterative solver.
    """

    DIRECT = "direct"
    ITERATIVE = "iterative"
    FIELDSPLIT = "fieldsplit"


class LineSearch(Enum):
    """How far Newton's method goes along each step (PETSc ``SNESLineSearch``).

    Attributes
    ----------
    BACKTRACKING
        The full step, shortened until the residual norm falls enough (``bt``).
        A solve stops if no length lowers it.
    BASIC
        Always the full step (``basic``): the residual may rise on the way.
        For problems whose residual norm is a poor guide, such as fast
        reactions close to equilibrium.
    """

    BACKTRACKING = "backtracking"
    BASIC = "basic"


class FieldSplitType(Enum):
    """How the blocks of a field-split preconditioner are combined (PETSc ``PCFIELDSPLIT``).

    Attributes
    ----------
    ADDITIVE
        Block Jacobi: each physics' diagonal block solved on its own, the
        cross terms left to the Krylov method.
    MULTIPLICATIVE
        Block Gauss-Seidel: the physics in solve order, each with the latest
        values of the earlier ones (the lower cross terms). The default.
    SCHUR
        Block factorisation of a group of two physics: the first block, then
        the Schur complement of the second, approximated with the diagonal of
        the first (``selfp``).
    """

    ADDITIVE = "additive"
    MULTIPLICATIVE = "multiplicative"
    SCHUR = "schur"


class BlockSolver(Enum):
    """Approximate solver of one physics' diagonal block in a field-split preconditioner.

    Attributes
    ----------
    AMG
        Algebraic multigrid, chosen by the field: BoomerAMG (hypre) for a
        scalar field, smoothed aggregation (GAMG) with the rigid-body modes
        as near-null space for a vector field. The default.
    HYPRE
        One BoomerAMG V-cycle.
    GAMG
        One GAMG V-cycle (with the rigid-body modes for a vector field).
    LU
        Exact solve of the block by LU (MUMPS).
    """

    AMG = "amg"
    HYPRE = "hypre"
    GAMG = "gamg"
    LU = "lu"


@dataclass(frozen=True, slots=True)
class FieldSplitSettings:
    """Settings of the field-split preconditioner of a monolithic block system (ADR 0018).

    Parameters
    ----------
    type : FieldSplitType, optional
        How the blocks are combined; multiplicative by default.
    blocks : tuple of (Identifier, BlockSolver), optional
        Solver of some physics' blocks, by physics label; the others use
        :attr:`BlockSolver.AMG`. Each label at most once.

    Raises
    ------
    InvariantViolationError
        If a physics is given twice.
    """

    type: FieldSplitType = FieldSplitType.MULTIPLICATIVE
    blocks: tuple[tuple[Identifier, BlockSolver], ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "blocks", tuple(self.blocks))
        labels = [label for label, _ in self.blocks]
        twice = sorted({str(label) for label in labels if labels.count(label) > 1})
        if twice:
            msg = f"fieldsplit blocks give physics {', '.join(twice)} more than once"
            raise InvariantViolationError(msg)

    def solver_of(self, label: Identifier | str) -> BlockSolver:
        """Return the block solver of a physics (:attr:`BlockSolver.AMG` if not given)."""
        wanted = Identifier(str(label))
        return next((s for name, s in self.blocks if name == wanted), BlockSolver.AMG)


class CouplingStrategy(Enum):
    """How the physics of a study are solved together (RF-23).

    Attributes
    ----------
    MONOLITHIC
        All fields of a coupled group in one block system, solved by one
        Newton's method with the full Jacobian (cross terms included), with
        the step's solver settings. Robust for strong coupling; larger
        systems (ADR 0018, item 3).
    SEGREGATED
        One physics at a time, iterating until they agree. Cheaper per
        iteration. The default (ADR 0018).
    """

    MONOLITHIC = "monolithic"
    SEGREGATED = "segregated"


class CouplingAcceleration(Enum):
    """Acceleration of the segregated fixed point over a coupled group (ADR 0018).

    The sweep over the group's physics is a fixed-point map ``x -> G(x)`` of
    all its fields together; an accelerated loop sets the next start from the
    last sweeps instead of taking ``G(x)`` as it is (or relaxed by a constant).

    Attributes
    ----------
    NONE
        Plain sweeps, with the constant ``relaxation``. The default.
    AITKEN
        Aitken's Δ² dynamic relaxation (Irons and Tuck, 1969; Küttler and Wall,
        2008): the relaxation factor of each sweep is computed from the last
        two sweeps; ``relaxation`` is the first factor.
    ANDERSON
        Anderson mixing (Anderson, 1965; Walker and Ni, 2011): the next start
        combines the last ``history`` sweeps to minimise the linearised change;
        ``relaxation`` is the mixing factor.
    """

    NONE = "none"
    AITKEN = "aitken"
    ANDERSON = "anderson"


@dataclass(frozen=True, slots=True)
class CouplingSettings:
    """Settings of the segregated (fixed-point) loop over a coupled group (ADR 0018).

    In each stationary solve, or each time step, the physics of a coupled group
    are solved one after the other, the others frozen at their latest values,
    and the sweep is repeated until the fields agree. The monolithic strategy
    does not use these settings: its one Newton's method follows the step's
    :class:`SolverSettings`.

    Parameters
    ----------
    tolerance : float, optional
        The loop stops when, for every physics of the group, the relative change
        of its field over a sweep (L2 norm) and its residual relative to the start
        of the solve are both below this value; in (0, 1). ``1e-6`` by default.
    max_iterations : int, optional
        Sweeps allowed per solve; at least 1. 30 by default.
    relaxation : float, optional
        Under-relaxation factor ``omega`` in (0, 1]: each new field is
        ``omega * solved + (1 - omega) * previous``. 1 (none) by default.
        With an ``acceleration``, the first Aitken factor or Anderson's mixing
        factor instead.
    acceleration : CouplingAcceleration, optional
        Acceleration of the fixed point: none (the default), Aitken or Anderson.
    history : int, optional
        Sweeps Anderson's mixing combines (besides the last); at least 1. 5 by
        default; ignored by the other accelerations.

    Raises
    ------
    InvariantViolationError
        If a value is out of range.
    """

    tolerance: float = 1e-6
    max_iterations: int = 30
    relaxation: float = 1.0
    acceleration: CouplingAcceleration = CouplingAcceleration.NONE
    history: int = 5

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if type(self.history) is not int or self.history < 1:
            msg = f"coupling history must be a positive integer, got {self.history!r}"
            raise InvariantViolationError(msg)
        if not (isinstance(self.tolerance, int | float) and 0 < self.tolerance < 1):
            msg = f"coupling tolerance must be in (0, 1), got {self.tolerance!r}"
            raise InvariantViolationError(msg)
        if type(self.max_iterations) is not int or self.max_iterations < 1:
            msg = (
                f"coupling max_iterations must be a positive integer, got {self.max_iterations!r}"
            )
            raise InvariantViolationError(msg)
        if not (isinstance(self.relaxation, int | float) and 0 < self.relaxation <= 1):
            msg = f"coupling relaxation must be in (0, 1], got {self.relaxation!r}"
            raise InvariantViolationError(msg)


@dataclass(frozen=True, slots=True)
class SolverSettings:
    """Settings of the nonlinear (Newton) and linear solvers.

    Parameters
    ----------
    linear_solver : LinearSolver, optional
        Direct (default) or iterative.
    relative_tolerance : float, optional
        Newton stops when the residual drops by this factor; in (0, 1).
    absolute_tolerance : float, optional
        Newton stops when the residual norm falls below this value, in the
        residual's own units; positive. ``None`` (the default) means no
        absolute test: Newton stops by the relative residual or by a Newton
        step small against the solution, both scale-free (ADR 0029). The
        linear iterative solver and the coupling checks have none then either.
    max_iterations : int, optional
        Newton iteration limit; at least 1.
    line_search : LineSearch, optional
        Length of Newton's steps: backtracking (default) or basic.
    fieldsplit : FieldSplitSettings, optional
        The field-split preconditioner, with ``linear_solver`` fieldsplit only;
        its defaults when not given.
    picard_iterations : int, optional
        Most Picard iterations, in which the velocity that carries the momentum of a flow
        is that of the last one, before Newton's method starts from their result; 0 (the
        default): none. For a stationary step (ADR 0033).

    Raises
    ------
    InvariantViolationError
        If a tolerance or an iteration limit is out of range, or ``fieldsplit``
        is given with another linear solver.
    """

    linear_solver: LinearSolver = LinearSolver.DIRECT
    relative_tolerance: float = 1e-8
    absolute_tolerance: float | None = None
    max_iterations: int = 25
    line_search: LineSearch = LineSearch.BACKTRACKING
    fieldsplit: FieldSplitSettings | None = None
    picard_iterations: int = 0

    @property
    def split(self) -> FieldSplitSettings:
        """The field-split settings: the given ones, else the defaults."""
        return FieldSplitSettings() if self.fieldsplit is None else self.fieldsplit

    @property
    def absolute_floor(self) -> float:
        """The given absolute tolerance, else zero: no size is small for every problem.

        For the linear iterative solver (PETSc's ``ksp_atol``) and the per-physics checks
        of coupled groups.
        """
        return 0.0 if self.absolute_tolerance is None else self.absolute_tolerance

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if not 0 < self.relative_tolerance < 1:
            msg = f"relative_tolerance must be in (0, 1), got {self.relative_tolerance!r}"
            raise InvariantViolationError(msg)
        atol = self.absolute_tolerance
        if atol is not None and not (math.isfinite(atol) and atol > 0):
            msg = f"absolute_tolerance must be positive, got {self.absolute_tolerance!r}"
            raise InvariantViolationError(msg)
        if type(self.max_iterations) is not int or self.max_iterations < 1:
            msg = f"max_iterations must be a positive integer, got {self.max_iterations!r}"
            raise InvariantViolationError(msg)
        if type(self.picard_iterations) is not int or self.picard_iterations < 0:
            msg = (
                f"picard_iterations must be an integer, 0 or more, got {self.picard_iterations!r}"
            )
            raise InvariantViolationError(msg)
        if self.fieldsplit is not None and self.linear_solver is not LinearSolver.FIELDSPLIT:
            msg = (
                "fieldsplit settings are read only with linear_solver: fieldsplit, "
                f"not {self.linear_solver.value}"
            )
            raise InvariantViolationError(msg)


DEFAULT_EIGEN_TOLERANCE = 1e-10
"""Relative tolerance of each eigenpair by default (SLEPc's ``eps_tol``, ADR 0051 §5)."""

DEFAULT_EIGEN_ITERATIONS = 1000
"""Iteration limit of the eigensolver by default (ADR 0051 §5)."""


@dataclass(frozen=True, slots=True)
class EigenSolverSettings:
    """Settings of the eigensolver of an eigenvalue step (ADR 0051, section 5).

    Parameters
    ----------
    tolerance : float, optional
        Relative tolerance of each eigenpair, in (0, 1); 1e-10 by default.
    max_iterations : int, optional
        Iteration limit of the eigensolver (restarts of Krylov-Schur); at
        least 1, 1000 by default.
    options : tuple of (str, str), optional
        Raw engine options (SLEPc/PETSc), name without the leading dash and
        value as text, set under the step's own prefix before the solve: an
        escape hatch (e.g. ``("eps_ncv", "40")``). Each name at most once.

    Raises
    ------
    InvariantViolationError
        If the tolerance or the iteration limit is out of range, or an option
        name is empty, starts with a dash, holds a space or repeats, or an option
        is not one of the solver's numbers and choices (it writes or loads a file).
    """

    tolerance: float = DEFAULT_EIGEN_TOLERANCE
    max_iterations: int = DEFAULT_EIGEN_ITERATIONS
    options: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "options", tuple((str(k), str(v)) for k, v in self.options))
        tolerance = self.tolerance
        if type(tolerance) not in (int, float) or not 0 < tolerance < 1:
            msg = f"eigensolver tolerance must be in (0, 1), got {tolerance!r}"
            raise InvariantViolationError(msg)
        if type(self.max_iterations) is not int or self.max_iterations < 1:
            msg = (
                f"eigensolver max_iterations must be a positive integer, got "
                f"{self.max_iterations!r}"
            )
            raise InvariantViolationError(msg)
        names = [name for name, _ in self.options]
        for name in names:
            if not name or name.startswith("-") or any(c.isspace() for c in name):
                msg = (
                    f"eigensolver option {name!r}: give the name without the leading dash "
                    "and without spaces (e.g. eps_ncv)"
                )
                raise InvariantViolationError(msg)
        for name, value in self.options:
            _refuse_option(name, value)
        twice = sorted({name for name in names if names.count(name) > 1})
        if twice:
            msg = f"eigensolver options give {', '.join(twice)} more than once"
            raise InvariantViolationError(msg)

    @property
    def option_map(self) -> dict[str, str]:
        """The options as a mapping, name to value."""
        return dict(self.options)


_OPTION_GROUPS = ("eps_", "pep_", "st_")
_OPTION_OUTSIDE = ("view", "monitor", "python", "file", "dir", "shell")
_OPTION_VALUE = re.compile(r"[A-Za-z0-9_.,+-]*")


def _refuse_option(name: str, value: str) -> None:
    """Refuse a raw option that is not a number or a choice of the eigensolver.

    Others write files, or load code: a model file must do neither.
    """
    if not name.startswith(_OPTION_GROUPS):
        msg = (
            f"eigensolver option {name!r}: only those that start with {', '.join(_OPTION_GROUPS)}"
        )
        raise InvariantViolationError(msg)
    if any(word in name.lower() for word in _OPTION_OUTSIDE) or value.lower() == "python":
        msg = (
            f"eigensolver option {name!r} is not allowed in a model: it writes files or loads code"
        )
        raise InvariantViolationError(msg)
    if not _OPTION_VALUE.fullmatch(value):
        msg = f"eigensolver option {name!r}: {value!r} is not a number or a word"
        raise InvariantViolationError(msg)
