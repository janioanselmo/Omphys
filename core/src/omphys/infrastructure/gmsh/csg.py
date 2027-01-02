"""``GeometryMesher`` adapter: Gmsh shapes combined by booleans (ADR 0046).

``geometry.source.shapes`` names primitive shapes; ``regions`` builds each
region from them with boolean operations (OpenCASCADE); ``boundaries`` names
the outer faces of the result by the side of the shape they lie on::

    geometry:
      space: 3d
      regions: [shell]
      boundaries: [inside, outside]
      source:
        shapes:
          ball: {primitive: sphere, radius: 2 cm}
          hole: {primitive: sphere, radius: 1 cm}
        regions:
          shell: {difference: [ball, hole]}     # also union, intersection; nest freely
        boundaries:
          inside: hole.outer                     # faces lying on the sphere of hole
          outside: [ball.outer]

Shapes: ``interval`` (1d), ``rectangle``, ``disk``, ``annulus`` (2d and
2d_axisymmetric), ``box``, ``cylinder`` and ``sphere`` (3d); and those made from an
outline of lines and arcs (:mod:`.profiles`, ADR 0066): ``polygon`` and ``profile``
(2d and 2d_axisymmetric), ``extrude`` and ``revolve`` (3d). In
2d_axisymmetric, x is the radius r and y the axial coordinate z; a disk or an
annulus centred on the axis (r = 0) is its half at r >= 0 (a sphere or a
spherical shell once revolved), with the side ``axis``.

A shape may be turned, mirrored, moved and repeated (``rotate``, ``mirror``, ``move``,
``repeat``; :mod:`.transforms`, ADR 0066). Its sides go with it: ``plate.xmax`` is the
side that was at the highest x before the plate was turned. ``hole.outer`` of a repeated
shape is that side of every copy, and ``hole[2].outer`` of the second one.

Regions are fragmented together, so the mesh is conforming across them;
regions must not overlap. A boundary takes the outer faces (2D: edges; 1D:
points) of the result lying on the named sides (:mod:`.sides`); faces between two
regions are interfaces (ADR 0020), found from the mesh. OpenCASCADE merges the aligned
faces of a union; where that would join sides with different names, the pieces are kept
apart. The mapping is reported in the run manifest. Gmsh, dolfinx and mpi4py are
imported inside the functions.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from omphys.application.dto.schema import NameList
from omphys.application.ports.documents import Location, dotted
from omphys.application.ports.preview import FaceSides
from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.application.use_cases.geometry_extent import Extent
from omphys.domain.geometry import Contour, Space
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.common import (
    GmshPlan,
    apply_mesh_settings,
    check_mesh_settings,
    mesh_plan,
    model_tags,
    outer_boundary_names,
    small_shapes_told,
    tag_interfaces,
)
from omphys.infrastructure.gmsh.locations import (
    SOURCE,
    in_source,
    malformed,
    meters,
    names_location,
)
from omphys.infrastructure.gmsh.periodic import match_sides
from omphys.infrastructure.gmsh.profiles import (
    ENDS,
    OUTLINE,
    PROFILE_DIMENSION,
    PlanePoint,
    ProfileShape,
    SegmentSource,
    read_angle,
    read_outline,
)
from omphys.infrastructure.gmsh.sides import Sides, SideShape, find_sides, list_sides
from omphys.infrastructure.gmsh.transforms import (
    MAX_REPEATS,
    TRANSFORMS,
    Angle,
    MirrorSource,
    Motion,
    RepeatSource,
    RotateSource,
    copy_suffixes,
    read_motions,
)

Length = str | float
"""A length with its unit, e.g. ``"2 cm"``."""

ShapeKind = Literal[
    "interval",
    "rectangle",
    "box",
    "disk",
    "annulus",
    "cylinder",
    "sphere",
    "polygon",
    "profile",
    "extrude",
    "revolve",
]

SHAPE_DIMENSION: dict[str, int] = {
    "interval": 1,
    "rectangle": 2,
    "disk": 2,
    "annulus": 2,
    "box": 3,
    "cylinder": 3,
    "sphere": 3,
    **PROFILE_DIMENSION,
}
"""Dimension of each kind of shape."""

PRIMITIVES_KEY = "x-omphys-primitives"
"""Schema keyword of a shape's field: ``required`` or ``optional`` for each primitive with it."""

OPERATIONS = ("union", "difference", "intersection")
"""Boolean operations of a region expression."""

_BOX_SIDES = ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")


def _mark_fields(schema: dict[str, Any]) -> None:
    """Say in a shape's schema which primitives take each field, for the forms (ADR 0036)."""
    for kind, (required, optional) in _FIELDS.items():
        for need, names in (("required", required), ("optional", optional)):
            for name in sorted(names):
                schema["properties"][name].setdefault(PRIMITIVES_KEY, {})[kind] = need
        for name in TRANSFORMS:
            schema["properties"][name].setdefault(PRIMITIVES_KEY, {})[kind] = "optional"


class ShapeSource(BaseModel):
    """A primitive shape; lengths carry their unit.

    - ``interval``, ``rectangle``, ``box``: ``size`` (one length per axis) and
      ``origin`` (the lowest corner; default the origin).
    - ``disk``, ``sphere``: ``radius`` and ``center``; ``inner_radius`` makes
      it hollow (a disk with a hole is an annulus).
    - ``annulus``: ``inner_radius``, ``outer_radius`` and ``center``.
    - ``cylinder``: ``radius``, ``height``, ``axis`` (``x``, ``y`` or ``z``,
      default ``z``) and ``origin`` (centre of the bottom face);
      ``inner_radius`` makes it a tube.
    - ``polygon``: ``points``, joined by lines, the last to the first.
    - ``profile``: ``start`` and ``segments``, lines and arcs that come back to it.
    - ``extrude``: an outline in the xy plane (``points``, or ``start`` and ``segments``)
      and ``height``, along z.
    - ``revolve``: an outline in (r, z), turned about the z axis by ``angle`` (default: a
      full turn).

    Every shape also takes ``rotate``, ``mirror``, ``move`` and ``repeat``, applied in this
    order to the shape made by the fields above (ADR 0066).
    """

    model_config = ConfigDict(extra="forbid", frozen=True, json_schema_extra=_mark_fields)

    primitive: ShapeKind
    size: list[Length] | None = Field(default=None, min_length=1, max_length=3)
    origin: list[Length] | None = None
    center: list[Length] | None = None
    radius: Length | None = None
    inner_radius: Length | None = None
    outer_radius: Length | None = None
    height: Length | None = None
    axis: Literal["x", "y", "z"] | None = None
    points: list[PlanePoint] | None = Field(
        default=None,
        min_length=3,
        description="Corners of the outline, joined by lines; it closes by itself.",
    )
    start: PlanePoint | None = Field(
        default=None, description="Where the first segment of the outline starts."
    )
    segments: list[SegmentSource] | None = Field(
        default=None,
        min_length=2,
        description="Lines and arcs of the outline, in order; the last ends at start.",
    )
    angle: Angle | None = Field(
        default=None, description="Turn of a revolve about z; a full turn when not given."
    )
    rotate: RotateSource | None = Field(
        default=None, description="Turn the shape: angle, center and, in 3d, axis."
    )
    mirror: MirrorSource | None = Field(
        default=None,
        description="Reflect the shape across the plane (2d: line) through point, with normal.",
    )
    move: list[Length] | None = Field(
        default=None,
        min_length=1,
        max_length=3,
        description="Displace the shape: one length per axis.",
    )
    repeat: RepeatSource | list[RepeatSource] | None = Field(
        default=None,
        description=(
            "Copies of the shape: count and step (along a line), or count, angle, center "
            "and axis (around an axis). A list of two or three makes a grid."
        ),
    )


class UnionExpression(BaseModel):
    """Every point of any operand."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    union: list[CsgExpression] = Field(min_length=2)


class DifferenceExpression(BaseModel):
    """The first operand without the others."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    difference: list[CsgExpression] = Field(min_length=2)


class IntersectionExpression(BaseModel):
    """The points common to every operand."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    intersection: list[CsgExpression] = Field(min_length=2)


type CsgExpression = str | UnionExpression | DifferenceExpression | IntersectionExpression
"""A shape's name or a boolean operation on two or more expressions."""

UnionExpression.model_rebuild()
DifferenceExpression.model_rebuild()
IntersectionExpression.model_rebuild()


class CsgSource(BaseModel):
    """Shapes combined by union, difference and intersection as the geometry (ADR 0046)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    shapes: dict[str, ShapeSource] = Field(min_length=1)
    regions: dict[str, CsgExpression] = Field(min_length=1)
    boundaries: dict[str, NameList] = Field(default_factory=dict)


# --------------------------------------------------------------------------- shapes


@dataclass(frozen=True, slots=True)
class Shape:
    """A checked primitive shape, in metres.

    Parameters
    ----------
    kind : str
        ``interval``, ``rectangle``, ``box``, ``disk`` (also an annulus),
        ``cylinder`` or ``sphere``.
    origin : tuple of float
        Lowest corner (interval, rectangle, box), centre (disk, sphere) or
        centre of the bottom face (cylinder), in m; as many values as the
        shape's dimension.
    size : tuple of float, optional
        Length along each axis (interval, rectangle, box), in m.
    radius, inner_radius : float, optional
        Outer and inner radius (disk, cylinder, sphere), in m; an inner
        radius of 0 means a solid shape.
    height : float, optional
        Length of a cylinder along its axis, in m.
    axis : int, optional
        Axis of a cylinder: 0, 1 or 2 (x, y, z).
    half : bool, optional
        A 2d_axisymmetric disk centred on the axis: only its half at x >= 0.
    motions : tuple of Motion, optional
        Where each copy of the shape goes (ADR 0066); empty for a shape left where its
        fields put it. The fields above, ``on_side``, ``side_point`` and ``side_box`` are
        of the shape before these; :func:`placed` gives each copy where it is.
    repeats : tuple of int, optional
        The count of each ``repeat``; empty when the shape is not repeated.
    """

    kind: str
    origin: tuple[float, ...]
    size: tuple[float, ...] = ()
    radius: float = 0.0
    inner_radius: float = 0.0
    height: float = 0.0
    axis: int = 2
    half: bool = False
    motions: tuple[Motion, ...] = ()
    repeats: tuple[int, ...] = ()

    @property
    def dimension(self) -> int:
        """1, 2 or 3."""
        return SHAPE_DIMENSION[self.kind]

    @property
    def smallest(self) -> float:
        """Its smallest length, in m; of a hollow shape, also that of its wall."""
        lengths = (*self.size, self.height, self.inner_radius, self.radius - self.inner_radius)
        return min(length for length in lengths if length > 0)

    @property
    def measure(self) -> float:
        """Length, area or volume of one copy, in m, m^2 or m^3."""
        if self.size:
            return math.prod(self.size)
        if self.kind == "sphere":
            return 4 / 3 * math.pi * (self.radius**3 - self.inner_radius**3)
        ring = math.pi * (self.radius**2 - self.inner_radius**2)
        return ring * self.height if self.kind == "cylinder" else ring / (2 if self.half else 1)

    @property
    def sides(self) -> tuple[str, ...]:
        """Names of the sides of the shape, which boundaries refer to."""
        if self.kind in ("interval", "rectangle", "box"):
            return _BOX_SIDES[: 2 * self.dimension]
        named: tuple[str, ...] = ("outer",)
        if self.inner_radius > 0:
            named = ("inner", *named)
        if self.kind == "cylinder":
            named = ("bottom", "top", *named)
        if self.half:
            named = (*named, "axis")
        return named

    def on_side(self, side: str, point: Sequence[float], tol: float) -> bool:
        """Whether ``point`` (x, y, z in m) lies on ``side`` of the shape, within ``tol``."""
        p = [float(v) for v in point[:3]] + [0.0] * (3 - len(point))
        if self.kind in ("interval", "rectangle", "box"):
            return self._on_box_side(side, p, tol)
        if self.kind == "cylinder":
            return self._on_cylinder_side(side, p, tol)
        n = self.dimension
        distance = math.dist(p[:n], self.origin[:n])
        if side == "outer":
            return abs(distance - self.radius) <= tol and (not self.half or p[0] >= -tol)
        if side == "inner":
            return self.inner_radius > 0 and abs(distance - self.inner_radius) <= tol
        if side == "axis" and self.half:
            along = abs(p[1] - self.origin[1])
            return abs(p[0]) <= tol and self.inner_radius - tol <= along <= self.radius + tol
        return False

    def is_flat(self, side: str) -> bool:
        """Whether a side is a straight line or a plane."""
        return side not in ("inner", "outer")

    def side_point(self, side: str, u: float, v: float) -> tuple[float, float, float]:
        """Point (m) of a side at the fractions ``u`` and ``v`` of its extent.

        A side of a 2D shape uses only ``u``; the ends of an interval use neither.
        """
        p = list(self.origin) + [0.0] * (3 - len(self.origin))
        if self.kind in ("interval", "rectangle", "box"):
            index = "xyz".index(side[0])
            along = iter((u, v))
            for axis in range(self.dimension):
                part = float(side.endswith("max")) if axis == index else next(along)
                p[axis] += part * self.size[axis]
            return (p[0], p[1], p[2])
        if self.half and side == "axis":
            reach = self.radius - self.inner_radius
            height = 2 * u * reach  # below the centre, then above it
            p[1] += height - self.radius if u < 0.5 else self.inner_radius + height - reach
            return (0.0, p[1], 0.0)
        radius = self.inner_radius if side == "inner" else self.radius
        if self.kind == "disk":
            angle = math.pi * (u - 0.5) if self.half else 2 * math.pi * u
            return (p[0] + radius * math.cos(angle), p[1] + radius * math.sin(angle), 0.0)
        angle = 2 * math.pi * u
        if self.kind == "sphere":
            across, up = radius * math.sin(math.pi * v), radius * math.cos(math.pi * v)
            return (p[0] + across * math.cos(angle), p[1] + across * math.sin(angle), p[2] + up)
        level = v * self.height
        if side in ("bottom", "top"):
            radius = self.inner_radius + v * (self.radius - self.inner_radius)
            level = self.height if side == "top" else 0.0
        first, second = (axis for axis in range(3) if axis != self.axis)
        p[self.axis] += level
        p[first] += radius * math.cos(angle)
        p[second] += radius * math.sin(angle)
        return (p[0], p[1], p[2])

    def side_box(self, side: str) -> tuple[list[float], list[float]]:
        """Lowest and highest corner (m) of a box that contains a side.

        A side is a rectangle or part of a circle, cylinder or sphere along the axes: its
        extremes are at the quarters of its extent.
        """
        quarters = (0.0, 0.25, 0.5, 0.75, 1.0)
        extremes = [self.side_point(side, u, v) for u in quarters for v in quarters]
        low = [min(x) for x in zip(*extremes, strict=True)]
        return low, [max(x) for x in zip(*extremes, strict=True)]

    def _on_box_side(self, side: str, p: list[float], tol: float) -> bool:
        index = "xyz".index(side[0])
        if index >= self.dimension:
            return False
        low, high = self.origin[index], self.origin[index] + self.size[index]
        level = low if side.endswith("min") else high
        if abs(p[index] - level) > tol:
            return False
        for other in range(self.dimension):
            if other == index:
                continue
            start = self.origin[other]
            if not start - tol <= p[other] <= start + self.size[other] + tol:
                return False
        return all(abs(p[other]) <= tol for other in range(self.dimension, 3))

    def _on_cylinder_side(self, side: str, p: list[float], tol: float) -> bool:
        along = p[self.axis] - self.origin[self.axis]
        across = math.dist(
            [p[i] for i in range(3) if i != self.axis],
            [self.origin[i] for i in range(3) if i != self.axis],
        )
        if side in ("outer", "inner"):
            radius = self.radius if side == "outer" else self.inner_radius
            within = -tol <= along <= self.height + tol
            return radius > 0 and abs(across - radius) <= tol and within
        if side in ("bottom", "top"):
            level = 0.0 if side == "bottom" else self.height
            within = self.inner_radius - tol <= across <= self.radius + tol
            return abs(along - level) <= tol and within
        return False

    def add(self, gmsh: Any) -> list[tuple[int, int]]:
        """Add every copy of the shape to the Gmsh model (OpenCASCADE); return the entities."""
        if not self.motions:
            return self._add(gmsh)
        entities = []
        for motion in self.motions:
            copy = self._add(gmsh)
            (self._reflection().followed_by(motion) if motion.flips else motion).place(gmsh, copy)
            entities += copy
        return entities

    def _reflection(self) -> Motion:
        """Return a reflection that takes the shape onto itself.

        Every primitive has one, so a mirrored shape is built as a turned one, with its
        orientation kept and its surfaces exact; only its side names are mirrored.
        """
        if self.size:
            axis, level = 0, self.origin[0] + self.size[0] / 2
        elif self.half:
            axis, level = 1, self.origin[1]
        else:
            axis = 1 if self.kind == "cylinder" and self.axis == 0 else 0
            level = self.origin[axis]
        normal = (float(axis == 0), float(axis == 1), 0.0)
        return Motion().mirrored(normal, (level * normal[0], level * normal[1], 0.0))

    def _add(self, gmsh: Any) -> list[tuple[int, int]]:
        occ = gmsh.model.occ
        o = list(self.origin) + [0.0] * (3 - len(self.origin))
        if self.kind == "interval":
            start = occ.addPoint(o[0], 0, 0)
            end = occ.addPoint(o[0] + self.size[0], 0, 0)
            return [(1, int(occ.addLine(start, end)))]
        if self.kind == "rectangle":
            return [(2, int(occ.addRectangle(o[0], o[1], 0, self.size[0], self.size[1])))]
        if self.kind == "box":
            return [(3, int(occ.addBox(*o, *self.size)))]
        if self.kind == "disk":
            entities = self._hollow(gmsh, lambda r: occ.addDisk(o[0], o[1], 0, r, r))
            if self.half:
                cut = occ.addRectangle(0, o[1] - self.radius, 0, self.radius, 2 * self.radius)
                entities, _ = occ.intersect(entities, [(2, cut)])
            return [(int(d), int(t)) for d, t in entities]
        if self.kind == "sphere":
            return self._hollow(gmsh, lambda r: occ.addSphere(o[0], o[1], o[2], r))
        direction = [0.0, 0.0, 0.0]
        direction[self.axis] = self.height

        def cylinder(radius: float, overshoot: float = 0.0) -> int:
            base = list(o)
            base[self.axis] -= overshoot
            length = [d * (1 + 2 * overshoot / self.height) for d in direction]
            return int(occ.addCylinder(*base, *length, radius))

        outer = cylinder(self.radius)
        if self.inner_radius <= 0:
            return [(3, outer)]
        bore = cylinder(self.inner_radius, self.height)
        result, _ = occ.cut([(3, outer)], [(3, bore)])
        return [(int(d), int(t)) for d, t in result]

    def _hollow(self, gmsh: Any, add: Any) -> list[tuple[int, int]]:
        dim = self.dimension
        outer = int(add(self.radius))
        if self.inner_radius <= 0:
            return [(dim, outer)]
        result, _ = gmsh.model.occ.cut([(dim, outer)], [(dim, int(add(self.inner_radius)))])
        return [(int(d), int(t)) for d, t in result]


type AnyShape = Shape | ProfileShape
"""A checked shape: a primitive, or one made from an outline."""


@dataclass(frozen=True, slots=True)
class PlacedShape:
    """One copy of a shape, where its motion puts it; the sides are those of the shape.

    Parameters
    ----------
    shape : Shape or ProfileShape
        The shape, as its own fields make it.
    motion : Motion
        Where this copy goes.
    """

    shape: AnyShape
    motion: Motion

    @property
    def sides(self) -> tuple[str, ...]:
        """Names of the sides, those of the shape."""
        return self.shape.sides

    def on_side(self, side: str, point: Sequence[float], tol: float) -> bool:
        """Whether ``point`` (x, y, z in m) lies on ``side`` of this copy, within ``tol``."""
        return self.shape.on_side(side, self.motion.inverse(point), tol)

    def is_flat(self, side: str) -> bool | None:
        """Whether a side is a straight line or a plane; ``None`` when it may be."""
        return self.shape.is_flat(side)

    def side_point(self, side: str, u: float, v: float) -> tuple[float, float, float]:
        """Point (m) of a side of this copy at the fractions ``u`` and ``v`` of its extent."""
        return self.motion.apply(self.shape.side_point(side, u, v))

    def side_box(self, side: str) -> tuple[list[float], list[float]]:
        """Lowest and highest corner (m) of a box that contains a side of this copy.

        It is the box of the corners of the side's own box: larger than needed after a turn.
        """
        low, high = self.shape.side_box(side)
        corners = [
            self.motion.apply((x, y, z))
            for x in (low[0], high[0])
            for y in (low[1], high[1])
            for z in (low[2], high[2])
        ]
        return (
            [min(x) for x in zip(*corners, strict=True)],
            [max(x) for x in zip(*corners, strict=True)],
        )


def placed(shapes: Mapping[str, AnyShape]) -> dict[str, SideShape]:
    """Return every copy of every shape where it is, by the name the boundaries give it.

    A shape with no transformation is itself; a transformed one keeps its name; the copies
    of a repeated one are ``name[1]``, ``name[2]``... (``name[1,1]``... with two repeats).
    """
    copies: dict[str, SideShape] = {}
    for name, shape in shapes.items():
        if not shape.motions:
            copies[name] = shape
            continue
        suffixes = copy_suffixes(shape.repeats)
        for suffix, motion in zip(suffixes, shape.motions, strict=True):
            copies[name + suffix] = PlacedShape(shape, motion)
    return copies


def copy_names(shapes: Mapping[str, AnyShape], written: str) -> list[str]:
    """Return the copies that a shape written in a boundary stands for (see :func:`placed`)."""
    shape = shapes.get(written)
    if shape is None or not shape.repeats:
        return [written]
    return [written + suffix for suffix in copy_suffixes(shape.repeats)]


def _positive(value: Length, where: Location) -> float:
    length = meters(value, where)
    if length <= 0:
        msg = f"{dotted(where)} must be a positive length, got {value}"
        raise SimulationError(msg, where)
    return length


def _point(values: list[Length] | None, count: int, where: Location) -> tuple[float, ...]:
    if values is None:
        return (0.0,) * count
    if len(values) != count:
        msg = f"{dotted(where)} needs {count} value(s), got {len(values)}"
        raise SimulationError(msg, where)
    return tuple(meters(v, (*where, i)) for i, v in enumerate(values))


_FIELDS: dict[str, tuple[set[str], set[str]]] = {
    # kind: (required, optional), besides ``primitive``
    "interval": ({"size"}, {"origin"}),
    "rectangle": ({"size"}, {"origin"}),
    "box": ({"size"}, {"origin"}),
    "disk": ({"radius"}, {"center", "inner_radius"}),
    "annulus": ({"inner_radius", "outer_radius"}, {"center"}),
    "cylinder": ({"radius", "height"}, {"origin", "axis", "inner_radius"}),
    "sphere": ({"radius"}, {"center", "inner_radius"}),
    "polygon": ({"points"}, set()),
    "profile": ({"start", "segments"}, set()),
    "extrude": ({"height"}, set(OUTLINE)),
    "revolve": (set(), {*OUTLINE, "angle"}),
}


def fields_of(kind: str) -> tuple[frozenset[str], frozenset[str]]:
    """Return the fields that a kind of shape requires and those it may have."""
    required, optional = _FIELDS[kind]
    return frozenset(required), frozenset(optional)


def a_kind(kind: str) -> str:
    """Return a kind of shape with its article: ``a box``, ``an annulus``."""
    return f"{'an' if kind[0] in 'aeiou' else 'a'} {kind}"


def check_fields(
    spec: BaseModel, kind: str, where: Location, ignore: frozenset[str] = frozenset()
) -> None:
    """Raise unless ``spec`` gives the fields of its kind of shape and no other.

    Raises
    ------
    SimulationError
        Naming the missing or extra fields.
    """
    given = {
        name
        for name in spec.model_fields_set
        if getattr(spec, name) is not None and name != "primitive" and name not in TRANSFORMS
    } - ignore
    required, optional = _FIELDS[kind]
    if kind in ("extrude", "revolve"):
        # One of the two ways to give an outline: complete the one that is started.
        outline = {"start", "segments"} if given & {"start", "segments"} else {"points"}
        if not given & set(OUTLINE):
            msg = (
                f"{dotted(where)}: {a_kind(kind)} takes an outline: points, or start and segments"
            )
            raise SimulationError(msg, where)
        required, optional = required | outline, optional - set(OUTLINE)
    missing = sorted(required - given - ignore)
    extra = sorted(given - required - optional)
    if missing or extra:
        takes = ", ".join(sorted(required))
        also = f" (optional: {', '.join(sorted(optional))})" if optional else ""
        problems = []
        if missing:
            problems.append(f"missing {', '.join(missing)}")
        if extra:
            problems.append(f"{', '.join(extra)} does not apply")
        msg = f"{dotted(where)}: {a_kind(kind)} takes {takes}{also}; {'; '.join(problems)}"
        raise SimulationError(msg, names_location(where, missing, extra))


def build_shape(spec: ShapeSource, space: Space, where: Location) -> AnyShape:
    """Check a shape against the model's space and return it in metres.

    Raises
    ------
    SimulationError
        If the shape does not fit the space, misses a field or has one that
        does not apply, a length is not positive or has no length unit, the
        inner radius is not below the outer one, an outline does not close or
        meets itself, the outline of a ``revolve`` or a 2d_axisymmetric shape
        crosses the axis, as made or after its transformations, or one of these
        is not valid (:func:`~omphys.infrastructure.gmsh.transforms.read_motions`).
    """
    shape = _base_shape(spec, space, where)
    motions, repeats = read_motions(
        spec.rotate, spec.mirror, spec.move, spec.repeat, space.dimension, where
    )
    if not motions:
        return shape
    if len(repeats) > MAX_REPEATS:
        msg = f"{dotted(where)}.repeat: at most {MAX_REPEATS} repeats, got {len(repeats)}"
        raise SimulationError(msg, (*where, "repeat"))
    if space is Space.AXISYMMETRIC:
        _keep_axis(spec, shape, motions, where)
    return replace(shape, motions=motions, repeats=repeats)


def _keep_axis(
    spec: ShapeSource, shape: AnyShape, motions: Sequence[Motion], where: Location
) -> None:
    """Raise if a copy of a 2d_axisymmetric shape leaves r >= 0, or a half disk the axis.

    Raises
    ------
    SimulationError
        At ``repeat`` when the first copy is in place, otherwise at the last transformation.
    """
    text = dotted(where)
    given = [name for name in TRANSFORMS[:3] if getattr(spec, name) is not None]
    if isinstance(shape, ProfileShape):
        tol = _slack(shape.contour)
    else:
        tol = 1e-9 * (shape.radius or max(shape.size))
    first = _off_axis(shape, motions[0], tol)[0]
    for index, motion in enumerate(motions):
        key = given[-1] if given and (first or not index) else "repeat"
        which = f"copy {index + 1} of {text}" if len(motions) > 1 else text
        wrong, lowest = _off_axis(shape, motion, tol)
        if not wrong:
            continue
        if shape.half:
            msg = (
                f"{which}: a {shape.kind} centred on the axis is its half at r >= 0, and stays "
                "so only if it moves along the axis (y) or is mirrored across a line normal "
                "to it; give it a centre off the axis to place it freely"
            )
        else:
            msg = (
                f"{which}: a 2d_axisymmetric shape must lie at r >= 0 (x is the radius); "
                f"after {key} it reaches r = {lowest:g} m"
            )
        raise SimulationError(msg, (*where, key))


def _slack(contour: Contour) -> float:
    """Return how far across the axis an outline may be by rounding, in m."""
    low, high = contour.box()
    return 1e-9 * math.dist(low, high)


def _off_axis(shape: AnyShape, motion: Motion, tol: float) -> tuple[bool, float]:
    """Whether a moved 2d_axisymmetric shape is no longer valid, and its lowest r (m)."""
    if isinstance(shape, ProfileShape):
        lowest = _lowest_radius(shape.contour, motion)
        return lowest < -tol, lowest
    if shape.half:
        a = motion.matrix
        kept = abs(a[0] - 1) <= 1e-9 and abs(a[1]) <= 1e-9 and abs(motion.offset[0]) <= tol
        return not kept, 0.0
    if shape.kind == "disk":
        lowest = motion.apply(shape.origin)[0] - shape.radius
    else:
        x, y = shape.origin
        dx, dy = shape.size
        corners = [(x, y), (x + dx, y), (x, y + dy), (x + dx, y + dy)]
        lowest = min(motion.apply(corner)[0] for corner in corners)
    return lowest < -tol, lowest


def _lowest_radius(contour: Contour, motion: Motion) -> float:
    """Return the lowest x (m) that an outline reaches once moved in its plane."""
    lowest = math.inf
    for segment in contour.segments:
        if segment.center is not None:
            # The point of the circle that the motion takes to the lowest x, if it is on the arc.
            a, b = motion.matrix[0], motion.matrix[1]
            (x, y), r = segment.center, segment.radius
            leftmost = (x - r * a, y - r * b)
            if segment.distance(leftmost) <= 1e-9 * r:
                lowest = min(lowest, motion.apply(leftmost)[0])
        lowest = min(lowest, motion.apply(segment.start)[0])
    return lowest


def _profile_shape(spec: ShapeSource, space: Space, where: Location) -> ProfileShape:
    """Read a shape made from an outline.

    Raises
    ------
    SimulationError
        At the point, segment or field at fault.
    """
    kind = spec.primitive
    contour, names = read_outline(
        spec.points, spec.start, spec.segments, where, axis=kind == "revolve"
    )
    if space is Space.AXISYMMETRIC:
        for index, segment in enumerate(contour.segments):
            lowest = segment.box()[0][0]
            if lowest < -_slack(contour):
                place = (*where, "points" if spec.points is not None else "segments", index)
                msg = (
                    f"{dotted(place)} ({names[index]}): a 2d_axisymmetric {kind} must lie at "
                    f"r >= 0 (x is the radius); this segment reaches r = {lowest:g} m"
                )
                raise SimulationError(msg, place)
    height = angle = 0.0
    if kind == "extrude":
        assert spec.height is not None  # checked by check_fields
        height = _positive(spec.height, (*where, "height"))
    elif kind == "revolve":
        angle = read_angle(spec.angle, (*where, "angle"))
    return ProfileShape(kind, contour, names, height, angle)


def _base_shape(spec: ShapeSource, space: Space, where: Location) -> AnyShape:
    kind = spec.primitive
    text = dotted(where)
    dim = SHAPE_DIMENSION[kind]
    if dim != space.dimension:
        msg = f"{text}: {a_kind(kind)} is {dim}d and does not fit space {space.value}"
        raise SimulationError(msg, (*where, "primitive"))
    check_fields(spec, kind, where)
    if kind in PROFILE_DIMENSION:
        return _profile_shape(spec, space, where)
    if kind in ("interval", "rectangle", "box"):
        size = _point(spec.size, dim, (*where, "size"))
        if any(length <= 0 for length in size):
            msg = f"{text}.size must be positive, got {', '.join(map(str, spec.size or []))}"
            raise SimulationError(msg, (*where, "size"))
        origin = _point(spec.origin, dim, (*where, "origin"))
        if space is Space.AXISYMMETRIC and origin[0] < 0:
            msg = (
                f"{text}: a 2d_axisymmetric rectangle must lie at r >= 0 (x is the radius); "
                f"its origin is at r = {origin[0]:g} m"
            )
            raise SimulationError(msg, (*where, "origin", 0))
        return Shape(kind, origin, size)
    radius_field = "outer_radius" if kind == "annulus" else "radius"
    radius_value = spec.outer_radius if kind == "annulus" else spec.radius
    assert radius_value is not None  # checked by check_fields
    radius = _positive(radius_value, (*where, radius_field))
    inner = 0.0
    if spec.inner_radius is not None:
        inner = _positive(spec.inner_radius, (*where, "inner_radius"))
        if inner >= radius:
            msg = f"{text}: inner_radius ({spec.inner_radius}) must be below {radius_field}"
            raise SimulationError(msg, (*where, "inner_radius"))
    if kind == "cylinder":
        assert spec.height is not None
        height = _positive(spec.height, (*where, "height"))
        origin = _point(spec.origin, 3, (*where, "origin"))
        axis = "xyz".index(spec.axis or "z")
        return Shape("cylinder", origin, (), radius, inner, height, axis)
    center = _point(spec.center, dim, (*where, "center"))
    half = False
    if space is Space.AXISYMMETRIC:
        r = center[0]
        tol = 1e-9 * radius
        if abs(r) <= tol:
            center, half = (0.0, center[1]), True
        elif r < radius - tol:
            msg = (
                f"{text}: in 2d_axisymmetric a {kind} is centred on the axis (r = 0; its half "
                f"at r >= 0 is taken) or lies at r >= 0 (centre r >= {radius_field}); "
                f"its centre is at r = {r:g} m"
            )
            raise SimulationError(msg, (*where, "center", 0))
    return Shape("sphere" if kind == "sphere" else "disk", center, (), radius, inner, half=half)


# --------------------------------------------------------------------------- expressions

Expression = str | tuple[str, tuple["Expression", ...]]
"""A checked region expression: a shape's name or (operation, operands)."""


def _expression(raw: Any, where: Location) -> Expression:
    """Read a region expression from the model file, with a clear message when malformed.

    Raises
    ------
    SimulationError
        If it is neither a name nor one operation on a list of two or more expressions.
    """
    if isinstance(raw, str):
        return raw
    if isinstance(raw, Mapping) and len(raw) == 1:
        [(operation, operands)] = raw.items()
        if operation in OPERATIONS and isinstance(operands, list) and len(operands) >= 2:
            return (
                str(operation),
                tuple(
                    _expression(item, (*where, str(operation), i))
                    for i, item in enumerate(operands)
                ),
            )
    msg = (
        f"{dotted(where)}: an expression is a shape name or one of union, difference, "
        "intersection with a list of two or more expressions (e.g. {difference: [ball, hole]}); "
        f"got {raw!r}"
    )
    raise SimulationError(msg, where)


def _leaves(expression: Expression, where: Location) -> list[tuple[str, Location]]:
    """Return the shapes an expression names, each with its location in the model file."""
    if isinstance(expression, str):
        return [(expression, where)]
    operation, operands = expression
    return [
        leaf
        for i, operand in enumerate(operands)
        for leaf in _leaves(operand, (*where, operation, i))
    ]


def describe_expression(expression: Expression) -> Any:
    """JSON-friendly form of an expression, as written in the model file."""
    if isinstance(expression, str):
        return expression
    operation, operands = expression
    return {operation: [describe_expression(operand) for operand in operands]}


# --------------------------------------------------------------------------- model


@dataclass(frozen=True, slots=True)
class CsgModel:
    """A checked CSG geometry: shapes, region expressions and boundary sides.

    Parameters
    ----------
    space : Space
        The model's space.
    shapes : Mapping of str to Shape
        The shapes, by name.
    regions : Mapping of str to Expression
        Every declared region's expression, in declaration order.
    boundaries : Mapping of str to tuple of (str, str)
        Every declared outer boundary's (shape, side) pairs; the shape is ``name[2]`` for
        one copy of a repeated shape, and its name alone for all of them.
    source : str, optional
        ``csg`` or ``primitive``, for the report.
    unused : Mapping of str to Shape, optional
        The shapes that no region uses, by name; not in ``shapes``. They are not built for a
        run; the preview shows them apart (ADR 0066).
    measure : float, optional
        Length, area or volume of all the regions, in m, m^2 or m^3, when it is known.
    """

    space: Space
    shapes: Mapping[str, AnyShape]
    regions: Mapping[str, Expression]
    boundaries: Mapping[str, tuple[tuple[str, str], ...]]
    source: str = "csg"
    unused: Mapping[str, AnyShape] = field(default_factory=dict)
    measure: float | None = None

    @property
    def extent(self) -> Extent:
        """Where the regions lie: a box that has them all, larger than needed after a cut."""
        boxes: dict[str, Box] = {}
        for name, copy in placed(self.shapes).items():
            shape = name.partition("[")[0]
            around = _around([copy.side_box(side) for side in self.shapes[shape].sides])
            boxes[shape] = _around([boxes[shape], around]) if shape in boxes else around
        low, high = _around([_box_of(e, boxes) for e in self.regions.values()])
        n = self.space.dimension
        return Extent(tuple(low[:n]), tuple(high[:n]), self.measure)


type Box = tuple[list[float], list[float]]
"""Lowest and highest corner, in m."""


def _around(boxes: Sequence[Box]) -> Box:
    """Return the box that has all of some boxes."""
    lows, highs = zip(*boxes, strict=True)
    return [min(x) for x in zip(*lows, strict=True)], [max(x) for x in zip(*highs, strict=True)]


def _box_of(expression: Expression, boxes: Mapping[str, Box]) -> Box:
    """Return a box that has the whole of an expression."""
    if isinstance(expression, str):
        return boxes[expression]
    operation, operands = expression
    if operation == "union":
        return _around([_box_of(operand, boxes) for operand in operands])
    return _box_of(operands[0], boxes)  # a cut or a common part is inside its first operand


_SINGULAR = {"regions": "region", "boundaries": "outer boundary"}


def _match_names(what: str, declared: list[str], given: list[str]) -> None:
    if set(declared) != set(given):
        absent, unknown = sorted(set(declared) - set(given)), sorted(set(given) - set(declared))
        missing, extra = ", ".join(absent) or "-", ", ".join(unknown) or "-"
        msg = (
            f"geometry.source.{what} must name every declared {_SINGULAR[what]} "
            f"and nothing else (missing: {missing}; not declared: {extra})"
        )
        raise SimulationError(msg, names_location((*SOURCE, what), absent, unknown))


def side_reference(text: str, shapes: Mapping[str, AnyShape], where: Location) -> tuple[str, str]:
    """Read ``shape.side`` and check that the shape has that side.

    ``where`` is the location of the text in the model file; the messages name
    the boundary it belongs to. ``shape[2].side`` is the side of one copy of a
    repeated shape; the name returned then ends in ``[2]``.

    Raises
    ------
    SimulationError
        If the text is not ``shape.side``, the shape is unknown or has no such side,
        or the copy named does not exist.
    """
    written, dot, side = text.rpartition(".")
    name = dotted(where[:-1] if isinstance(where[-1], int) else where)
    if not dot or not written:
        msg = f"{name}: {text!r} must be shape.side (e.g. ball.outer)"
        raise SimulationError(msg, where)
    shape_name, bracket, index = written.partition("[")
    if shape_name not in shapes:
        msg = f"{name}: unknown shape {shape_name!r}; shapes: {', '.join(shapes)}"
        raise SimulationError(msg, where)
    shape = shapes[shape_name]
    if bracket:
        shape_name += _copy_index(index, shape, f"{name}: {text!r}", where)
    if isinstance(shape, ProfileShape) and side in shape.on_axis:
        msg = (
            f"{name}: {text} is on the axis of the revolve, where the solid has no face; "
            f"sides of {shape_name}: {', '.join(shape.sides)}"
        )
        raise SimulationError(msg, where)
    if side not in shape.sides:
        msg = (
            f"{name}: {a_kind(shape.kind)} has no side {side!r}"
            f"{' here' if side in ('axis', 'inner', *ENDS) else ''}; "
            f"sides of {shape_name}: {', '.join(shape.sides)}"
        )
        raise SimulationError(msg, where)
    return shape_name, side


_INDEX = re.compile(r"^\s*[0-9]+\s*(,\s*[0-9]+\s*)*\]$")


def _copy_index(index: str, shape: AnyShape, text: str, where: Location) -> str:
    """Check the ``2]`` of ``hole[2].outer`` and return it as ``[2]``.

    Raises
    ------
    SimulationError
        If the shape is not repeated, or the index is not one number per repeat, from 1 to
        its count.
    """
    if not shape.repeats:
        msg = f"{text}: the shape is not repeated, so it has no copy to name; take the [ ] out"
        raise SimulationError(msg, where)
    counts = ", ".join(f"1 to {count}" for count in shape.repeats)
    numbers = [int(n) for n in index[:-1].split(",")] if _INDEX.match(index) else []
    if len(numbers) != len(shape.repeats) or not all(
        1 <= n <= count for n, count in zip(numbers, shape.repeats, strict=True)
    ):
        msg = f"{text}: a copy is named by its number in each repeat, here [{counts}]"
        raise SimulationError(msg, where)
    return f"[{','.join(map(str, numbers))}]"


def parse_csg_source(model: SimulationModel, source: Mapping[str, Any] | None) -> CsgModel:
    """Check a CSG ``geometry.source`` against the model, without Gmsh.

    Raises
    ------
    SimulationError
        If the source is malformed, a shape does not fit the space, a region
        or boundary is missing or not declared, an expression names an
        unknown shape, or a side does not exist or is of a shape that no region uses.
    """
    if source is None:
        msg = "geometry.source is required to build the geometry"
        raise SimulationError(msg, SOURCE)
    if "interfaces" in source:
        msg = (
            "geometry.source.interfaces is not supported for shapes: an interface "
            "takes every facet its two regions share"
        )
        raise SimulationError(msg, (*SOURCE, "interfaces"))
    raw_regions = source.get("regions")
    expressions: dict[str, Expression] = {}
    if isinstance(raw_regions, Mapping):
        for name, raw in raw_regions.items():
            expressions[str(name)] = _expression(raw, (*SOURCE, "regions", str(name)))
    try:
        spec = CsgSource.model_validate(source)
    except ValidationError as error:
        raise malformed(error, source) from error
    space = model.geometry.space
    shapes: dict[str, AnyShape] = {}
    for name, shape_spec in spec.shapes.items():
        where = (*SOURCE, "shapes", name)
        if not _NAME.match(name):
            msg = (
                f"{dotted(where)}: a shape name has letters, digits, _ and - (no dots), "
                f"got {name!r}"
            )
            raise SimulationError(msg, where)
        shapes[name] = build_shape(shape_spec, space, where)
    declared = [str(name) for name in model.geometry.region_names]
    _match_names("regions", declared, list(expressions))
    used: set[str] = set()
    for name, expression in expressions.items():
        for leaf, place in _leaves(expression, (*SOURCE, "regions", name)):
            if leaf not in shapes:
                msg = (
                    f"geometry.source.regions.{name}: unknown shape {leaf!r}; "
                    f"shapes: {', '.join(shapes)}"
                )
                raise SimulationError(msg, place)
            used.add(leaf)
    outer = outer_boundary_names(model)
    _match_names("boundaries", outer, list(spec.boundaries))
    boundaries: dict[str, tuple[tuple[str, str], ...]] = {}
    for name in outer:
        references = []
        for index, text in enumerate(spec.boundaries[name]):
            where = in_source(source, "boundaries", name, index)
            shape, side = side_reference(text, shapes, where)
            if shape.partition("[")[0] not in used:
                msg = (
                    f"geometry.source.boundaries.{name}: {text} is a side of a shape that no "
                    f"region uses; use {shape.partition('[')[0]} in a region or take the side out"
                )
                raise SimulationError(msg, where)
            references.append((shape, side))
        boundaries[name] = tuple(references)
    regions = {name: expressions[name] for name in declared}
    return CsgModel(
        space,
        {name: shape for name, shape in shapes.items() if name in used},
        regions,
        boundaries,
        unused={name: shape for name, shape in shapes.items() if name not in used},
    )


class GmshCsgMesher:
    """Build shapes, combine them into named regions and mesh them for dolfinx."""

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        """Build and mesh the geometry described by ``source``.

        Raises
        ------
        SimulationError
            If the source is invalid, a region is empty, two regions overlap
            or a boundary takes no outer face.
        """
        plan = self.plan(model, source, base_dir)
        meshed = mesh_plan(plan, model)
        return tag_interfaces(meshed, model, model_tags(model)[2])

    def plan(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> GmshPlan:
        """Check ``source`` and return how to build the named geometry in Gmsh.

        Raises
        ------
        SimulationError
            If the source is invalid or a mesh setting is not supported yet;
            the plan's ``build`` raises it for the problems found by Gmsh.
        """
        csg = parse_csg_source(model, source)
        check_mesh_settings(model)
        return csg_plan(model, csg)


def csg_plan(model: SimulationModel, csg: CsgModel) -> GmshPlan:
    """Return the plan that builds ``csg`` in Gmsh, tags it and meshes it."""
    region_tags, boundary_tags, _ = model_tags(model)

    def build(gmsh: Any, generate: int) -> dict[str, Any]:
        gmsh.model.add(str(model.name))
        with small_shapes_told(min(shape.smallest for shape in csg.shapes.values())):
            report = build_csg(gmsh, csg, region_tags, boundary_tags)
        report.update(match_sides(gmsh, model))
        report.update(apply_mesh_settings(gmsh, model, generate))
        gmsh.model.mesh.generate(generate)
        return report

    def faces(gmsh: Any) -> tuple[FaceSides, ...]:
        dim = csg.space.dimension
        owner = {
            int(entity): name
            for name, tag in region_tags.items()
            for entity in gmsh.model.getEntitiesForPhysicalGroup(dim, tag)
        }
        copies = placed(csg.shapes)
        base = {name: shape.sides for name, shape in csg.shapes.items()}
        sides = {name: base[name.partition("[")[0]] for name in copies}
        return list_sides(gmsh, dim, owner, copies, sides, _tolerance(gmsh))

    # A single primitive built here has made-up shapes, whose names are not in the model file.
    return GmshPlan(
        csg.space.dimension,
        build,
        faces=faces if csg.source == "csg" else None,
        unused={name: shape.add for name, shape in csg.unused.items()},
        extent=csg.extent,
    )


# --------------------------------------------------------------------------- Gmsh

_OCC_PADDING = 1e-7
_SAME_SIZE = 1e-12
"""Relative difference in size of a region from which a cut has removed nothing."""
_MAY_BE_LOST = 1e-3
"""Size, in m, above which no hole is looked for again: boxes of 1e-5 m were lost in a block."""
_ENTITY = {3: "volume", 2: "face", 1: "edge", 0: "point"}
_SIZE = {3: "volume_m3", 2: "area_m2", 1: "length_m"}


def _evaluate(
    gmsh: Any, expression: Expression, shapes: Mapping[str, AnyShape], idle: list[str]
) -> list[Any]:
    """Build an expression with OpenCASCADE booleans; return its top-dimension entities.

    ``idle`` gets the operands that a difference takes away without removing anything.
    """
    if isinstance(expression, str):
        return shapes[expression].add(gmsh)
    occ = gmsh.model.occ
    operation, operands = expression
    parts = [_evaluate(gmsh, operand, shapes, idle) for operand in operands]
    dim = next((p[0][0] for p in parts if p), 0)
    first, rest = parts[0], [entity for part in parts[1:] for entity in part]
    out: list[Any]
    if operation == "union":
        nonempty = [part for part in parts if part]
        if len(nonempty) < 2:
            return nonempty[0] if nonempty else []
        tools = [entity for part in nonempty[1:] for entity in part]
        out, _ = occ.fuse(nonempty[0], tools)
    elif operation == "difference":
        if not first or not rest:
            if rest:
                occ.remove(rest, recursive=True)
            return first
        apart = [not part or _apart(occ, first, part) for part in parts[1:]]
        small = [_size(occ, part) < _MAY_BE_LOST for part in parts[1:]]
        whole = sum(float(occ.getMass(d, t)) for d, t in first)
        out, _ = occ.cut(first, rest)
        left = sum(float(occ.getMass(d, t)) for d, t in out if d == dim)
        same = math.isclose(left, whole, rel_tol=_SAME_SIZE)  # they may only touch it
        for index, (operand, tiny) in enumerate(zip(operands[1:], small, strict=True)):
            if tiny and (apart[index] or same):
                apart[index] = not _cuts(gmsh, operands[0], operand, shapes)
                same = same and apart[index]
        idle += [
            operand if isinstance(operand, str) else str(describe_expression(operand))
            for operand, away in zip(operands[1:], apart, strict=True)
            if away or same
        ]
    else:
        out = first
        for part in parts[1:]:
            if not out or not part:
                occ.remove(out + part, recursive=True)
                out = []
                continue
            out, _ = occ.intersect(out, part)
    return [(int(d), int(t)) for d, t in out if d == dim]


def _size(occ: Any, entities: Sequence[Any]) -> float:
    """Return the diagonal, in m, of the largest box around one of some entities."""
    boxes = [occ.getBoundingBox(*entity) for entity in entities]
    return max((math.dist(box[:3], box[3:]) for box in boxes), default=0.0)


def _cuts(gmsh: Any, one: Expression, other: Expression, shapes: Mapping[str, AnyShape]) -> bool:
    """Whether an expression takes something from another, both built again and removed.

    In a shape of some 1e-5 m, the distance from it to one that it contains is not zero.

    Raises
    ------
    SimulationError
        If they have a part in common and the cut changes neither the faces nor the size.
    """
    occ = gmsh.model.occ
    first, second = (_evaluate(gmsh, expression, shapes, []) for expression in (one, other))
    if not first or not second:
        occ.remove(first + second, recursive=True)
        return False
    dim = first[0][0]
    common, _ = occ.intersect(first, second)
    shared = any(d == dim for d, _ in common)
    occ.remove(common, recursive=True)
    if not shared:
        return False
    others = len(occ.getEntities(dim - 1))
    first = _evaluate(gmsh, one, shapes, [])
    before = len(occ.getEntities(dim - 1)) - others
    whole = sum(float(occ.getMass(*entity)) for entity in first)
    out, _ = occ.cut(first, _evaluate(gmsh, other, shapes, []))
    after = len(occ.getEntities(dim - 1)) - others
    left = sum(float(occ.getMass(*entity)) for entity in out)
    occ.remove(out, recursive=True)
    if after == before and math.isclose(left, whole, rel_tol=_SAME_SIZE):
        msg = (
            f"{describe_expression(other)} is inside what it is taken from, and the CAD kernel "
            "lost the hole"
        )
        raise SimulationError(msg, (*SOURCE, "regions"))
    return True


def _apart(occ: Any, first: Sequence[Any], second: Sequence[Any]) -> bool:
    """Whether the boxes around two groups of entities are apart, or the entities are.

    Nothing is built, so the tags of the entities, and the mesh, stay what they were.
    """

    def boxes_meet(one: Any, other: Any) -> bool:
        a, b = occ.getBoundingBox(*one), occ.getBoundingBox(*other)
        return all(a[i] <= b[i + 3] and b[i] <= a[i + 3] for i in range(3))

    return not any(
        boxes_meet(one, other) and occ.getDistance(*one, *other)[0] <= _OCC_PADDING
        for one in first
        for other in second
    )


def _tolerance(gmsh: Any) -> float:
    box = gmsh.model.getBoundingBox(-1, -1)
    diagonal = float(sum((box[i + 3] - box[i]) ** 2 for i in range(3)) ** 0.5)
    return 1e-6 * diagonal + 10 * _OCC_PADDING


def _has_union(expression: Expression) -> bool:
    if isinstance(expression, str):
        return False
    return expression[0] == "union" or any(_has_union(operand) for operand in expression[1])


def _build_regions(gmsh: Any, csg: CsgModel, idle: dict[str, list[str]]) -> dict[int, str]:
    """Build the regions in the current model and fragment them; return each entity's region.

    ``idle`` gets, by region, the shapes that a difference takes away and that remove nothing.

    Raises
    ------
    SimulationError
        If a region is empty, two regions overlap or OpenCASCADE loses a hole.
    """
    occ = gmsh.model.occ
    dim = csg.space.dimension
    built: dict[str, list[Any]] = {}
    for name, expression in csg.regions.items():
        useless: list[str] = []
        built[name] = _evaluate(gmsh, expression, csg.shapes, useless)
        if useless:
            idle[name] = list(dict.fromkeys(useless))
    empty = [name for name, entities in built.items() if not entities]
    if empty:
        msg = f"region(s) {', '.join(empty)}: the expression gives an empty {_ENTITY[dim]}"
        raise SimulationError(msg, names_location((*SOURCE, "regions"), (), empty))
    objects = [(name, entity) for name, entities in built.items() for entity in entities]
    owner: dict[int, str] = {}
    if len(objects) == 1:
        occ.synchronize()
        owner[objects[0][1][1]] = objects[0][0]
    else:
        _, pieces = occ.fragment([entity for _, entity in objects], [])
        occ.synchronize()
        for (name, _), parts in zip(objects, pieces, strict=True):
            for d, tag in parts:
                if d != dim:
                    continue
                if owner.get(int(tag), name) != name:
                    msg = (
                        f"regions {owner[int(tag)]} and {name} overlap; a point must belong "
                        f"to one region only (subtract one from the other)"
                    )
                    raise SimulationError(msg, (*SOURCE, "regions", name))
                owner[int(tag)] = name
    stray = [(d, t) for d, t in gmsh.model.getEntities(dim) if int(t) not in owner]
    if stray:  # pragma: no cover - every entity comes from a region
        occ.remove(stray, recursive=True)
        occ.synchronize()
    return owner


def _measure(gmsh: Any, dim: int, tags: Sequence[int]) -> float:
    return sum(float(gmsh.model.occ.getMass(dim, t)) for t in tags)


def _find_sides(gmsh: Any, csg: CsgModel, owner: Mapping[int, str], tol: float) -> Sides:
    """Find the faces of every boundary, a side of a repeated shape being that of each copy.

    Such a side is missing only when no copy has a face on it; the faces, and the problems
    of one face, are those of the copies.
    """
    dim = csg.space.dimension
    if not any(shape.motions for shape in csg.shapes.values()):
        return find_sides(gmsh, dim, owner, csg.shapes, csg.boundaries, tol)
    whole: dict[tuple[str, tuple[str, str]], tuple[str, str]] = {}
    boundaries: dict[str, tuple[tuple[str, str], ...]] = {}
    for name, references in csg.boundaries.items():
        copies: list[tuple[str, str]] = []
        for shape, side in references:
            for copy in copy_names(csg.shapes, shape):
                copies.append((copy, side))
                if copy != shape:
                    whole[name, (copy, side)] = (shape, side)
        boundaries[name] = tuple(dict.fromkeys(copies))
    found = find_sides(gmsh, dim, owner, placed(csg.shapes), boundaries, tol)
    absent = set(found.missing)
    missing: list[tuple[str, tuple[str, str]]] = []
    for name, reference in found.missing:
        written = whole.get((name, reference))
        if written is None:
            missing.append((name, reference))
        elif (name, written) not in missing and all(
            copy in absent for copy, of in whole.items() if copy[0] == name and of == written
        ):
            missing.append((name, written))
    found.missing = missing
    return found


def _resolve_sides(
    gmsh: Any, csg: CsgModel, idle: dict[str, list[str]]
) -> tuple[dict[int, str], Sides, bool]:
    """Build the regions and find the faces of every boundary.

    The aligned faces of a union come merged. If a listed side covers only part of a face,
    the geometry is built again with the pieces apart, where each face comes from one side
    of one shape. The merged one is still used when the same boundary has all the pieces.

    Returns
    -------
    tuple
        The region of each entity, the faces of each boundary, and whether the pieces were
        kept apart. The current Gmsh model is the one they refer to.
    """
    dim = csg.space.dimension

    def attempt() -> tuple[dict[int, str], Sides]:
        owner = _build_regions(gmsh, csg, idle)
        return owner, _find_sides(gmsh, csg, owner, _tolerance(gmsh))

    owner, found = attempt()
    if not found.unclear or not any(_has_union(e) for e in csg.regions.values()):
        return owner, found, False
    merged = str(gmsh.model.getCurrent())
    sizes = {name: _measure(gmsh, dim - 1, tags) for name, tags in found.chosen.items()}
    apart = f"{merged} (pieces)"
    unify = gmsh.option.getNumber("Geometry.OCCUnionUnify")
    gmsh.model.add(apart)
    gmsh.option.setNumber("Geometry.OCCUnionUnify", 0)
    try:
        pieces_owner, pieces = attempt()
    finally:
        gmsh.option.setNumber("Geometry.OCCUnionUnify", unify)
    same = found.joint and all(
        math.isclose(_measure(gmsh, dim - 1, tags), sizes[name], rel_tol=1e-6)
        for name, tags in pieces.chosen.items()
    )
    if same and not pieces.unclear:
        gmsh.model.remove()
        gmsh.model.setCurrent(merged)
        return owner, replace(found, unclear=[]), False
    gmsh.model.setCurrent(merged)
    gmsh.model.remove()
    gmsh.model.setCurrent(apart)
    return pieces_owner, pieces, True


def _refuse_sides(gmsh: Any, csg: CsgModel, found: Sides) -> None:
    """Raise for the first boundary whose sides do not name whole outer faces.

    Raises
    ------
    SimulationError
        If a boundary takes no outer face, one that is in another boundary, or only part of
        one, or if one of its sides has no face.
    """
    side_name = _ENTITY[csg.space.dimension - 1]
    for name, references in csg.boundaries.items():
        where = (*SOURCE, "sides" if csg.source == "primitive" else "boundaries", name)
        for tag, boundary, (shape, side) in found.unclear:
            if boundary == name:
                middle = ", ".join(
                    f"{v:.6g}"
                    for v in gmsh.model.occ.getCenterOfMass(csg.space.dimension - 1, tag)
                )
                msg = (
                    f"boundary {name}: {shape}.{side} covers only part of an outer {side_name} "
                    f"(#{tag}, centred at ({middle}) m), and a boundary takes whole "
                    f"{side_name}s; name the side that covers it all, or make the region from "
                    f"shapes that end where {shape}.{side} ends"
                )
                raise SimulationError(msg, where)
        if not found.chosen[name] and not any(name == other for _, _, other in found.shared):
            listed = ", ".join(f"{s}.{d}" for s, d in references)
            why = (
                "they lie only between two regions (declare an interface under "
                "geometry.interfaces instead)"
                if found.inner[name]
                else "no part of them is left on the result"
            )
            msg = f"boundary {name}: no outer {side_name} on {listed}; {why}"
            raise SimulationError(msg, where)
        for tag, first, second in found.shared:
            if second == name:
                msg = (
                    f"{side_name} #{tag} lies on sides of both boundaries {first} and {name}; "
                    "a face belongs to one boundary only"
                )
                raise SimulationError(msg, where)
        gone = [f"{s}.{d}" for boundary, (s, d) in found.missing if boundary == name]
        if gone:
            msg = (
                f"boundary {name}: no part of {', '.join(gone)} is left on the result, and the "
                "boundary lists it; remove it from the list"
            )
            raise SimulationError(msg, where)


def build_csg(
    gmsh: Any,
    csg: CsgModel,
    region_tags: Mapping[str, int],
    boundary_tags: Mapping[str, int],
) -> dict[str, Any]:
    """Build the regions, fragment them, create the physical groups and return the report.

    Raises
    ------
    SimulationError
        If a region is empty, two regions overlap, or the sides of a boundary do not name
        whole outer faces (2D: edges; 1D: points) of its own.
    """
    occ = gmsh.model.occ
    dim = csg.space.dimension
    idle: dict[str, list[str]] = {}
    owner, found, apart = _resolve_sides(gmsh, csg, idle)
    axisymmetric = csg.space is Space.AXISYMMETRIC
    regions_report: dict[str, Any] = {}
    for name, tag in region_tags.items():
        mine = sorted(t for t, region in owner.items() if region == name)
        gmsh.model.addPhysicalGroup(dim, mine, tag, name=name)
        entry: dict[str, Any] = {
            "expression": describe_expression(csg.regions[name]),
            f"{_ENTITY[dim]}s": len(mine),
            _SIZE[dim]: sum(float(occ.getMass(dim, t)) for t in mine),
        }
        if axisymmetric:
            entry["revolved_volume_m3"] = sum(_revolved(occ, dim, t) for t in mine)
        regions_report[name] = entry
    _refuse_sides(gmsh, csg, found)
    side_name = _ENTITY[dim - 1]
    outer = [
        t
        for _, t in gmsh.model.getEntities(dim - 1)
        if len(gmsh.model.getAdjacencies(dim - 1, t)[0]) == 1
    ]
    boundaries_report: dict[str, Any] = {}
    for name, tag in boundary_tags.items():
        chosen = found.chosen[name]
        references = csg.boundaries[name]
        gmsh.model.addPhysicalGroup(dim - 1, chosen, tag, name=name)
        entry = {"sides": [f"{s}.{d}" for s, d in references], f"{side_name}s": len(chosen)}
        if dim > 1:
            entry[_SIZE[dim - 1]] = sum(float(occ.getMass(dim - 1, t)) for t in chosen)
        if axisymmetric:
            entry["revolved_area_m2"] = sum(_revolved(occ, dim - 1, t) for t in chosen)
        if found.inner[name]:
            entry[f"inner_{side_name}s_skipped"] = found.inner[name]
        boundaries_report[name] = entry
    report = {
        "source": csg.source,
        "shapes": {
            name: {
                "primitive": shape.kind + (" (half)" if shape.half else ""),
                **({"copies": len(shape.motions)} if shape.repeats else {}),
            }
            for name, shape in csg.shapes.items()
        },
        "regions": regions_report,
        "boundaries": boundaries_report,
        f"unselected_outer_{side_name}s": len(outer)
        - sum(len(tags) for tags in found.chosen.values()),
    }
    if csg.unused:
        report["unused_shapes"] = list(csg.unused)
    if idle:
        report["cuts_nothing"] = idle
    if apart:
        report[f"aligned_{side_name}s_kept_apart"] = True
    return report


def _revolved(occ: Any, dim: int, tag: int) -> float:
    """Volume (face) or area (edge) swept by a turn about the y axis (Pappus), in m³ or m²."""
    centre = occ.getCenterOfMass(dim, tag)
    return float(2 * math.pi * centre[0] * occ.getMass(dim, tag))
