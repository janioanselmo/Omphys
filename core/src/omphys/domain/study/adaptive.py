r"""Adaptive time stepping: settings, step-size controller and step counts (ADR 0023).

The controller is pure logic and knows nothing of the solver: the backend takes
a step of the size it proposes, estimates the local error of that step and asks
the controller to judge it. The estimate is the relative error of the step
(an error norm divided by the size of the field, both global over the MPI
processes). With a scheme of order :math:`p` the local error behaves as
:math:`C\,\Delta t^{p+1}`, so the step that would just meet the tolerance is

.. math::

    \Delta t_\text{new} = \Delta t \cdot s \left(\frac{\text{tol}}{\text{err}}\right)^{1/(p+1)}

with a safety factor :math:`s` (Hairer, Nørsett and Wanner, *Solving Ordinary
Differential Equations I*, 2nd ed., Springer 1993, section II.4). The growth and
the shrinkage per step are bounded, and a step whose new size would differ by
less than :data:`KEEP` from the current one keeps it, so that a linear solve
may reuse its factorised matrix.

Every decision depends only on the numbers it is given, so processes that pass
the same (globally reduced) error take the same branch.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections import deque
from dataclasses import dataclass, field, replace

from omphys.domain.shared import InvariantViolationError, Quantity
from omphys.domain.study.settings import TimeSpan

SAFETY = 0.9
"""Safety factor on the step predicted from the error estimate."""

GROW = 3.0
"""Largest growth of the step from one accepted step to the next."""

SHRINK = 0.2
"""Smallest factor a rejected step is multiplied by."""

FAILED = 0.25
"""Factor applied to the step after the solver fails (Newton or linear)."""

KEEP = 1.25
"""An accepted step that could grow by less than this factor is kept as it is."""

INITIAL_FRACTION = 0.01
"""Default first step, as a fraction of the output interval (``span.step``)."""

MIN_FRACTION = 1e-10
"""Default smallest step, as a fraction of the duration of the span."""

MIN_ROUNDED = 8
"""Smallest step, whatever the settings, in units of the last digit of the present time.

Below a few of them the end of the step is the instant it starts from, or its halves are not
halves: the run would divide by zero, or go on without moving.
"""

WATCHED = 200
"""Attempts that :meth:`StepController.dragging` looks back at."""

REFUSED = 1 / 3
"""Part of them, refused by the estimate or by the solver, from which on a run may be dragging."""

FAR = 1e5
"""Attempts that the rest of the span would take at their pace, from which on it is."""

_SLIVER = 0.1
"""A step that would leave less than this fraction of itself before an output instant
is stretched to land on it."""

SAME_INSTANT = 1e-9
"""Fraction of the output interval below which two instants are the same."""


def _time(value: Quantity | None, name: str) -> float | None:
    if value is None:
        return None
    value.require_dimension("s", name=name)
    if not (math.isfinite(value.si_value) and value.si_value > 0):
        msg = f"{name} must be positive, got {value}"
        raise InvariantViolationError(msg)
    return value.si_value


@dataclass(frozen=True, slots=True)
class AdaptiveStepping:
    """Settings of adaptive time stepping (ADR 0023).

    Parameters
    ----------
    tolerance : float, optional
        Relative local error allowed per step: the largest change of a nodal
        value between the estimate and the step, divided by the largest
        absolute nodal value of the field; in (0, 1). 1e-4 by default
        (ADR 0023, answer 6).
    absolute_tolerance : Quantity, optional
        Absolute local error allowed per step, in the unit of the field (the
        model checks the dimension). A step is accepted when its error is at
        most ``absolute_tolerance + tolerance * max|u|`` (ADR 0023, answer 2);
        none by default (relative only). With physics of several units in a
        step it bounds the fields of its unit only, the others being measured
        relative to their size (:meth:`for_unit`).
    land_on : tuple of float, optional
        Instants, in s and increasing, that no step passes: a step ends there. The solver sets
        them from the data that bend in time (:func:`omphys.domain.time_data.with_stops`); they
        are not a setting of the user, and two settings that differ only in them are equal.
    initial_step : Quantity, optional
        First step to try, in s; by default :data:`INITIAL_FRACTION` of the
        output interval.
    min_step : Quantity, optional
        Smallest step, in s; the run stops if the controller needs a smaller
        one. By default :data:`MIN_FRACTION` of the duration of the span; never less than
        what the rounding of the time allows (:data:`MIN_ROUNDED`).
        Steps shortened to land on an output instant may be smaller.
    max_step : Quantity, optional
        Largest step, in s; steps never cross an output instant anyway.

    Raises
    ------
    UnitError
        If a step is not a time.
    InvariantViolationError
        If the tolerance is out of range, a step or the absolute tolerance is
        not positive, or
        ``min_step <= initial_step <= max_step`` does not hold.
    """

    tolerance: float = 1e-4
    initial_step: Quantity | None = None
    min_step: Quantity | None = None
    max_step: Quantity | None = None
    absolute_tolerance: Quantity | None = None
    land_on: tuple[float, ...] = field(default=(), compare=False, repr=False)

    def for_unit(self, unit: str) -> AdaptiveStepping:
        """Return these settings for a field in ``unit``.

        Without the absolute tolerance unless it has that unit's dimension (a
        displacement's metres do not bound a temperature in a coupled group).
        """
        if self.absolute_tolerance is None or self.absolute_tolerance.has_dimension_of(unit):
            return self
        return replace(self, absolute_tolerance=None)

    def __post_init__(self) -> None:
        """Validate the invariants."""
        tolerance = self.tolerance
        if isinstance(tolerance, bool) or not isinstance(tolerance, int | float):
            msg = f"tolerance must be a number, got {tolerance!r}"
            raise InvariantViolationError(msg)
        if not (math.isfinite(tolerance) and 0 < tolerance < 1):
            msg = f"tolerance must be in (0, 1), got {tolerance!r}"
            raise InvariantViolationError(msg)
        if self.absolute_tolerance is not None:
            absolute = self.absolute_tolerance.si_value
            if not (math.isfinite(absolute) and absolute > 0):
                msg = f"absolute_tolerance must be positive, got {self.absolute_tolerance}"
                raise InvariantViolationError(msg)
        initial = _time(self.initial_step, "initial_step")
        low = _time(self.min_step, "min_step")
        high = _time(self.max_step, "max_step")
        if low is not None and high is not None and low > high:
            msg = f"min_step ({self.min_step}) is larger than max_step ({self.max_step})"
            raise InvariantViolationError(msg)
        if initial is not None and low is not None and initial < low:
            msg = f"initial_step ({self.initial_step}) is smaller than min_step ({self.min_step})"
            raise InvariantViolationError(msg)
        if initial is not None and high is not None and initial > high:
            msg = f"initial_step ({self.initial_step}) is larger than max_step ({self.max_step})"
            raise InvariantViolationError(msg)


@dataclass(slots=True)
class StepStatistics:
    """Counts of an adaptive integration; the backend reports them in the manifest.

    Attributes
    ----------
    accepted : int
        Steps accepted.
    rejected : int
        Steps rejected because the error estimate exceeded the tolerance.
    failed : int
        Steps whose solve failed (Newton or the linear solver) and were retried smaller.
    smallest : float
        Smallest accepted step, in s (``inf`` before any).
    largest : float
        Largest accepted step, in s (0 before any).
    """

    accepted: int = 0
    rejected: int = 0
    failed: int = 0
    smallest: float = math.inf
    largest: float = 0.0

    def accept(self, step: float) -> None:
        """Count an accepted step of ``step`` seconds."""
        self.accepted += 1
        self.smallest = min(self.smallest, step)
        self.largest = max(self.largest, step)

    def add(self, other: StepStatistics) -> None:
        """Add the counts of ``other`` to these."""
        self.accepted += other.accepted
        self.rejected += other.rejected
        self.failed += other.failed
        self.smallest = min(self.smallest, other.smallest)
        self.largest = max(self.largest, other.largest)


class StepController:
    """Propose time steps and judge them by their error estimates.

    Parameters
    ----------
    settings : AdaptiveStepping
        Tolerance and step bounds.
    interval : float
        Output interval (``span.step``), in s; sets the default first step.
    duration : float
        Duration of the span, in s; sets the default smallest step.
    start : float, optional
        Start of the span, in s. With the time that passes, it says how small a step the digits
        of the time allow (:data:`MIN_ROUNDED`).

    Notes
    -----
    Usage: ``new = propose(now, target)``; solve from ``now`` to ``new``;
    ``judge(new - now, error, order)`` accepts (advance ``now``) or rejects
    (start again from ``now``); after a solver failure call :meth:`fail`.
    Stop when :attr:`exhausted` is true.
    """

    def __init__(
        self,
        settings: AdaptiveStepping,
        interval: float,
        duration: float,
        start: float = 0.0,
    ) -> None:
        """Start with the first step of ``settings``."""
        self.tolerance = settings.tolerance
        absolute = settings.absolute_tolerance
        self.absolute = absolute.si_value if absolute is not None else 0.0
        """Absolute tolerance in SI units of the field (0: relative only)."""
        low = settings.min_step.si_value if settings.min_step is not None else None
        high = settings.max_step.si_value if settings.max_step is not None else None
        self._allowed = low if low is not None else MIN_FRACTION * duration
        self._by_default = low is None
        self._rounded = MIN_ROUNDED * math.ulp(start)
        self.max_step = high if high is not None else math.inf
        initial = (
            settings.initial_step.si_value
            if settings.initial_step is not None
            else INITIAL_FRACTION * interval
        )
        self.step = min(max(initial, self.min_step), self.max_step)
        """Step the controller would take next, ignoring output instants, in s."""
        self.statistics = StepStatistics()
        self._land_on = settings.land_on
        self._same = SAME_INSTANT * interval
        self._whole = 0.0  # length of the last step proposed, as rounded; 0 if cut or stretched
        self._end = start + duration
        self._now = start
        self._watched: deque[tuple[float, str]] = deque(maxlen=WATCHED)
        """Instant the last attempts started from, and how each ended."""

    @property
    def min_step(self) -> float:
        """Smallest step allowed at the present time, in s.

        The digits of the time count where it is, not at the end of the span: a stiff problem
        over 1e11 s starts with steps of 1e-6 s.
        """
        return max(self._allowed, self._rounded)

    @property
    def exhausted(self) -> bool:
        """Whether the step has fallen below the smallest allowed."""
        return self.step < self.min_step

    @classmethod
    def over(cls, settings: AdaptiveStepping, span: TimeSpan) -> StepController:
        """Return the controller of the steps of ``span``."""
        return cls(settings, span.step.si_value, span.duration, span.start.si_value)

    def why_stopped(self, now: float, *, failure: object = None, error: float = math.nan) -> str:
        """Say why the run stops at ``now`` (s), once :attr:`exhausted`, and what to do.

        Parameters
        ----------
        now : float
            Instant the last step started from, in s.
        failure : object, optional
            What the solver said, if the last solve failed.
        error : float, optional
            The error estimate of the last step (:meth:`relative_error`), if it was solved.
        """
        if self._rounded > self._allowed:
            limit = f"{self.min_step:g} s, what the rounding of the time allows"
        elif self._by_default:
            limit = f"{self.min_step:g} s, {MIN_FRACTION:g} of the span"
        else:
            limit = f"{self.min_step:g} s"
        said = f"adaptive time step fell below min_step ({limit}) at t = {now:g} s"
        if failure is not None:
            return f"{said} after a failed solve: {failure}"
        return (
            f"{said}: the error estimate {error:.3g} stays above the tolerance "
            f"{self.tolerance:g}. Look for a value that jumps there, such as initial values that "
            "do not match the boundary conditions; a field that is near zero needs an "
            "absolute_tolerance; or give a larger tolerance"
        )

    def dragging(self) -> str | None:
        """Say that the run hardly moves, while it does; ``None`` where it does not.

        It takes both: many of the last :data:`WATCHED` attempts refused, and steps so small that
        the rest of the span would take more than :data:`FAR` attempts. A stiff problem starts
        with steps far smaller than that, but they are accepted and grow; a jump in the data
        refuses many steps, but a few of them pass it.
        """
        if len(self._watched) < WATCHED:
            return None
        ends = [end for _, end in self._watched]
        failed, rejected = ends.count("failed"), ends.count("rejected")
        if failed + rejected < REFUSED * WATCHED:
            return None
        gone, left = self._now - self._watched[0][0], self._end - self._now
        if not 0 < gone * FAR < left * WATCHED:
            return None
        return (
            f"the adaptive time step hardly moves at t = {self._now:g} s: of the last {WATCHED} "
            f"attempts, {rejected} were rejected by the error estimate and {failed} failed to "
            f"solve, and at this pace the {left:.3g} s left take about "
            f"{left / gone * WATCHED:.0e} more attempts. The run goes on. Look for data or a rate "
            "that change abruptly there; or give a larger tolerance, or a min_step, below which "
            "the run stops"
        )

    def propose(self, now: float, target: float) -> float:
        """End, in s, of the next step from ``now`` towards the output instant ``target``.

        A step that reaches ``target`` or would leave a sliver before it returns
        ``target`` itself, so the instant is hit exactly; one that would leave
        less than a step splits the rest in two equal steps. The instants of
        :attr:`AdaptiveStepping.land_on` before ``target`` are targets too.
        """
        following = bisect_right(self._land_on, now + self._same)
        if following < len(self._land_on) and self._land_on[following] < target - self._same:
            target = self._land_on[following]
        remaining = target - now
        self._now = now
        self._rounded = MIN_ROUNDED * math.ulp(now)
        self.step = step = max(self.step, self._rounded)
        self._whole = 0.0
        if remaining <= step * (1 + _SLIVER):
            return target
        if remaining < 2 * step:
            return now + remaining / 2
        new = now + step
        self._whole = new - now
        return new

    def relative_error(
        self, difference: float, size: float, absolute: float | None = None
    ) -> float:
        """Error estimate ``difference`` (SI) of a field of size ``size`` (SI), for :meth:`judge`.

        Returns ``difference / (size + absolute / tolerance)``: compared with
        the tolerance in :meth:`judge`, the step passes when ``difference <=
        absolute + tolerance * size``. With no absolute tolerance it is the
        error relative to the size of the field; ``inf`` for a nonzero
        difference on a field of size and tolerance zero. ``absolute`` (SI)
        replaces :attr:`absolute` for one field of a group (see
        :meth:`AdaptiveStepping.for_unit`).
        """
        floor = self.absolute if absolute is None else absolute
        scale = size + floor / self.tolerance
        if scale > 0:
            return difference / scale
        return 0.0 if difference == 0 else math.inf

    def judge(self, taken: float, error: float, order: int) -> bool:
        """Accept or reject a step of ``taken`` seconds with relative error ``error``.

        Parameters
        ----------
        taken : float
            The step just solved, in s.
        error : float
            Its estimated relative local error (global over the processes).
        order : int
            Order of the scheme that took it (1 backward Euler, 2 Crank-Nicolson).

        Returns
        -------
        bool
            True if accepted.
        """
        ratio = error / self.tolerance
        ideal = math.inf if ratio == 0 else taken * SAFETY * ratio ** (-1 / (order + 1))
        if ratio > 1 or math.isnan(ratio):
            self.statistics.rejected += 1
            self._watched.append((self._now, "rejected"))
            shrunk = taken * SHRINK if math.isnan(ratio) else max(taken * SHRINK, ideal)
            self.step = min(shrunk, self.max_step)
            return False
        self.statistics.accept(taken)
        self._watched.append((self._now, "accepted"))
        # A small step late in the span loses digits in now + step; it is not a shortened one, or
        # the step could never grow again.
        shortened = taken < self.step * (1 - 1e-12) and taken != self._whole
        if shortened:  # cut to land on an output instant: only learn if it must shrink
            self.step = min(self.step, ideal)
        else:
            factor = min(GROW, ideal / taken)
            if not 1 <= factor < KEEP:
                self.step = taken * factor
        self.step = min(max(self.step, self.min_step), self.max_step)
        return True

    def fail(self, taken: float) -> None:
        """Shrink the step after the solver failed on a step of ``taken`` seconds."""
        self.statistics.failed += 1
        self._watched.append((self._now, "failed"))
        self.step = min(taken, self.step) * FAILED
