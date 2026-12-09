"""Studies and their steps."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from omphys.domain.shared import Identifier, InvariantViolationError
from omphys.domain.study.adaptive import AdaptiveStepping
from omphys.domain.study.settings import (
    CouplingSettings,
    CouplingStrategy,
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

    Eigenvalue steps (RF-21) come later.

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

    Raises
    ------
    InvariantViolationError
        If ``output_every`` is not a positive integer, a physics repeats, or
        the adaptive ``min_step`` or ``initial_step`` exceeds the output interval.
    """

    span: TimeSpan
    physics: tuple[Identifier, ...] = ()
    scheme: TimeScheme = TimeScheme.BACKWARD_EULER
    solver: SolverSettings = field(default_factory=SolverSettings)
    output_every: int = 1
    adaptive: AdaptiveStepping | None = None
    coupling_strategy: CouplingStrategy | None = None
    coupling: CouplingSettings = field(default_factory=CouplingSettings)

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "physics", tuple(self.physics))
        _check_unique_physics(self.physics, "transient")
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


Step = Stationary | Transient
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
