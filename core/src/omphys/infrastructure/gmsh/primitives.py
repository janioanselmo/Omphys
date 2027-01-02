"""``GeometryMesher`` adapter: Gmsh primitives (interval, rectangle, box) meshed for dolfinx.

The ``geometry.source`` section of a model file describes one primitive and
names its sides; the primitive is the model's single region::

    geometry:
      space: 3d
      regions: [slab]
      boundaries: [hot_face, cold_face]
      source:
        primitive: box               # interval (1d) | rectangle (2d) | box (3d)
        size: [10 cm, 10 cm, 1 cm]
        origin: [0 m, 0 m, 0 m]      # optional
        sides: {hot_face: zmin, cold_face: zmax}

Sides are ``xmin``, ``xmax``, ``ymin``, ``ymax``, ``zmin`` and ``zmax``; a
boundary may group several (``walls: [xmin, xmax]``). Sides without a name
get the physics' natural condition (insulated, for heat). Coordinates are in m.

An ``interval`` may instead be a wall of several regions (ADR 0020, answer 6):
``layers`` replaces ``size`` and gives each declared region its thickness, in
declaration order along x from the origin::

    geometry:
      space: 1d
      regions: [copper, steel]
      boundaries: [left, right]
      interfaces:
        joint: {between: [copper, steel]}
      source:
        primitive: interval
        layers: {copper: 10 mm, steel: 20 mm}
        sides: {left: xmin, right: xmax}

Consecutive layers share their end point, so the mesh is conforming and the
interfaces between them are found on it (``common.tag_interfaces``).

Round primitives (ADR 0046): ``disk`` and ``annulus`` (2d, 2d_axisymmetric),
``cylinder`` and ``sphere`` (3d), with the sides ``outer``, ``inner`` (hollow
shapes), ``bottom`` and ``top`` (cylinder) and ``axis`` (2d_axisymmetric, a
disk or annulus centred on the axis is its half at r >= 0)::

    geometry:
      space: 2d_axisymmetric
      regions: [core, shell]
      boundaries: [surface]
      source:
        primitive: disk               # a sphere once revolved
        center: [0 m, 0 m]
        layers: {core: 1 cm, shell: 2 mm}    # concentric, from the centre outward
        sides: {surface: outer}

They are built by the CSG builder (``csg.py``), which also combines shapes by
union, difference and intersection (``geometry.source.shapes``).
Gmsh, dolfinx and mpi4py are imported inside the functions (infrastructure rule).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

from omphys.application.dto.schema import OneOrList
from omphys.application.ports.documents import Location, dotted
from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.application.use_cases.geometry_extent import Extent
from omphys.domain.geometry import Space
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
from omphys.infrastructure.gmsh.csg import (
    PRIMITIVES_KEY,
    CsgModel,
    Expression,
    Length,
    Shape,
    ShapeSource,
    build_shape,
    csg_plan,
    fields_of,
)
from omphys.infrastructure.gmsh.locations import (
    SOURCE,
    in_source,
    malformed,
    meters,
    names_location,
)
from omphys.infrastructure.gmsh.periodic import match_sides

Side = Literal[
    "xmin", "xmax", "ymin", "ymax", "zmin", "zmax", "outer", "inner", "axis", "bottom", "top"
]
_DIMENSION = {
    "interval": 1,
    "rectangle": 2,
    "box": 3,
    "disk": 2,
    "annulus": 2,
    "cylinder": 3,
    "sphere": 3,
}
_PLANAR = {Space.PLANE, Space.AXISYMMETRIC}
_SPACES = {
    "interval": {Space.LINE},
    "rectangle": _PLANAR,
    "box": {Space.SOLID},
    "disk": _PLANAR,
    "annulus": _PLANAR,
    "cylinder": {Space.SOLID},
    "sphere": {Space.SOLID},
}
ROUND = ("disk", "annulus", "cylinder", "sphere")
"""Primitives built by the CSG builder (ADR 0046)."""
_LAYERED = ("interval", "disk", "sphere")


def _as_list(value: Any) -> Any:
    return [value] if isinstance(value, str) else value


def _mark_fields(schema: dict[str, Any]) -> None:
    """Say in the schema which primitives take each field, for the forms (ADR 0036).

    Where ``layers`` may take the place of the size or of the radius, both are optional.
    """
    for kind in _DIMENSION:
        required, optional = fields_of(kind)
        if kind in _LAYERED:
            instead = required & {"size", "radius"}
            required, optional = required - instead, optional | instead | {"layers"}
        for need, names in (("required", required), ("optional", optional)):
            for name in sorted(names):
                schema["properties"][name].setdefault(PRIMITIVES_KEY, {})[kind] = need


class PrimitiveSource(BaseModel):
    """One simple shape, such as a box or a cylinder, as the geometry."""

    model_config = ConfigDict(extra="forbid", frozen=True, json_schema_extra=_mark_fields)

    primitive: Literal["interval", "rectangle", "box", "disk", "annulus", "cylinder", "sphere"]
    size: list[str | float] | None = Field(default=None, min_length=1, max_length=3)
    layers: dict[str, str | float] | None = Field(default=None, min_length=1)
    origin: list[str | float] | None = None
    center: list[Length] | None = None
    radius: Length | None = None
    inner_radius: Length | None = None
    outer_radius: Length | None = None
    height: Length | None = None
    axis: Literal["x", "y", "z"] | None = None
    sides: dict[str, Annotated[list[Side], BeforeValidator(_as_list), OneOrList]] = Field(
        default_factory=dict
    )

    @model_validator(mode="after")
    def _size_or_layers(self) -> PrimitiveSource:
        if self.primitive in ROUND:
            return self
        if (self.size is None) == (self.layers is None):
            msg = "give exactly one of size and layers (layers: interval only)"
            raise ValueError(msg)
        return self


def _lengths(values: list[str | float], what: str, dimension: int) -> list[float]:
    where: Location = (*SOURCE, what)
    if len(values) != dimension:
        msg = f"geometry.source.{what} needs {dimension} value(s), got {len(values)}"
        raise SimulationError(msg, where)
    return [meters(value, (*where, index)) for index, value in enumerate(values)]


def _thicknesses(spec: PrimitiveSource) -> list[float]:
    """Thickness of each layer, in m, in order along x."""
    lengths = []
    for name, value in (spec.layers or {}).items():
        where = (*SOURCE, "layers", name)
        length = meters(value, where)
        if length <= 0:
            msg = f"{dotted(where)} must be a positive length, got {value}"
            raise SimulationError(msg, where)
        lengths.append(length)
    return lengths


def _check_layers(model: SimulationModel, spec: PrimitiveSource) -> None:
    """Raise unless ``layers`` names every declared region once, in declaration order."""
    where: Location = (*SOURCE, "layers")
    if spec.primitive not in _LAYERED:
        msg = (
            "geometry.source.layers is only for the interval, disk and sphere primitives, "
            f"not {spec.primitive}"
        )
        raise SimulationError(msg, where)
    order = "along x" if spec.primitive == "interval" else "from the centre outward"
    declared = [str(name) for name in model.geometry.region_names]
    named = list(spec.layers or {})
    if set(declared) != set(named):
        absent, unknown = sorted(set(declared) - set(named)), sorted(set(named) - set(declared))
        missing, extra = ", ".join(absent) or "-", ", ".join(unknown) or "-"
        msg = (
            "geometry.source.layers must name every declared region and nothing else "
            f"(missing: {missing}; not declared: {extra})"
        )
        raise SimulationError(msg, names_location(where, absent, unknown))
    if declared != named:
        msg = (
            "geometry.source.layers must follow the order of geometry.regions "
            f"({', '.join(declared)}), which is their order {order}; got {', '.join(named)}"
        )
        raise SimulationError(msg, where)
    _thicknesses(spec)


def parse_source(model: SimulationModel, source: Mapping[str, Any] | None) -> PrimitiveSource:
    """Check ``geometry.source`` against the model.

    Raises
    ------
    SimulationError
        If the source is missing, malformed or inconsistent with the model.
    """
    if source is None:
        msg = "geometry.source is required to build the geometry (e.g. primitive: box)"
        raise SimulationError(msg, SOURCE)
    if "interfaces" in source:
        msg = (
            "geometry.source.interfaces is not supported for primitives: an interface "
            "takes every facet its two regions share (consecutive layers share one point)"
        )
        raise SimulationError(msg, (*SOURCE, "interfaces"))
    try:
        spec = PrimitiveSource.model_validate(source)
    except ValidationError as error:
        raise malformed(error, source) from error
    geometry = model.geometry
    if geometry.space not in _SPACES[spec.primitive]:
        msg = f"primitive {spec.primitive} does not fit space {geometry.space.value}"
        raise SimulationError(msg, (*SOURCE, "primitive"))
    if spec.layers is not None:
        _check_layers(model, spec)
    elif len(geometry.regions) != 1:
        msg = (
            f"a primitive is a single region, but the model declares {len(geometry.regions)}"
            " (an interval, a disk or a sphere takes several as layers)"
        )
        raise SimulationError(msg, ("geometry", "regions"))
    declared = set(outer_boundary_names(model))
    named = set(spec.sides)
    if declared != named:
        absent, unknown = sorted(declared - named), sorted(named - declared)
        missing, extra = ", ".join(absent) or "-", ", ".join(unknown) or "-"
        msg = (
            "geometry.source.sides must name every declared boundary and nothing else "
            f"(missing: {missing}; not declared: {extra})"
        )
        raise SimulationError(msg, names_location((*SOURCE, "sides"), absent, unknown))
    if spec.primitive in ROUND:
        round_geometry(model, spec, source)
        return spec
    if spec.size is not None:
        sizes = _lengths(spec.size, "size", _DIMENSION[spec.primitive])
        if any(length <= 0 for length in sizes):
            msg = f"geometry.source.size must be positive, got {', '.join(map(str, spec.size))}"
            raise SimulationError(msg, (*SOURCE, "size"))
    if geometry.space is Space.AXISYMMETRIC and spec.origin:
        radius = _lengths(spec.origin, "origin", 2)[0]
        if radius < 0:
            msg = (
                "a 2d_axisymmetric rectangle must lie at r >= 0 (x is the radius); "
                f"its origin is at r = {radius:g} m"
            )
            raise SimulationError(msg, (*SOURCE, "origin", 0))
    dimension = _DIMENSION[spec.primitive]
    allowed = ["xmin", "xmax", "ymin", "ymax", "zmin", "zmax"][: 2 * dimension]
    used: dict[str, str] = {}
    for name, sides in spec.sides.items():
        for index, side in enumerate(sides):
            where = in_source(source, "sides", name, index)
            if side not in allowed:
                msg = f"side {side} does not exist on a {spec.primitive}; use {', '.join(allowed)}"
                raise SimulationError(msg, where)
            if side in used:
                msg = f"side {side} is given to both {used[side]} and {name}"
                raise SimulationError(msg, where)
            used[side] = name
    return spec


class GmshPrimitiveMesher:
    """Build a Gmsh primitive, tag its region and named sides, and mesh it for dolfinx."""

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        """Build and mesh the primitive described by ``source``.

        Raises
        ------
        SimulationError
            If the source is invalid or a mesh setting is not supported yet.
        """
        plan = self.plan(model, source, base_dir)
        meshed = mesh_plan(plan, model)
        return tag_interfaces(meshed, model, model_tags(model)[2])

    def plan(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> GmshPlan:
        """Check ``source`` and return how to build the named primitive in Gmsh.

        Raises
        ------
        SimulationError
            If the source is invalid or a mesh setting is not supported yet.
        """
        spec = parse_source(model, source)
        if spec.primitive in ROUND:
            check_mesh_settings(model)
            return csg_plan(model, round_geometry(model, spec, source))
        dimension = _DIMENSION[spec.primitive]
        origin = _lengths(spec.origin, "origin", dimension) if spec.origin else [0.0] * dimension
        check_mesh_settings(model)
        regions = [str(name) for name in model.geometry.region_names]
        if spec.size is not None:
            size = _lengths(spec.size, "size", dimension)
            layers = [(regions[0], size[0])] if dimension == 1 else []
        else:
            layers = list(zip(regions, _thicknesses(spec), strict=True))
            size = [sum(thickness for _, thickness in layers)]

        def build(gmsh: Any, generate: int) -> dict[str, Any]:
            with small_shapes_told(math.inf if layers else min(size)):
                report = _build(gmsh, spec, size, origin, layers, model)
            gmsh.model.mesh.generate(generate)
            return report

        high = tuple(o + length for o, length in zip(origin, size, strict=True))
        return GmshPlan(
            dimension, build, extent=Extent(tuple(origin), high, measure=math.prod(size))
        )


def _build(
    gmsh: Any,
    spec: PrimitiveSource,
    size: list[float],
    origin: list[float],
    layers: list[tuple[str, float]],
    model: SimulationModel,
) -> dict[str, Any]:
    """Build the primitive in Gmsh, tag its regions and named sides and set the mesh sizes.

    ``layers`` (region and thickness in m, along x) describes an interval; it
    is empty for a rectangle or a box, which are the model's single region.
    Returns the report of the periodic sides and the mesh refinements (empty without them).
    """
    dimension = len(size)
    region_tags, boundary_tags, _ = model_tags(model)
    gmsh.model.add(str(model.name))
    if layers:
        entities, sides = _add_layers(gmsh, origin[0], layers)
    else:
        entity = _add_primitive(gmsh, spec.primitive, origin, size)
        gmsh.model.occ.synchronize()
        entities = {next(iter(region_tags)): [entity]}
        sides = _sides(gmsh, dimension, entity, origin, size)
    for region, tags in entities.items():
        gmsh.model.addPhysicalGroup(dimension, tags, region_tags[region], name=region)
    for name, side_list in spec.sides.items():
        tags = [sides[side] for side in side_list]
        gmsh.model.addPhysicalGroup(dimension - 1, tags, boundary_tags[name], name=name)
    matched = match_sides(gmsh, model)  # periodic sides (ADR 0052)
    return {**matched, **apply_mesh_settings(gmsh, model)}


def _add_layers(
    gmsh: Any, start: float, layers: list[tuple[str, float]]
) -> tuple[dict[str, list[int]], dict[str, int]]:
    """Add the segments of an interval along x; consecutive ones share their end point.

    The segments are made with Gmsh's built-in kernel: OpenCASCADE takes points
    closer than its fixed precision (1e-7 m) as one, so a layer of a few
    nanometres (a cell membrane, an oxide) failed with "Could not create line".

    Returns
    -------
    tuple of dict
        The line tags of each region and the point tags of ``xmin`` and ``xmax``.
    """
    geo = gmsh.model.geo
    position = start
    points = [int(geo.addPoint(position, 0, 0))]
    entities: dict[str, list[int]] = {}
    for region, thickness in layers:
        position += thickness
        points.append(int(geo.addPoint(position, 0, 0)))
        entities[region] = [int(geo.addLine(points[-2], points[-1]))]
    geo.synchronize()
    return entities, {"xmin": points[0], "xmax": points[-1]}


def _add_primitive(gmsh: Any, primitive: str, origin: list[float], size: list[float]) -> int:
    occ = gmsh.model.occ
    if primitive == "rectangle":
        return int(occ.addRectangle(origin[0], origin[1], 0, size[0], size[1]))
    return int(occ.addBox(*origin, *size))


def _sides(
    gmsh: Any, dimension: int, entity: int, origin: list[float], size: list[float]
) -> dict[str, int]:
    """Map side names (``xmin``...) to the tags of the primitive's boundary entities.

    A side is found by its centre: only the ``xmin`` face of a box has its
    centre on ``x = origin``. Bounding boxes are not used because OpenCASCADE
    pads them by about 1e-7.
    """
    found: dict[str, int] = {}
    tolerance = 1e-6 * max(size)
    for dim, tag in gmsh.model.getBoundary([(dimension, entity)], oriented=False):
        if dim == 0:
            centre = gmsh.model.getValue(0, tag, [])
        else:
            centre = gmsh.model.occ.getCenterOfMass(dim, tag)
        for axis, letter in enumerate("xyz"[:dimension]):
            if abs(centre[axis] - origin[axis]) <= tolerance:
                found[f"{letter}min"] = tag
            elif abs(centre[axis] - (origin[axis] + size[axis])) <= tolerance:
                found[f"{letter}max"] = tag
    return found


_SHAPE_FIELDS = (
    "primitive",
    "size",
    "origin",
    "center",
    "radius",
    "inner_radius",
    "outer_radius",
    "height",
    "axis",
)


def round_geometry(
    model: SimulationModel, spec: PrimitiveSource, source: Mapping[str, Any] | None = None
) -> CsgModel:
    """Check a round primitive (disk, annulus, cylinder, sphere) and return it as a CSG model.

    One region takes the shape; with ``layers`` (disk and sphere), each region
    is a concentric shell, the first one from the centre (or from
    ``inner_radius``) outward. ``source`` is the block as written, to locate a
    wrong side in it.

    Raises
    ------
    SimulationError
        If a field is missing or does not apply, a length is not positive, a
        side does not exist on the shape or is named twice, or a
        2d_axisymmetric shape crosses the axis.
    """
    fields = {
        name: getattr(spec, name)
        for name in _SHAPE_FIELDS
        if name in spec.model_fields_set and getattr(spec, name) is not None
    }
    thicknesses: list[float] = []
    if spec.layers is not None:
        if spec.radius is not None:
            msg = "geometry.source: give exactly one of radius and layers"
            raise SimulationError(msg, (*SOURCE, "radius"))
        _check_layers(model, spec)
        thicknesses = _thicknesses(spec)
        inner = 0.0
        if spec.inner_radius is not None:
            inner = meters(spec.inner_radius, (*SOURCE, "inner_radius"))
        fields["radius"] = f"{inner + sum(thicknesses)!r} m"
    base = build_shape(ShapeSource.model_validate(fields), model.geometry.space, SOURCE)
    assert isinstance(base, Shape)  # a round primitive has no outline
    regions = [str(name) for name in model.geometry.region_names]
    used: dict[str, str] = {}
    for name, sides in spec.sides.items():
        for index, side in enumerate(sides):
            where = in_source(source, "sides", name, index)
            if side not in base.sides:
                msg = (
                    f"side {side} does not exist on this {spec.primitive}; "
                    f"use {', '.join(base.sides)}"
                )
                raise SimulationError(msg, where)
            if side in used:
                msg = f"side {side} is given to both {used[side]} and {name}"
                raise SimulationError(msg, where)
            used[side] = name
    if not thicknesses:
        shapes: dict[str, Shape] = {regions[0]: base}
        expressions: dict[str, Expression] = {regions[0]: regions[0]}
        refs = {side: (regions[0], side) for side in base.sides}
    else:
        shapes, expressions = {}, {}
        radius = base.inner_radius
        previous = None
        if radius > 0:
            previous = "(hole)"
            shapes[previous] = replace(base, radius=radius, inner_radius=0.0)
        for region, thickness in zip(regions, thicknesses, strict=True):
            radius += thickness
            shapes[region] = replace(base, radius=radius, inner_radius=0.0)
            expressions[region] = (
                region if previous is None else ("difference", (region, previous))
            )
            previous = region
        refs = {"outer": (regions[-1], "outer"), "axis": (regions[-1], "axis")}
        if base.inner_radius > 0:
            refs["inner"] = ("(hole)", "outer")
    boundaries = {
        name: tuple(refs[side] for side in spec.sides[name])
        for name in outer_boundary_names(model)
    }
    return CsgModel(
        model.geometry.space,
        shapes,
        expressions,
        boundaries,
        source="primitive",
        measure=base.measure,
    )
