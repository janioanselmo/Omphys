"""Value objects that say how a study is solved: time span, schemes and solver settings."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum

from omphys.domain.shared import InvariantViolationError, Quantity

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
    GENERALIZED_ALPHA
        Generalized-alpha (Chung and Hulbert, 1993), second order, with numerical
        dissipation of the high frequencies set by ``Transient.spectral_radius``;
        for fields with a second time derivative (ADR 0028), which always use
        it whatever the step's scheme.
    """

    BACKWARD_EULER = "backward_euler"
    CRANK_NICOLSON = "crank_nicolson"
    GENERALIZED_ALPHA = "generalized_alpha"


class LinearSolver(Enum):
    """Kind of linear solver.

    Attributes
    ----------
    DIRECT
        LU factorisation (MUMPS). Robust; memory grows fast with problem size.
    ITERATIVE
        Krylov method with a preconditioner. Scales to large problems.
    """

    DIRECT = "direct"
    ITERATIVE = "iterative"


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


DEFAULT_ABSOLUTE_TOLERANCE = 1e-10
"""Absolute floor, in the residual's units, where a number is needed and none was given.

Newton's method does not use it (ADR 0029); the linear iterative solver's
``ksp_atol`` and the per-physics checks of coupled groups do.
"""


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
        linear iterative solver and the coupling checks then use
        :data:`DEFAULT_ABSOLUTE_TOLERANCE`.
    max_iterations : int, optional
        Newton iteration limit; at least 1.

    Raises
    ------
    InvariantViolationError
        If a tolerance or the iteration limit is out of range.
    """

    linear_solver: LinearSolver = LinearSolver.DIRECT
    relative_tolerance: float = 1e-8
    absolute_tolerance: float | None = None
    max_iterations: int = 25

    @property
    def absolute_floor(self) -> float:
        """The given absolute tolerance, else :data:`DEFAULT_ABSOLUTE_TOLERANCE`."""
        if self.absolute_tolerance is None:
            return DEFAULT_ABSOLUTE_TOLERANCE
        return self.absolute_tolerance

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
