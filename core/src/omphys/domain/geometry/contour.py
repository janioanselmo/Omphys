"""Closed outlines of lines and arcs in a plane, for the shapes made from a profile (ADR 0066).

A :class:`Contour` is a chain of segments, each from the end of the one before, that comes back
to its start. It is checked when it is made: a segment has a length, an arc is not straight, and
no two segments cross, touch or run over each other. An error says which segment is at fault.

Pure geometry: lengths in m, angles in rad, no mesher.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass

from omphys.domain.shared import DomainError

Point = tuple[float, float]
"""A point of the plane, in m."""

Box = tuple[Point, Point]
"""Lowest and highest corner, in m."""

TOUCH = 1e-7
"""Points closer than this, in m, are one: the fixed precision of the CAD kernel."""

_NEAR = 1e-5
"""Around the point two consecutive segments share, relative to the shorter one, where they are
not compared: a line tangent to an arc is that close to it."""


class ContourError(DomainError):
    """A contour that is not valid.

    Parameters
    ----------
    message : str
        What is wrong, without naming the segment.
    segment : int
        The segment at fault, counted from 0.
    other : int, optional
        The segment it meets, when the fault is of two.
    """

    def __init__(self, message: str, segment: int, other: int | None = None) -> None:
        super().__init__(message)
        self.segment = segment
        self.other = other


@dataclass(frozen=True, slots=True)
class Segment:
    """A line, or an arc of a circle, from ``start`` to ``end``.

    Parameters
    ----------
    start, end : tuple of float
        The ends, in m.
    center : tuple of float, optional
        Centre of an arc, in m; ``None`` for a line.
    radius : float, optional
        Radius of an arc, in m.
    sweep : float, optional
        Angle of an arc from start to end, in rad; positive counter-clockwise.
    """

    start: Point
    end: Point
    center: Point | None = None
    radius: float = 0.0
    sweep: float = 0.0

    @classmethod
    def arc(cls, start: Point, through: Point, end: Point) -> Segment:
        """Return the arc from ``start`` to ``end`` that passes through a third point.

        Raises
        ------
        ContourError
            If the three points are on a line, or two of them coincide.
        """
        ax, ay = through[0] - start[0], through[1] - start[1]
        bx, by = end[0] - start[0], end[1] - start[1]
        chord = math.hypot(bx, by)
        if min(math.hypot(ax, ay), chord, math.dist(through, end)) <= TOUCH:
            msg = "the start, the end and the point between them must be three different points"
            raise ContourError(msg, 0)
        cross = ax * by - ay * bx
        if abs(cross) / chord <= max(TOUCH, 1e-6 * chord):
            raise ContourError("the three points are on a line; a line takes only its end", 0)
        a2, b2 = ax * ax + ay * ay, bx * bx + by * by
        ux, uy = (by * a2 - ay * b2) / (2 * cross), (ax * b2 - bx * a2) / (2 * cross)
        center = (start[0] + ux, start[1] + uy)
        first = math.atan2(-uy, -ux)
        last = math.atan2(end[1] - center[1], end[0] - center[0])
        turn = (last - first) % (2 * math.pi)
        # The third point is on the right of the chord of a counter-clockwise arc.
        return cls(
            start, end, center, math.hypot(ux, uy), turn if cross > 0 else turn - 2 * math.pi
        )

    @property
    def is_line(self) -> bool:
        """Whether it is a line, not an arc."""
        return self.center is None

    @property
    def length(self) -> float:
        """Length, in m."""
        if self.center is None:
            return math.dist(self.start, self.end)
        return self.radius * abs(self.sweep)

    def point(self, fraction: float) -> Point:
        """Return the point at a fraction of the length from the start."""
        if self.center is None:
            (x0, y0), (x1, y1) = self.start, self.end
            return (x0 + fraction * (x1 - x0), y0 + fraction * (y1 - y0))
        angle = self._first + fraction * self.sweep
        return self._at(angle)

    def distance(self, point: Point) -> float:
        """Return the distance from a point to the segment, in m."""
        if self.center is None:
            (x0, y0), (x1, y1) = self.start, self.end
            dx, dy = x1 - x0, y1 - y0
            along = ((point[0] - x0) * dx + (point[1] - y0) * dy) / (dx * dx + dy * dy)
            return math.dist(point, self.point(min(max(along, 0.0), 1.0)))
        if self._sweeps(math.atan2(point[1] - self.center[1], point[0] - self.center[0])):
            return abs(math.dist(point, self.center) - self.radius)
        return min(math.dist(point, self.start), math.dist(point, self.end))

    def box(self) -> Box:
        """Return the smallest box that contains the segment."""
        points = [self.start, self.end]
        if self.center is not None:
            quarters = (k * math.pi / 2 for k in range(4))
            points += [self._at(angle) for angle in quarters if self._sweeps(angle)]
        return _box(points)

    def mirrored(self, axis: int) -> Segment:
        """Return the image with the coordinate ``axis`` (0 or 1) of every point negated."""

        def image(point: Point) -> Point:
            return (-point[0], point[1]) if axis == 0 else (point[0], -point[1])

        center = None if self.center is None else image(self.center)
        return Segment(image(self.start), image(self.end), center, self.radius, -self.sweep)

    def crossings(self, y: float) -> list[float]:
        """Return the x of the points of the segment at a height ``y``."""
        if self.center is None:
            (x0, y0), (x1, y1) = self.start, self.end
            if y0 == y1 or not min(y0, y1) <= y <= max(y0, y1):
                return []
            return [x0 + (y - y0) / (y1 - y0) * (x1 - x0)]
        rise = y - self.center[1]
        if abs(rise) > self.radius:
            return []
        reach = math.sqrt(self.radius**2 - rise**2)
        return [
            self.center[0] + dx for dx in (-reach, reach) if self._sweeps(math.atan2(rise, dx))
        ]

    def bulge_holds(self, point: Point) -> bool:
        """Whether a point is between an arc and its chord (never, for a line)."""
        if self.center is None or math.dist(point, self.center) > self.radius:
            return False
        rises = self.end[1] > self.start[1]
        if self.end[1] == self.start[1]:  # "right" is then above: see right_of_chord
            rises = self.end[0] < self.start[0]
        return (self.right_of_chord(point) == rises) == (self.sweep > 0)

    def right_of_chord(self, point: Point) -> bool:
        """Whether a point is to the right (to higher x) of the line through the two ends.

        A point on it is; for a horizontal one, the points on it and above it are. One rule for
        the two tests of :meth:`Contour.contains` keeps a point on a chord from falling between.
        """
        (x0, y0), (x1, y1) = self.start, self.end
        if y0 == y1:
            return point[1] >= y0
        return point[0] >= x0 + (point[1] - y0) / (y1 - y0) * (x1 - x0)

    @property
    def _first(self) -> float:
        """Angle of the start of an arc about its centre."""
        assert self.center is not None
        return math.atan2(self.start[1] - self.center[1], self.start[0] - self.center[0])

    def _at(self, angle: float) -> Point:
        assert self.center is not None
        return (
            self.center[0] + self.radius * math.cos(angle),
            self.center[1] + self.radius * math.sin(angle),
        )

    def _sweeps(self, angle: float) -> bool:
        """Whether an arc passes at this angle about its centre."""
        turned = (angle - self._first) * math.copysign(1.0, self.sweep) % (2 * math.pi)
        return turned <= abs(self.sweep)


@dataclass(frozen=True, slots=True)
class Contour:
    """A closed outline that does not meet itself.

    Parameters
    ----------
    segments : tuple of Segment
        Each starts where the one before ends, and the last ends where the first starts.

    Raises
    ------
    ContourError
        If the chain is open, a segment has no length, or two segments cross, touch or run over
        each other away from the point that consecutive ones share.
    """

    segments: tuple[Segment, ...]

    def __post_init__(self) -> None:
        """Check the chain."""
        if len(self.segments) < 2:
            raise ContourError("an outline needs at least two segments", 0)
        for index, segment in enumerate(self.segments):
            if math.dist(self.segments[index - 1].end, segment.start) > TOUCH:
                raise ContourError("it does not start where the one before ends", index)
            if math.dist(segment.start, segment.end) <= TOUCH:
                raise ContourError("it has no length: its two ends are the same point", index)
        self._check_simple()

    @classmethod
    def polygon(cls, points: Sequence[Point]) -> Contour:
        """Return the outline of lines through some points, closed by the last to the first."""
        ends = (*points[1:], *points[:1])
        return cls(tuple(Segment(a, b) for a, b in zip(points, ends, strict=True)))

    @property
    def signed_area(self) -> float:
        """Area inside, in m²; negative when the segments go round clockwise."""
        total = 0.0
        ox, oy = self.segments[0].start
        for s in self.segments:
            (x0, y0), (x1, y1) = s.start, s.end
            total += ((x0 - ox) * (y1 - oy) - (x1 - ox) * (y0 - oy)) / 2
            total += s.radius**2 * (s.sweep - math.sin(s.sweep)) / 2
        return total

    def box(self) -> Box:
        """Return the smallest box that contains the outline."""
        return _box([corner for segment in self.segments for corner in segment.box()])

    def contains(self, point: Point, tol: float = 0.0) -> bool:
        """Whether a point is inside, or within ``tol`` (m) of the outline."""
        inside = False
        y = point[1]
        for s in self.segments:
            if (s.start[1] > y) != (s.end[1] > y) and not s.right_of_chord(point):
                inside = not inside
            if s.bulge_holds(point):  # an arc adds or takes what is between it and its chord
                inside = not inside
        return inside or (tol > 0 and any(s.distance(point) <= tol for s in self.segments))

    def inner_point(self, u: float, v: float) -> Point:
        """Return a point inside, at the fractions ``u`` of the width and ``v`` of the height.

        The width is what is inside at that height: a notch is stepped over. Fractions outside
        [0, 1] are taken as the nearest end.
        """
        (_, low), (_, high) = self.box()
        y = low + min(max(v, 0.0), 1.0) * (high - low)
        crossed = sorted(x for s in self.segments for x in s.crossings(y))
        spans = [
            (a, b)
            for a, b in itertools.pairwise(crossed)
            if b > a and self.contains(((a + b) / 2, y))
        ]
        if not spans:  # the very top or bottom
            return next(s.start for s in self.segments)
        left = min(max(u, 0.0), 1.0) * sum(b - a for a, b in spans)
        for a, b in spans:
            if left <= b - a:
                return (a + left, y)
            left -= b - a
        return (spans[-1][1], y)

    def mirrored(self, axis: int) -> Contour:
        """Return the image with the coordinate ``axis`` negated; the segments keep their order."""
        return Contour(tuple(segment.mirrored(axis) for segment in self.segments))

    def _check_simple(self) -> None:
        boxes = [segment.box() for segment in self.segments]
        count = len(self.segments)
        for j, second in enumerate(self.segments):
            for i, first in enumerate(self.segments[:j]):
                if not _boxes_meet(boxes[i], boxes[j]):
                    continue
                shared = [first.end] if j == i + 1 else []
                if (j + 1) % count == i:
                    shared.append(first.start)
                near = max(10 * TOUCH, _NEAR * min(first.length, second.length))
                for point in _common(first, second):
                    if all(math.dist(point, end) > near for end in shared):
                        at = f"({point[0]:.6g}, {point[1]:.6g}) m"
                        msg = f"it crosses or touches another segment at {at}"
                        raise ContourError(msg, j, i)


def _box(points: Sequence[Point]) -> Box:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return (min(xs), min(ys)), (max(xs), max(ys))


def _boxes_meet(a: Box, b: Box) -> bool:
    return all(a[0][k] <= b[1][k] + TOUCH and b[0][k] <= a[1][k] + TOUCH for k in (0, 1))


def _common(first: Segment, second: Segment) -> list[Point]:
    """Return points that two segments share: where they cross, touch or start to overlap."""
    ends = [p for s in (first, second) for p in (s.start, s.end, s.point(0.5))]
    return [
        point
        for point in (*_meetings(first, second), *ends)
        if first.distance(point) <= TOUCH and second.distance(point) <= TOUCH
    ]


def _meetings(first: Segment, second: Segment) -> list[Point]:
    """Return where the lines and circles of two segments meet, on the segments or not."""
    if first.center is not None and second.center is not None:
        gap = math.dist(first.center, second.center)
        if gap <= TOUCH:
            return []  # one circle, or none in common: the ends tell
        along = (gap**2 + first.radius**2 - second.radius**2) / (2 * gap)
        dx = (second.center[0] - first.center[0]) / gap
        dy = (second.center[1] - first.center[1]) / gap
        foot = (first.center[0] + along * dx, first.center[1] + along * dy)
        return _off_foot(foot, (-dy, dx), first.radius**2 - along**2)
    if first.center is None and second.center is None:
        (x0, y0), (x1, y1) = first.start, first.end
        (x2, y2), (x3, y3) = second.start, second.end
        cross = (x1 - x0) * (y3 - y2) - (y1 - y0) * (x3 - x2)
        if cross == 0:
            return []
        return [first.point(((x2 - x0) * (y3 - y2) - (y2 - y0) * (x3 - x2)) / cross)]
    line, arc = (first, second) if first.center is None else (second, first)
    assert arc.center is not None
    dx = (line.end[0] - line.start[0]) / line.length
    dy = (line.end[1] - line.start[1]) / line.length
    along = (arc.center[0] - line.start[0]) * dx + (arc.center[1] - line.start[1]) * dy
    foot = (line.start[0] + along * dx, line.start[1] + along * dy)
    return _off_foot(foot, (dx, dy), arc.radius**2 - math.dist(foot, arc.center) ** 2)


def _off_foot(foot: Point, direction: Point, square: float) -> list[Point]:
    """Return the two points at the root of ``square`` from a foot; the foot when they are one."""
    reach = math.sqrt(max(square, 0.0))
    return [
        (foot[0] + s * reach * direction[0], foot[1] + s * reach * direction[1]) for s in (1, -1)
    ]
