"""Probes: named points and lines where the solved fields are sampled (ADR 0019).

A probe is part of the model, like a boundary: it is declared once and every
field solved in every study step is evaluated on it. Its coordinates are
lengths, stored in m; on ``2d_axisymmetric`` models they are ``(r, z)``.
"""

from __future__ import annotations

from dataclasses import dataclass

from omphys.domain.shared import Identifier, InvariantViolationError, Quantity

Point = tuple[float, ...]
"""Coordinates of a point, in m."""

MIN_LINE_POINTS = 2
"""Fewest points of a line probe: its two ends."""


def _coordinates(name: Identifier, what: str, values: tuple[Quantity, ...]) -> Point:
    """Check that ``values`` are 1 to 3 lengths and return them in m."""
    if not 1 <= len(values) <= 3:
        msg = f"probe {name}: {what} needs 1 to 3 coordinates, got {len(values)}"
        raise InvariantViolationError(msg)
    for value in values:
        value.require_dimension("m", name=f"probe {name} {what} coordinate")
    return tuple(value.si_value for value in values)


@dataclass(frozen=True, slots=True)
class PointProbe:
    """A probe at one point.

    Parameters
    ----------
    name : Identifier
        Name of the probe in the model.
    point : tuple of Quantity
        Coordinates, lengths (one per coordinate of the model's space).

    Raises
    ------
    UnitError
        If a coordinate is not a length.
    InvariantViolationError
        If there are not 1 to 3 coordinates.
    """

    name: Identifier
    point: tuple[Quantity, ...]

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "point", tuple(self.point))
        _coordinates(self.name, "point", self.point)

    @property
    def kind(self) -> str:
        """``"point"``."""
        return "point"

    @property
    def dimension(self) -> int:
        """Number of coordinates."""
        return len(self.point)

    @property
    def points(self) -> tuple[Point, ...]:
        """The point, in m (a tuple of one point)."""
        return (tuple(c.si_value for c in self.point),)

    @property
    def ends(self) -> tuple[Point, ...]:
        """The point, in m, as :attr:`points`."""
        return self.points


@dataclass(frozen=True, slots=True)
class LineProbe:
    """A probe at equally spaced points on a segment, both ends included.

    Parameters
    ----------
    name : Identifier
        Name of the probe in the model.
    start, end : tuple of Quantity
        Coordinates of the ends, lengths (one per coordinate of the model's space).
    count : int
        Number of points; at least 2.

    Raises
    ------
    UnitError
        If a coordinate is not a length.
    InvariantViolationError
        If the ends do not have 1 to 3 coordinates, or not the same number,
        if they coincide or if there are fewer than 2 points.
    """

    name: Identifier
    start: tuple[Quantity, ...]
    end: tuple[Quantity, ...]
    count: int

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "start", tuple(self.start))
        object.__setattr__(self, "end", tuple(self.end))
        first = _coordinates(self.name, "line start", self.start)
        last = _coordinates(self.name, "line end", self.end)
        if len(first) != len(last):
            msg = (
                f"probe {self.name}: the line ends have {len(first)} and {len(last)} "
                "coordinates; give both in the model's coordinates"
            )
            raise InvariantViolationError(msg)
        if first == last:
            msg = f"probe {self.name}: the line starts and ends at the same point"
            raise InvariantViolationError(msg)
        if type(self.count) is not int or self.count < MIN_LINE_POINTS:
            msg = (
                f"probe {self.name}: a line needs at least {MIN_LINE_POINTS} points, "
                f"got {self.count!r}"
            )
            raise InvariantViolationError(msg)

    @property
    def kind(self) -> str:
        """``"line"``."""
        return "line"

    @property
    def dimension(self) -> int:
        """Number of coordinates."""
        return len(self.start)

    @property
    def points(self) -> tuple[Point, ...]:
        """The points, in m, from ``start`` to ``end``."""
        a = [c.si_value for c in self.start]
        b = [c.si_value for c in self.end]
        n = self.count - 1
        return tuple(
            tuple(q if k == n else p + (q - p) * k / n for p, q in zip(a, b, strict=True))
            for k in range(self.count)
        )

    @property
    def ends(self) -> tuple[Point, ...]:
        """The first and the last point, in m, without making the others."""
        return tuple(tuple(c.si_value for c in end) for end in (self.start, self.end))


Probe = PointProbe | LineProbe
"""A probe of the model."""
