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
2d_axisymmetric), ``box``, ``cylinder`` and ``sphere`` (3d). In
2d_axisymmetric, x is the radius r and y the axial coordinate z; a disk or an
annulus centred on the axis (r = 0) is its half at r >= 0 (a sphere or a
spherical shell once revolved), with the side ``axis``.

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
from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.common import (
    GmshPlan,
    apply_mesh_settings,
    check_mesh_settings,
    mesh_plan,
    model_tags,
    outer_boundary_names,
    tag_interfaces,
)
from omphys.infrastructure.gmsh.locations import (
    SOURCE,
    in_source,
    malformed,
    meters,
    names_location,
)
from omphys.infrastructure.gmsh.sides import Sides, find_sides, list_sides

Length = str | float
"""A length with its unit, e.g. ``"2 cm"``."""

ShapeKind = Literal["interval", "rectangle", "box", "disk", "annulus", "cylinder", "sphere"]

SHAPE_DIMENSION: dict[str, int] = {
    "interval": 1,
    "rectangle": 2,
    "disk": 2,
    "annulus": 2,
    "box": 3,
    "cylinder": 3,
    "sphere": 3,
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


class ShapeSource(BaseModel):
    """A primitive shape in ``geometry.source.shapes``; lengths carry their unit.

    - ``interval``, ``rectangle``, ``box``: ``size`` (one length per axis) and
      ``origin`` (the lowest corner; default the origin).
    - ``disk``, ``sphere``: ``radius`` and ``center``; ``inner_radius`` makes
      it hollow (a disk with a hole is an annulus).
    - ``annulus``: ``inner_radius``, ``outer_radius`` and ``center``.
    - ``cylinder``: ``radius``, ``height``, ``axis`` (``x``, ``y`` or ``z``,
      default ``z``) and ``origin`` (centre of the bottom face);
      ``inner_radius`` makes it a tube.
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
    """Shape of ``geometry.source`` for shapes combined by boolean operations (ADR 0046)."""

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
    """

    kind: str
    origin: tuple[float, ...]
    size: tuple[float, ...] = ()
    radius: float = 0.0
    inner_radius: float = 0.0
    height: float = 0.0
    axis: int = 2
    half: bool = False

    @property
    def dimension(self) -> int:
        """1, 2 or 3."""
        return SHAPE_DIMENSION[self.kind]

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
        """Add the shape to the Gmsh model (OpenCASCADE); return its entities."""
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
}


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
        if getattr(spec, name) is not None and name != "primitive"
    } - ignore
    required, optional = _FIELDS[kind]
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
        msg = f"{dotted(where)}: a {kind} takes {takes}{also}; {'; '.join(problems)}"
        raise SimulationError(msg, names_location(where, missing, extra))


def build_shape(spec: ShapeSource, space: Space, where: Location) -> Shape:
    """Check a shape against the model's space and return it in metres.

    Raises
    ------
    SimulationError
        If the shape does not fit the space, misses a field or has one that
        does not apply, a length is not positive or has no length unit, the
        inner radius is not below the outer one, or a 2d_axisymmetric shape
        crosses the axis.
    """
    kind = spec.primitive
    text = dotted(where)
    dim = SHAPE_DIMENSION[kind]
    if dim != space.dimension:
        msg = f"{text}: a {kind} is {dim}d and does not fit space {space.value}"
        raise SimulationError(msg, (*where, "primitive"))
    check_fields(spec, kind, where)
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
        Every declared outer boundary's (shape, side) pairs.
    source : str, optional
        ``csg`` or ``primitive``, for the report.
    unused : Mapping of str to Shape, optional
        The shapes that no region uses, by name; not in ``shapes``. They are not built for a
        run; the preview shows them apart (ADR 0066).
    """

    space: Space
    shapes: Mapping[str, Shape]
    regions: Mapping[str, Expression]
    boundaries: Mapping[str, tuple[tuple[str, str], ...]]
    source: str = "csg"
    unused: Mapping[str, Shape] = field(default_factory=dict)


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


def side_reference(text: str, shapes: Mapping[str, Shape], where: Location) -> tuple[str, str]:
    """Read ``shape.side`` and check that the shape has that side.

    ``where`` is the location of the text in the model file; the messages name
    the boundary it belongs to.

    Raises
    ------
    SimulationError
        If the text is not ``shape.side``, the shape is unknown or has no such side.
    """
    shape_name, dot, side = text.rpartition(".")
    name = dotted(where[:-1] if isinstance(where[-1], int) else where)
    if not dot or not shape_name:
        msg = f"{name}: {text!r} must be shape.side (e.g. ball.outer)"
        raise SimulationError(msg, where)
    if shape_name not in shapes:
        msg = f"{name}: unknown shape {shape_name!r}; shapes: {', '.join(shapes)}"
        raise SimulationError(msg, where)
    shape = shapes[shape_name]
    if side not in shape.sides:
        msg = (
            f"{name}: a {shape.kind} has no side {side!r}"
            f"{' here' if side in ('axis', 'inner') else ''}; "
            f"sides of {shape_name}: {', '.join(shape.sides)}"
        )
        raise SimulationError(msg, where)
    return shape_name, side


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
    shapes: dict[str, Shape] = {}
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
            if shape not in used:
                msg = (
                    f"geometry.source.boundaries.{name}: {text} is a side of a shape that no "
                    f"region uses; use {shape} in a region or take the side out"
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
        report = build_csg(gmsh, csg, region_tags, boundary_tags)
        report.update(apply_mesh_settings(gmsh, model))
        gmsh.model.mesh.generate(generate)
        return report

    def faces(gmsh: Any) -> tuple[FaceSides, ...]:
        dim = csg.space.dimension
        owner = {
            int(entity): name
            for name, tag in region_tags.items()
            for entity in gmsh.model.getEntitiesForPhysicalGroup(dim, tag)
        }
        sides = {name: shape.sides for name, shape in csg.shapes.items()}
        return list_sides(gmsh, dim, owner, csg.shapes, sides, _tolerance(gmsh))

    # A single primitive built here has made-up shapes, whose names are not in the model file.
    return GmshPlan(
        csg.space.dimension,
        build,
        faces=faces if csg.source == "csg" else None,
        unused={name: shape.add for name, shape in csg.unused.items()},
    )


# --------------------------------------------------------------------------- Gmsh

_OCC_PADDING = 1e-7
_ENTITY = {3: "volume", 2: "face", 1: "edge", 0: "point"}
_SIZE = {3: "volume_m3", 2: "area_m2", 1: "length_m"}


def _evaluate(gmsh: Any, expression: Expression, shapes: Mapping[str, Shape]) -> list[Any]:
    """Build an expression with OpenCASCADE booleans; return its top-dimension entities."""
    if isinstance(expression, str):
        return shapes[expression].add(gmsh)
    occ = gmsh.model.occ
    operation, operands = expression
    parts = [_evaluate(gmsh, operand, shapes) for operand in operands]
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
        out, _ = occ.cut(first, rest)
    else:
        out = first
        for part in parts[1:]:
            if not out or not part:
                occ.remove(out + part, recursive=True)
                out = []
                continue
            out, _ = occ.intersect(out, part)
    return [(int(d), int(t)) for d, t in out if d == dim]


def _tolerance(gmsh: Any) -> float:
    box = gmsh.model.getBoundingBox(-1, -1)
    diagonal = float(sum((box[i + 3] - box[i]) ** 2 for i in range(3)) ** 0.5)
    return 1e-6 * diagonal + 10 * _OCC_PADDING


def _has_union(expression: Expression) -> bool:
    if isinstance(expression, str):
        return False
    return expression[0] == "union" or any(_has_union(operand) for operand in expression[1])


def _build_regions(gmsh: Any, csg: CsgModel) -> dict[int, str]:
    """Build the regions in the current model and fragment them; return each entity's region.

    Raises
    ------
    SimulationError
        If a region is empty or two regions overlap.
    """
    occ = gmsh.model.occ
    dim = csg.space.dimension
    built = {name: _evaluate(gmsh, expr, csg.shapes) for name, expr in csg.regions.items()}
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


def _resolve_sides(gmsh: Any, csg: CsgModel) -> tuple[dict[int, str], Sides, bool]:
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
        owner = _build_regions(gmsh, csg)
        tol = _tolerance(gmsh)
        return owner, find_sides(gmsh, dim, owner, csg.shapes, csg.boundaries, tol)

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
    owner, found, apart = _resolve_sides(gmsh, csg)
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
            name: {"primitive": shape.kind + (" (half)" if shape.half else "")}
            for name, shape in csg.shapes.items()
        },
        "regions": regions_report,
        "boundaries": boundaries_report,
        f"unselected_outer_{side_name}s": len(outer)
        - sum(len(tags) for tags in found.chosen.values()),
    }
    if csg.unused:
        report["unused_shapes"] = list(csg.unused)
    if apart:
        report[f"aligned_{side_name}s_kept_apart"] = True
    return report


def _revolved(occ: Any, dim: int, tag: int) -> float:
    """Volume (face) or area (edge) swept by a turn about the y axis (Pappus), in m³ or m²."""
    centre = occ.getCenterOfMass(dim, tag)
    return float(2 * math.pi * centre[0] * occ.getMass(dim, tag))
