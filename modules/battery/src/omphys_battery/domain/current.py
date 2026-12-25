"""The current imposed on a cell: constant, or a table in time (ADR 0065)."""

from __future__ import annotations

import itertools
from dataclasses import dataclass

from omphys.domain.expressions import Interpolation, Table
from omphys.domain.materials import Extrapolation

SAME_INSTANT = 1e-9
"""Fraction of an interval below which two of its instants are the same."""


@dataclass(frozen=True, slots=True)
class Piece:
    """A part of an interval in which the current is a line.

    Parameters
    ----------
    begin, end : float
        Its instants, in s.
    first, last : float
        The current at them, in A, seen from inside the piece.
    """

    begin: float
    end: float
    first: float
    last: float


@dataclass(frozen=True, slots=True)
class Current:
    """Current of a cell in A, positive on discharge.

    Parameters
    ----------
    table : Table or None
        A table in time.
    value : float, optional
        The constant current without a table.
    """

    table: Table | None = None
    value: float = 0.0

    @classmethod
    def constant(cls, value: float) -> Current:
        """Return a current that does not change."""
        return cls(None, value)

    @property
    def times(self) -> tuple[float, ...]:
        """Instants of the table, in s; none for a constant."""
        return () if self.table is None else tuple(p.si_value for p in self.table.points)

    @property
    def values(self) -> tuple[float, ...]:
        """Current at :attr:`times`, in A; the constant alone without a table."""
        if self.table is None:
            return (self.value,)
        return tuple(v.si_value for v in self.table.values)

    @property
    def stepwise(self) -> bool:
        """Whether the current is constant between the points of its table."""
        return self.table is not None and self.table.interpolation is Interpolation.PREVIOUS

    def covers(self, begin: float, end: float) -> bool:
        """Whether no end value of the table is held between two instants (s)."""
        times = self.times
        slack = SAME_INSTANT * (end - begin)
        return not times or (times[0] <= begin + slack and times[-1] >= end - slack)

    @property
    def must_cover(self) -> bool:
        """Whether the table refuses to hold its end values (``extrapolation: error``)."""
        return self.table is not None and self.table.extrapolation is Extrapolation.ERROR

    def at(self, time: float) -> float:
        """Return the current at an instant (s), after its jump if there is one then."""
        times, values = self.times, self.values
        if not times or time <= times[0]:
            return values[0]
        if time >= times[-1]:
            return values[-1]
        after = next(i for i, t in enumerate(times) if t > time)
        low, high = values[after - 1], values[after]
        if self.stepwise:
            return low
        return low + (high - low) * (time - times[after - 1]) / (times[after] - times[after - 1])

    def pieces(self, begin: float, end: float) -> tuple[Piece, ...]:
        """Cut an interval (s) at the points of the table, where the current jumps or bends."""
        slack = SAME_INSTANT * (end - begin)
        inner = (t for t in self.times if begin + slack < t < end - slack)
        instants = (begin, *inner, end)
        found = []
        for start, stop in itertools.pairwise(instants):
            if self.stepwise or not self.times:  # the middle is away from the jumps
                first = last = self.at((start + stop) / 2)
            else:
                first, last = self.at(start), self.at(stop)
            found.append(Piece(start, stop, first, last))
        return tuple(found)
