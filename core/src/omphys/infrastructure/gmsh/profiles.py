"""Shapes from an outline of lines and arcs: ``polygon``, ``profile``, ``extrude``, ``revolve``.

Stage 3 of ADR 0066. An outline is a list of ``points`` joined by lines, or a ``start`` and
``segments``, each a line or an arc to its next point, with an optional name::

    shapes:
      plate: {primitive: polygon, points: [[0 cm, 0 cm], [4 cm, 0 cm], [0 cm, 3 cm]]}
      eye:
        primitive: profile
        start: [0 cm, 0 cm]
        segments:
          - {to: [4 cm, 0 cm], name: base}
          - {to: [0 cm, 0 cm], through: [2 cm, 1 cm]}    # an arc through that point
      beam: {primitive: extrude, points: [...], height: 2 m}
      vase: {primitive: revolve, points: [...], angle: 90 deg}

``polygon`` and ``profile`` are 2D shapes. ``extrude`` takes an outline in the xy plane from
z = 0 to ``height``. ``revolve`` takes one in the (r, z) half-plane, as in 2d_axisymmetric, round
the z axis, a full turn or ``angle``; ``rotate`` and ``move`` place them (:mod:`.transforms`).

Each segment is a side: its name, or ``side1``, ``side2``... by its place in the list. An
extrusion also has ``start`` (z = 0) and ``end``, and so has a revolution of less than a turn
(``start`` at angle 0, on the side of positive x). A segment on the axis of a ``revolve`` makes no
face, so it is no side.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from omphys.application.ports.documents import Location, dotted
from omphys.application.ports.simulation import SimulationError
from omphys.domain.geometry import Contour, ContourError, Segment
from omphys.domain.geometry.contour import TOUCH, Point
from omphys.infrastructure.gmsh.locations import meters
from omphys.infrastructure.gmsh.transforms import Motion, radians

Length = str | float
"""A length with its unit, e.g. ``"2 cm"``."""

PlanePoint = Annotated[list[Length], Field(min_length=2, max_length=2)]
"""A point of an outline: two lengths."""

PROFILE_DIMENSION: dict[str, int] = {"polygon": 2, "profile": 2, "extrude": 3, "revolve": 3}
"""Dimension of each kind of shape made from an outline."""

OUTLINE = ("points", "start", "segments")
"""The fields that give an outline: ``points``, or ``start`` and ``segments``."""

ENDS = ("start", "end")
"""Sides of a solid made from an outline that are no segment: the flat ones."""

_FULL_TURN = 2 * math.pi
_ANGLE_TOLERANCE = 1e-9
_LEVEL = 1e-6
"""Slope below which the face of a revolved line may come out as a plane or as a cone."""
_SEGMENT_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_NUMBERED = re.compile(r"^side[0-9]+$")


class SegmentSource(BaseModel):
    """A line, or an arc through a point, from the end of the segment before."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    to: PlanePoint = Field(description="Where the segment ends.")
    through: PlanePoint | None = Field(
        default=None, description="A point the arc passes through; without it, a line."
    )
    name: str | None = Field(
        default=None, description="Name of the side; by default side1, side2... by its place."
    )


@dataclass(frozen=True, slots=True)
class ProfileShape:
    """A checked shape made from an outline, in metres.

    The interface is that of :class:`omphys.infrastructure.gmsh.csg.Shape`.

    Parameters
    ----------
    kind : str
        ``polygon``, ``profile``, ``extrude`` or ``revolve``.
    contour : Contour
        The outline: in the xy plane, or (r, z) for ``revolve``.
    names : tuple of str
        The name of each segment.
    height : float, optional
        Length of an ``extrude`` along z, in m.
    angle : float, optional
        Turn of a ``revolve`` about z, in rad.
    motions : tuple of Motion, optional
        Where each copy goes (ADR 0066); empty for a shape left where its outline puts it.
    repeats : tuple of int, optional
        The count of each ``repeat``.
    """

    kind: str
    contour: Contour
    names: tuple[str, ...]
    height: float = 0.0
    angle: float = 0.0
    motions: tuple[Motion, ...] = ()
    repeats: tuple[int, ...] = ()

    @property
    def half(self) -> bool:
        """Never the half of a shape centred on the axis, as a disk can be."""
        return False

    @property
    def smallest(self) -> float:
        """Its smallest length, in m: that of a segment, or the height."""
        lengths = [segment.length for segment in self.contour.segments]
        return min(lengths + [self.height] * (self.height > 0))

    @property
    def dimension(self) -> int:
        """2 or 3."""
        return PROFILE_DIMENSION[self.kind]

    @property
    def full(self) -> bool:
        """Whether it goes all the way round the axis."""
        return self.kind == "revolve" and self.angle >= _FULL_TURN

    @property
    def on_axis(self) -> tuple[str, ...]:
        """The segments that lie on the axis of a ``revolve``, which make no face."""
        if self.kind != "revolve":
            return ()
        pairs = zip(self.names, self.contour.segments, strict=True)
        return tuple(name for name, segment in pairs if _is_axis(segment))

    @property
    def sides(self) -> tuple[str, ...]:
        """Names of the sides of the shape, which boundaries refer to."""
        gone = self.on_axis
        named = tuple(name for name in self.names if name not in gone)
        return (*named, *ENDS) if self.has_ends else named

    @property
    def has_ends(self) -> bool:
        """Whether it has the flat sides ``start`` and ``end``."""
        return self.dimension == 3 and not self.full

    def _segment(self, side: str) -> Segment:
        return self.contour.segments[self.names.index(side)]

    def _flattened(self, p: Sequence[float]) -> tuple[Point, float, float]:
        """Return a point in the plane of the outline, and how far it is past the two ends (m).

        The distances are to the start and to the end of the extrusion or turn, positive outside.
        """
        if self.kind == "extrude":
            return (p[0], p[1]), -p[2], p[2] - self.height
        if self.kind != "revolve":
            return (p[0], p[1]), abs(p[2]), abs(p[2])
        r = math.hypot(p[0], p[1])
        if self.full:
            return (r, p[2]), 0.0, 0.0
        turned = math.atan2(p[1], p[0]) % _FULL_TURN
        if turned <= self.angle:
            return (r, p[2]), 0.0, 0.0
        return (r, p[2]), r * (_FULL_TURN - turned), r * (turned - self.angle)

    def on_side(self, side: str, point: Sequence[float], tol: float) -> bool:
        """Whether ``point`` (x, y, z in m) lies on ``side`` of the shape, within ``tol``."""
        p = [float(v) for v in point[:3]] + [0.0] * (3 - len(point))
        if side in ENDS:
            if not self.has_ends:
                return False
            if self.kind == "extrude":
                off, flat = p[2] - (self.height if side == "end" else 0.0), (p[0], p[1])
            else:
                angle = self.angle if side == "end" else 0.0
                c, s = math.cos(angle), math.sin(angle)
                off, flat = c * p[1] - s * p[0], (c * p[0] + s * p[1], p[2])
            return abs(off) <= tol and self.contour.contains(flat, tol)
        if side not in self.names or (self.kind == "revolve" and _is_axis(self._segment(side))):
            return False
        flat, before, after = self._flattened(p)
        within = min(before, after) <= tol if self.kind == "revolve" else max(before, after) <= tol
        return within and self._segment(side).distance(flat) <= tol

    def is_flat(self, side: str) -> bool | None:
        """Whether a side is a straight line or a plane; ``None`` when it may be taken for one."""
        if side in ENDS:
            return True
        segment = self._segment(side)
        if self.kind != "revolve" or not segment.is_line:
            return segment.is_line
        rise = abs(segment.end[1] - segment.start[1]) / segment.length
        return True if rise == 0 else (None if rise < _LEVEL else False)

    def side_point(self, side: str, u: float, v: float) -> tuple[float, float, float]:
        """Point (m) of a side at the fractions ``u`` and ``v`` of its extent.

        On ``start`` and ``end``, the point is inside the outline, notches and all.
        """
        along = v
        if side in ENDS:
            along = float(side == "end")
            a, b = self.contour.inner_point(u, v)
        else:
            a, b = self._segment(side).point(u)
        return self._lifted(a, b, along)

    def _lifted(self, a: float, b: float, along: float) -> tuple[float, float, float]:
        """Return a point of the outline's plane at a fraction of the extrusion or turn."""
        if self.kind == "extrude":
            return (a, b, along * self.height)
        if self.kind == "revolve":
            return (a * math.cos(along * self.angle), a * math.sin(along * self.angle), b)
        return (a, b, 0.0)

    def side_box(self, side: str) -> tuple[list[float], list[float]]:
        """Lowest and highest corner (m) of a box that contains a side."""
        (a0, b0), (a1, b1) = self.contour.box() if side in ENDS else self._segment(side).box()
        if self.kind == "revolve" and side not in ENDS:
            return [-a1, -a1, b0], [a1, a1, b1]
        levels = [float(side == "end")] if side in ENDS else [0.0, 1.0]
        corners = [self._lifted(a, b, v) for a in (a0, a1) for b in (b0, b1) for v in levels]
        low = [min(x) for x in zip(*corners, strict=True)]
        return low, [max(x) for x in zip(*corners, strict=True)]

    def add(self, gmsh: Any) -> list[tuple[int, int]]:
        """Add every copy of the shape to the Gmsh model (OpenCASCADE); return the entities.

        A mirrored copy is made from the mirrored outline and then turned and moved, so that its
        surfaces stay exact and its cells are not inverted.
        """
        if not self.motions:
            return self._add(gmsh, self.contour)
        axis = 1 if self.kind == "revolve" else 0  # the outline's z, or its x
        normal = (0.0, 0.0, 1.0) if self.kind == "revolve" else (1.0, 0.0, 0.0)
        reflection = Motion().mirrored(normal, (0.0, 0.0, 0.0))
        image = self.contour.mirrored(axis) if any(m.flips for m in self.motions) else self.contour
        entities = []
        for motion in self.motions:
            copy = self._add(gmsh, image if motion.flips else self.contour)
            (reflection.followed_by(motion) if motion.flips else motion).place(gmsh, copy)
            entities += copy
        return entities

    def _add(self, gmsh: Any, contour: Contour) -> list[tuple[int, int]]:
        occ = gmsh.model.occ
        face = _add_face(gmsh, contour, upright=self.kind == "revolve")
        if self.dimension == 2:
            return [(2, face)]
        if self.kind == "extrude":
            made = occ.extrude([(2, face)], 0, 0, self.height)
        else:
            made = occ.revolve([(2, face)], 0, 0, 0, 0, 0, 1, self.angle)
        if self.full:  # the outline is inside the solid, not a face of it
            occ.remove([(2, face)], recursive=True)
        return [(int(d), int(t)) for d, t in made if d == 3]


def _add_face(gmsh: Any, contour: Contour, upright: bool) -> int:
    """Add the inside of an outline in the xy plane, or in xz when ``upright``."""
    occ = gmsh.model.occ
    segments = contour.segments

    def point(p: Point) -> int:
        return int(occ.addPoint(p[0], 0, p[1]) if upright else occ.addPoint(p[0], p[1], 0))

    corners = [point(segment.start) for segment in segments]
    curves, helpers = [], []
    for index, segment in enumerate(segments):
        ends = corners[index], corners[(index + 1) % len(corners)]
        if segment.is_line:
            curves.append(int(occ.addLine(*ends)))
            continue
        middle = point(segment.point(0.5))
        helpers.append((0, middle))
        curves.append(int(occ.addCircleArc(ends[0], middle, ends[1], center=False)))
    if contour.signed_area < 0:  # counter-clockwise, so that the cells are too
        curves = [-curve for curve in reversed(curves)]
    face = int(occ.addPlaneSurface([occ.addCurveLoop(curves)]))
    if helpers:
        occ.remove(helpers)
    return face


# --------------------------------------------------------------------------- reading


def _is_axis(segment: Segment) -> bool:
    return segment.is_line and segment.start[0] == 0 == segment.end[0]


def _plane_point(values: Sequence[Length], where: Location) -> Point:
    x, y = (meters(value, (*where, index)) for index, value in enumerate(values))
    return (x, y)


def _segment_name(name: str | None, index: int, taken: Sequence[str], where: Location) -> str:
    """Check the name of a segment, or give it one by its place.

    Raises
    ------
    SimulationError
        If it cannot be a side's name, or another side has it.
    """
    numbered = f"side{index + 1}"
    if name is None:
        return numbered
    problem = ""
    if not _SEGMENT_NAME.match(name):
        problem = "a side's name has letters, digits, _ and - (no dots), and starts with a letter"
    elif name in ENDS:
        problem = "start and end are the flat sides of a solid made from an outline"
    elif _NUMBERED.match(name) and name != numbered:
        problem = "side1, side2... are the segments without a name, by their place"
    elif name in taken:
        problem = f"segment {list(taken).index(name) + 1} has this name already"
    if problem:
        raise SimulationError(f"{dotted(where)}: {name!r}: {problem}", where)
    return name


def read_outline(
    points: Sequence[Sequence[Length]] | None,
    start: Sequence[Length] | None,
    segments: Sequence[SegmentSource] | None,
    where: Location,
    axis: bool = False,
) -> tuple[Contour, tuple[str, ...]]:
    """Read the outline of a shape, from ``points`` or from ``start`` and ``segments``.

    Parameters
    ----------
    points, start, segments
        The fields of the shape, as checked by the schema: the first or the other two.
    where : Location
        Location of the shape in the model file.
    axis : bool, optional
        The outline is turned about its second axis: it must stay on one side of it, and a point
        on the axis up to rounding is put on it.

    Returns
    -------
    tuple
        The outline and the name of each segment.

    Raises
    ------
    SimulationError
        At the point or segment at fault: if a value is no length, the outline does not close,
        crosses or touches itself, or a name cannot be used; with ``axis``, if it crosses the
        axis or touches it at a point.
    """
    places: list[Location]
    names: list[str] = []

    def read(values: Sequence[Length], place: Location) -> Point:
        x, y = _plane_point(values, place)
        if axis and x < -TOUCH:
            msg = (
                f"{dotted(place)}: the outline of a revolve is given as (r, z) and must not cross "
                f"the axis, r = 0; this point is at r = {x:g} m"
            )
            raise SimulationError(msg, (*place, 0))
        return (0.0 if axis and abs(x) <= TOUCH else x, y)

    if points is not None:
        places = [(*where, "points", index) for index in range(len(points))]
        corners = [read(values, place) for values, place in zip(points, places, strict=True)]
        if len(corners) > 2 and math.dist(corners[0], corners[-1]) <= TOUCH:
            msg = (
                f"{dotted(places[-1])}: the last point repeats the first; the outline closes by "
                "itself, so take it out"
            )
            raise SimulationError(msg, places[-1])
        if len(corners) < 3:
            msg = f"{dotted(where)}.points: a polygon needs three points or more"
            raise SimulationError(msg, (*where, "points"))
        ends = [*corners[1:], corners[0]]
        chain = [Segment(a, b) for a, b in zip(corners, ends, strict=True)]
        names = [f"side{index + 1}" for index in range(len(corners))]
    else:
        assert start is not None and segments is not None  # checked by the caller
        places = [(*where, "segments", index) for index in range(len(segments))]
        first = here = read(start, (*where, "start"))
        chain = []
        for index, (segment, place) in enumerate(zip(segments, places, strict=True)):
            names.append(_segment_name(segment.name, index, names, (*place, "name")))
            end = read(segment.to, (*place, "to"))
            if index == len(segments) - 1:
                if math.dist(end, first) > TOUCH:
                    last, begin = (f"({p[0]:g}, {p[1]:g}) m" for p in (end, first))
                    msg = (
                        f"{dotted(place)}.to: the outline does not close: it ends at {last} "
                        f"and starts at {begin}; "
                        "end the last segment at start, or add one that does"
                    )
                    raise SimulationError(msg, (*place, "to"))
                end = first
            if segment.through is None:
                chain.append(Segment(here, end))
            else:
                through = (*place, "through")
                try:
                    middle = _plane_point(segment.through, through)
                    chain.append(Segment.arc(here, middle, end))
                except ContourError as error:
                    raise SimulationError(f"{dotted(through)}: {error}", through) from error
            here = end
    try:
        contour = Contour(tuple(chain))
    except ContourError as error:
        place = places[error.segment]
        other = "" if error.other is None else f"; the other is {names[error.other]}"
        msg = f"{dotted(place)} ({names[error.segment]}): {error}{other}"
        raise SimulationError(msg, place) from error
    if axis:
        _check_axis(contour, names, places)
    return contour, tuple(names)


def _check_axis(contour: Contour, names: Sequence[str], places: Sequence[Location]) -> None:
    """Raise if an outline to be turned crosses the axis, or touches it at a point only.

    Raises
    ------
    SimulationError
        At the segment at fault.
    """
    lowest = [segment.box()[0][0] for segment in contour.segments]
    for place, name, reached in zip(places, names, lowest, strict=True):
        if reached < -TOUCH:
            msg = (
                f"{dotted(place)} ({name}): the arc crosses the axis of the revolve; it reaches "
                f"r = {reached:g} m"
            )
            raise SimulationError(msg, place)
    for index, segment in enumerate(contour.segments):
        if segment.start[0] == 0:  # one of the two at this corner must run along the axis
            alone = not _is_axis(segment) and not _is_axis(contour.segments[index - 1])
        else:
            alone = segment.end[0] != 0 and lowest[index] <= TOUCH
        if alone:
            msg = (
                f"{dotted(places[index])} ({names[index]}): the outline touches the axis of the "
                "revolve at one point, where the solid would meet itself; leave a gap, or run a "
                "segment along the axis"
            )
            raise SimulationError(msg, places[index])


def read_angle(value: str | None, where: Location) -> float:
    """Read the turn of a ``revolve``, in rad; a full one when it is not given.

    Raises
    ------
    SimulationError
        If it is not an angle above zero and up to a full turn.
    """
    if value is None:
        return _FULL_TURN
    angle = radians(value, where)
    if not _ANGLE_TOLERANCE < angle <= _FULL_TURN + _ANGLE_TOLERANCE:
        msg = f"{dotted(where)} must be above zero and at most a full turn (360 deg), got {value}"
        raise SimulationError(msg, where)
    return _FULL_TURN if angle >= _FULL_TURN - _ANGLE_TOLERANCE else angle
