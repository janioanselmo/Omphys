"""Global variables and events: a scalar of the model reset at given instants (ADR 0043).

A :class:`GlobalVariable` is one value for the whole model (a memory, a
threshold, a counter), in a unit, with an initial value; the rates of the state
variables (ADR 0042), the region integrals and the events read it by name. An
:class:`Event` sets it, at the instants of a :class:`EventTimes`, to the value of
an expression evaluated at a point probe or aggregated over a region. The
stepper of the event's physics lands on those instants.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from itertools import pairwise

from omphys.domain.expressions import Expression
from omphys.domain.shared import Dimension, Identifier, InvariantViolationError, Quantity

MAX_INSTANTS = 1_000_000
"""Most instants an event may have in one span (a guard against a period typed in ns)."""


@dataclass(frozen=True, slots=True)
class GlobalVariable:
    """A scalar of the whole model, set by events (ADR 0043).

    Parameters
    ----------
    name : Identifier
        Name in expressions and in the run manifest.
    unit : str
        Its unit; ``"1"`` when dimensionless.
    initial : Quantity
        Value at the start of every study, in ``unit``.

    Raises
    ------
    UnitError
        If the unit is unknown.
    InvariantViolationError
        If the initial value is not in the unit.
    """

    name: Identifier
    unit: str
    initial: Quantity

    def __post_init__(self) -> None:
        """Check the initial value's dimension."""
        if self.initial.dimension != self.dimension:
            msg = (
                f"global variable {self.name}: the initial value {self.initial} is not in "
                f"{self.unit}"
            )
            raise InvariantViolationError(msg)

    @property
    def dimension(self) -> Dimension:
        """Dimension of the value."""
        return Quantity.of(1, self.unit, difference=True).dimension


@dataclass(frozen=True, slots=True)
class EventTimes:
    """When an event happens: ``start + k*period`` (``k = 0, 1, ...``, up to ``end``) or a list.

    Parameters
    ----------
    start : Quantity or None
        First instant of a periodic event, in s.
    period : Quantity or None
        Period, in s, positive.
    end : Quantity or None
        Last instant allowed (included), in s; none: as long as the step lasts.
    times : tuple of Quantity
        Explicit instants, in s, strictly increasing; instead of ``start`` and ``period``.

    Raises
    ------
    InvariantViolationError
        Both or neither form, a period that is not positive, instants not increasing.
    UnitError
        A value that is not a time.
    """

    start: Quantity | None = None
    period: Quantity | None = None
    end: Quantity | None = None
    times: tuple[Quantity, ...] = ()

    def __post_init__(self) -> None:
        """Check the form and the units."""
        object.__setattr__(self, "times", tuple(self.times))
        periodic = self.start is not None or self.period is not None
        if periodic == bool(self.times) or (periodic and None in (self.start, self.period)):
            msg = "an event happens at {start, period} (and an optional end) or at a list of times"
            raise InvariantViolationError(msg)
        for value in (self.start, self.period, self.end, *self.times):
            if value is not None:
                value.require_dimension("s", name="event time")
        if self.period is not None and self.period.si_value <= 0:
            msg = f"the period of an event must be positive, got {self.period}"
            raise InvariantViolationError(msg)
        values = [t.si_value for t in self.times]
        if any(b <= a for a, b in pairwise(values)):
            msg = "the times of an event must be strictly increasing"
            raise InvariantViolationError(msg)

    def within(self, first: float, last: float) -> tuple[float, ...]:
        """Instants in ``(first, last]`` (s): those a step from ``first`` to ``last`` reaches.

        Both ends carry the same round-off tolerance, 1e-12 of the instant: an
        instant that rounds to ``last`` belongs to this step and not to the next
        one, which starts at ``last`` (``start + k * period`` rarely lands on a
        step boundary to the last bit).

        Raises
        ------
        InvariantViolationError
            If there would be more than :data:`MAX_INSTANTS`.
        """
        if self.times:
            return tuple(
                t.si_value
                for t in self.times
                if _after(t.si_value, first) and t.si_value <= last + _slack(last)
            )
        assert self.start is not None and self.period is not None
        start, period = self.start.si_value, self.period.si_value
        stop = last if self.end is None else min(last, self.end.si_value)
        if stop < start:
            return ()
        low = max(0, math.floor((first - start) / period))
        high = math.floor((stop - start) / period + 1e-9)
        if high - low > MAX_INSTANTS:
            msg = f"an event would happen {high - low} times in one step (at most {MAX_INSTANTS})"
            raise InvariantViolationError(msg)
        found = (start + k * period for k in range(low, high + 1))
        return tuple(t for t in found if _after(t, first) and t <= stop + _slack(stop))


def _slack(instant: float) -> float:
    """Round-off tolerance of an instant (s): 1e-12 of it, at least 1e-12."""
    return 1e-12 * max(1.0, abs(instant))


def _after(t: float, first: float) -> bool:
    """Whether ``t`` is after ``first`` by more than round-off."""
    return t > first + _slack(first)


class Aggregate(Enum):
    """How an event reduces its expression over a region (ADR 0043)."""

    MAX = "max"
    MIN = "min"
    MEAN = "mean"


@dataclass(frozen=True, slots=True)
class Event:
    """Set a global variable at some instants (ADR 0043).

    Parameters
    ----------
    name : Identifier
        Name, for messages and the run manifest.
    physics : Identifier
        Physics whose transient steps land on the instants and whose fields
        (with its state variables) the expression sees.
    when : EventTimes
        The instants.
    target : Identifier
        The global variable set.
    value : Expression
        What it is set to; read at the probe or aggregated over the region.
    probe : Identifier or None
        A point probe of the model, where the expression is evaluated.
    region : Identifier or None
        A region of the physics, over which it is aggregated by ``aggregate``.
    aggregate : Aggregate, optional
        Maximum (default), minimum or mean over ``region``.

    Raises
    ------
    InvariantViolationError
        Neither or both of ``probe`` and ``region``.
    """

    name: Identifier
    physics: Identifier
    when: EventTimes
    target: Identifier
    value: Expression
    probe: Identifier | None = None
    region: Identifier | None = None
    aggregate: Aggregate = Aggregate.MAX

    def __post_init__(self) -> None:
        """Check that the value is read at a probe or over a region, not both."""
        if (self.probe is None) == (self.region is None):
            msg = f"event {self.name}: give either probe or region, where the value is read"
            raise InvariantViolationError(msg)
