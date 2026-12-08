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
Gmsh, dolfinx and mpi4py are imported inside the methods (infrastructure rule).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

from omphys.application.dto.convert import quantity
from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.domain.shared import DomainError
from omphys.infrastructure.engine import engine_missing
from omphys.infrastructure.gmsh.common import apply_mesh_settings, check_mesh_settings, to_dolfinx

Side = Literal["xmin", "xmax", "ymin", "ymax", "zmin", "zmax"]
_DIMENSION = {"interval": 1, "rectangle": 2, "box": 3}
_SPACES = {
    "interval": {Space.LINE},
    "rectangle": {Space.PLANE, Space.AXISYMMETRIC},
    "box": {Space.SOLID},
}


def _as_list(value: Any) -> Any:
    return [value] if isinstance(value, str) else value


class PrimitiveSource(BaseModel):
    """Shape of ``geometry.source`` for a Gmsh primitive."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    primitive: Literal["interval", "rectangle", "box"]
    size: list[str | float] = Field(min_length=1, max_length=3)
    origin: list[str | float] | None = None
    sides: dict[str, Annotated[list[Side], BeforeValidator(_as_list)]] = Field(
        default_factory=dict
    )


def _lengths(values: list[str | float], what: str, dimension: int) -> list[float]:
    if len(values) != dimension:
        msg = f"geometry.source.{what} needs {dimension} value(s), got {len(values)}"
        raise SimulationError(msg)
    lengths = []
    for value in values:
        try:
            q = quantity(value).require_dimension("m", name=f"geometry.source.{what}")
        except DomainError as error:
            raise SimulationError(str(error)) from error
        lengths.append(q.si_value)
    return lengths


def parse_source(model: SimulationModel, source: Mapping[str, Any] | None) -> PrimitiveSource:
    """Check ``geometry.source`` against the model.

    Raises
    ------
    SimulationError
        If the source is missing, malformed or inconsistent with the model.
    """
    if source is None:
        msg = "geometry.source is required to build the geometry (e.g. primitive: box)"
        raise SimulationError(msg)
    try:
        spec = PrimitiveSource.model_validate(source)
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        msg = f"geometry.source.{where}: {first['msg']}"
        raise SimulationError(msg) from error
    geometry = model.geometry
    if geometry.space not in _SPACES[spec.primitive]:
        msg = f"primitive {spec.primitive} does not fit space {geometry.space.value}"
        raise SimulationError(msg)
    if len(geometry.regions) != 1:
        msg = f"a primitive is a single region, but the model declares {len(geometry.regions)}"
        raise SimulationError(msg)
    declared = {str(name) for name in geometry.boundary_names}
    named = set(spec.sides)
    if declared != named:
        missing = ", ".join(sorted(declared - named)) or "-"
        extra = ", ".join(sorted(named - declared)) or "-"
        msg = (
            "geometry.source.sides must name every declared boundary and nothing else "
            f"(missing: {missing}; not declared: {extra})"
        )
        raise SimulationError(msg)
    sizes = _lengths(spec.size, "size", _DIMENSION[spec.primitive])
    if any(length <= 0 for length in sizes):
        msg = f"geometry.source.size must be positive, got {', '.join(map(str, spec.size))}"
        raise SimulationError(msg)
    if geometry.space is Space.AXISYMMETRIC and spec.origin:
        radius = _lengths(spec.origin, "origin", 2)[0]
        if radius < 0:
            msg = (
                "a 2d_axisymmetric rectangle must lie at r >= 0 (x is the radius); "
                f"its origin is at r = {radius:g} m"
            )
            raise SimulationError(msg)
    dimension = _DIMENSION[spec.primitive]
    allowed = ["xmin", "xmax", "ymin", "ymax", "zmin", "zmax"][: 2 * dimension]
    used: dict[str, str] = {}
    for name, sides in spec.sides.items():
        for side in sides:
            if side not in allowed:
                msg = f"side {side} does not exist on a {spec.primitive}; use {', '.join(allowed)}"
                raise SimulationError(msg)
            if side in used:
                msg = f"side {side} is given to both {used[side]} and {name}"
                raise SimulationError(msg)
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
        spec = parse_source(model, source)
        dimension = _DIMENSION[spec.primitive]
        size = _lengths(spec.size, "size", dimension)
        origin = _lengths(spec.origin, "origin", dimension) if spec.origin else [0.0] * dimension
        check_mesh_settings(model)
        region = str(model.geometry.region_names[0])
        boundaries = [str(name) for name in model.geometry.boundary_names]
        return _build(spec, size, origin, region, boundaries, model)


def _build(
    spec: PrimitiveSource,
    size: list[float],
    origin: list[float],
    region: str,
    boundaries: list[str],
    model: SimulationModel,
) -> MeshedGeometry:
    try:
        import gmsh
        from mpi4py import MPI
    except ImportError as error:
        raise engine_missing(error) from error

    comm = MPI.COMM_WORLD
    dimension = len(size)
    region_tags = {region: 1}
    boundary_tags = {name: index for index, name in enumerate(boundaries, start=1)}
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        if comm.rank == 0:
            gmsh.model.add(str(model.name))
            entity = _add_primitive(gmsh, spec.primitive, origin, size)
            gmsh.model.occ.synchronize()
            gmsh.model.addPhysicalGroup(dimension, [entity], region_tags[region], name=region)
            sides = _sides(gmsh, dimension, entity, origin, size)
            for name, side_list in spec.sides.items():
                tags = [sides[side] for side in side_list]
                gmsh.model.addPhysicalGroup(dimension - 1, tags, boundary_tags[name], name=name)
            apply_mesh_settings(gmsh, model)
            gmsh.model.mesh.generate(dimension)
        return to_dolfinx(gmsh, comm, dimension, region_tags, boundary_tags)
    finally:
        gmsh.finalize()


def _add_primitive(gmsh: Any, primitive: str, origin: list[float], size: list[float]) -> int:
    occ = gmsh.model.occ
    if primitive == "interval":
        start = occ.addPoint(origin[0], 0, 0)
        end = occ.addPoint(origin[0] + size[0], 0, 0)
        return int(occ.addLine(start, end))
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
