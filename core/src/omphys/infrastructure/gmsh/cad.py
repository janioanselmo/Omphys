"""``GeometryMesher`` adapter for CAD files (STEP, IGES, BREP) through Gmsh/OpenCASCADE (ADR 0014).

The ``geometry.source`` section names the file and says which CAD solids make
each region and which faces make each boundary::

    geometry:
      space: 3d
      regions: [plate, insulation]
      boundaries: [heated, cooled]
      source:
        cad: layers.step                # .step/.stp, .iges/.igs, .brep; relative to the model
        unit: mm                        # only for BREP, which has no unit
        regions:                        # optional; by default a region takes the solids
          plate: Plate                  #   whose CAD name is the region's name
          insulation: [Foam, Cover]     # several CAD names
        boundaries:                     # faces have no names in most STEP files:
          heated: {plane: {z: 0 m}}     #   faces lying in a plane
          cooled: {box: [[0 m, 0 m, 3 mm], [10 mm, 10 mm, 3 mm]]}   # faces inside a box

A solid's CAD name is the last part of its label (STEP product name); the full
label also matches. Touching solids are fragmented so that the mesh is
conforming across them. Every solid must belong to one region; faces not
selected get the physics' natural condition. The mapping is reported in the
run manifest (RF-31). Gmsh, dolfinx and mpi4py are imported inside the functions.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from omphys.application.dto.convert import quantity
from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.domain.shared import DomainError, Quantity
from omphys.infrastructure.engine import engine_missing
from omphys.infrastructure.gmsh.common import (
    apply_mesh_settings,
    check_mesh_settings,
    on_root,
    to_dolfinx,
)

FORMATS = {".step": "step", ".stp": "step", ".iges": "iges", ".igs": "iges", ".brep": "brep"}
"""CAD file suffixes and their format."""

Coordinate = str | float


class BoxSelector(BaseModel):
    """Entities whose bounding box lies inside a box given by two opposite corners."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    box: list[list[Coordinate]] = Field(min_length=2, max_length=2)

    @field_validator("box")
    @classmethod
    def _three_coordinates(cls, corners: list[list[Coordinate]]) -> list[list[Coordinate]]:
        if any(len(corner) != 3 for corner in corners):
            msg = "each corner needs three coordinates, e.g. [0 m, 0 m, 0 m]"
            raise ValueError(msg)
        return corners


class PlaneSelector(BaseModel):
    """Entities lying in a plane normal to an axis, e.g. ``{plane: {z: 0 m}}``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    plane: dict[Literal["x", "y", "z"], Coordinate] = Field(min_length=1, max_length=1)


Selector = BoxSelector | PlaneSelector | str | list[str]
"""CAD names, or a geometric selector."""


class CadSource(BaseModel):
    """Shape of ``geometry.source`` for a CAD file."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    cad: str
    unit: str | None = None
    regions: dict[str, BoxSelector | str | list[str]] = Field(default_factory=dict)
    boundaries: dict[str, Selector] = Field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CadFile:
    """A checked CAD source: the file, its format and the scale to metres."""

    spec: CadSource
    path: Path
    format: str
    scale: float


def _meters(value: Coordinate, where: str) -> float:
    try:
        q: Quantity = quantity(value).require_dimension("m", name=where)
    except DomainError as error:
        raise SimulationError(str(error)) from error
    return q.si_value


def parse_cad_source(model: SimulationModel, source: Mapping[str, Any], base_dir: Path) -> CadFile:
    """Check a CAD ``geometry.source`` against the model, without opening the file.

    Raises
    ------
    SimulationError
        If the source is malformed, the file is missing or of an unknown kind,
        a BREP file has no unit, the space is not 3D or a name is not declared.
    """
    try:
        spec = CadSource.model_validate(source)
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        msg = f"geometry.source.{where}: {first['msg']}"
        raise SimulationError(msg) from error
    if model.geometry.space is not Space.SOLID:
        msg = f"CAD geometry needs space 3d for now, not {model.geometry.space.value}"
        raise SimulationError(msg)
    path = Path(spec.cad)
    if not path.is_absolute():
        path = base_dir / path
    kind = FORMATS.get(path.suffix.lower())
    if kind is None:
        msg = f"geometry.source.cad: unknown CAD format {path.suffix!r}; use {', '.join(FORMATS)}"
        raise SimulationError(msg)
    if not path.is_file():
        msg = f"geometry.source.cad: file not found: {path}"
        raise SimulationError(msg)
    scale = 1.0
    if kind == "brep":
        if spec.unit is None:
            msg = "geometry.source.unit is required for BREP files, which carry no unit (e.g. mm)"
            raise SimulationError(msg)
        scale = _meters(f"1 {spec.unit}", "geometry.source.unit")
    elif spec.unit is not None:
        msg = f"geometry.source.unit is only for BREP files; a {kind.upper()} file has its own"
        raise SimulationError(msg)
    for what, declared, given in (
        ("regions", model.geometry.region_names, spec.regions),
        ("boundaries", model.geometry.boundary_names, spec.boundaries),
    ):
        unknown = sorted(set(given) - {str(name) for name in declared})
        if unknown:
            msg = f"geometry.source.{what} names undeclared {what}: {', '.join(unknown)}"
            raise SimulationError(msg)
    return CadFile(spec, path, kind, scale)


def cad_name(label: str) -> str:
    """CAD name of an entity: the last part of its Gmsh label (``Shapes/A/1/Plate``: ``Plate``)."""
    return label.rsplit("/", 1)[-1]


def matches(label: str, names: list[str]) -> bool:
    """Whether an entity label matches any of ``names`` (its CAD name or its full label)."""
    return bool(label) and (label in names or cad_name(label) in names)


def describe(selector: Selector) -> Any:
    """JSON-friendly form of a selector, for the mapping report."""
    if isinstance(selector, BaseModel):
        return selector.model_dump()
    return selector


class GmshCadMesher:
    """Import a CAD file, map its solids and faces to regions and boundaries, and mesh it."""

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        """Build and mesh the CAD geometry described by ``source``.

        Raises
        ------
        SimulationError
            If the source is invalid, a selector matches nothing or overlaps
            another, a solid has no region, or the file cannot be read.
        """
        if source is None:  # pragma: no cover - GmshMesher dispatches on "cad"
            msg = "geometry.source is required"
            raise SimulationError(msg)
        cad = parse_cad_source(model, source, base_dir)
        check_mesh_settings(model)
        try:
            import gmsh
            from mpi4py import MPI
        except ImportError as error:
            raise engine_missing(error) from error

        comm = MPI.COMM_WORLD
        regions = [str(name) for name in model.geometry.region_names]
        boundaries = [str(name) for name in model.geometry.boundary_names]
        region_tags = {name: index for index, name in enumerate(regions, start=1)}
        boundary_tags = {name: index for index, name in enumerate(boundaries, start=1)}
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)

            def build() -> dict[str, Any]:
                gmsh.model.add(str(model.name))
                solids = _import(gmsh, cad)
                report = _map(gmsh, cad, solids, region_tags, boundary_tags)
                apply_mesh_settings(gmsh, model)
                gmsh.model.mesh.generate(3)
                return report

            report = on_root(comm, build)
            return to_dolfinx(gmsh, comm, 3, region_tags, boundary_tags, report)
        finally:
            gmsh.finalize()


def _import(gmsh: Any, cad: CadFile) -> dict[int, str]:
    """Import the file in metres and fragment it; return the solids and their labels.

    Raises
    ------
    SimulationError
        If the file has no solid, cannot be read, or two solids overlap.
    """
    occ = gmsh.model.occ
    if cad.format in ("step", "iges"):
        gmsh.option.setString("Geometry.OCCTargetUnit", "M")
    try:
        occ.importShapes(str(cad.path), highestDimOnly=True)
    except Exception as error:  # Gmsh raises a bare Exception
        msg = f"cannot read {cad.path.name}: {error}"
        raise SimulationError(msg) from error
    occ.synchronize()
    entities = gmsh.model.getEntities(3)
    if not entities:
        msg = f"{cad.path.name} has no solid; CAD geometry needs closed solids"
        raise SimulationError(msg)
    if cad.scale != 1.0:
        occ.dilate(entities, 0, 0, 0, cad.scale, cad.scale, cad.scale)
        occ.synchronize()
    labels = {tag: gmsh.model.getEntityName(3, tag) for _, tag in entities}
    if len(entities) == 1:
        return labels
    _, pieces = occ.fragment(entities, [])
    occ.synchronize()
    fragmented: dict[int, str] = {}
    for (_, tag), parts in zip(entities, pieces, strict=True):
        for _, part in parts:
            if part in fragmented:
                msg = (
                    f"CAD solids {labels[tag] or tag} and {fragmented[part] or part} overlap; "
                    "a point must belong to one solid only"
                )
                raise SimulationError(msg)
            fragmented[part] = labels[tag]
    return fragmented


_OCC_PADDING = 1e-7
"""OpenCASCADE pads every bounding box by about this much (in model units, here m)."""


def _tolerance(gmsh: Any) -> float:
    """Slack of the geometric selectors, in m: above OCC's padding, small next to the part."""
    box = gmsh.model.getBoundingBox(-1, -1)
    diagonal = float(sum((box[i + 3] - box[i]) ** 2 for i in range(3)) ** 0.5)
    return 1e-6 * diagonal + 10 * _OCC_PADDING


def _in_box(gmsh: Any, dim: int, low: list[float], high: list[float]) -> set[int]:
    tol = _tolerance(gmsh)
    lo = [min(a, b) - tol for a, b in zip(low, high, strict=True)]
    hi = [max(a, b) + tol for a, b in zip(low, high, strict=True)]
    return {tag for _, tag in gmsh.model.getEntitiesInBoundingBox(*lo, *hi, dim)}


def _select(gmsh: Any, dim: int, selector: Selector, candidates: Mapping[int, str]) -> set[int]:
    if isinstance(selector, BoxSelector):
        corners = [
            [_meters(value, "geometry.source box") for value in corner] for corner in selector.box
        ]
        return _in_box(gmsh, dim, corners[0], corners[1]) & set(candidates)
    if isinstance(selector, PlaneSelector):
        [(axis, value)] = selector.plane.items()
        index = "xyz".index(axis)
        box = gmsh.model.getBoundingBox(-1, -1)
        low, high = list(box[:3]), list(box[3:])
        low[index] = high[index] = _meters(value, "geometry.source plane")
        return _in_box(gmsh, dim, low, high) & set(candidates)
    names = [selector] if isinstance(selector, str) else selector
    return {tag for tag, label in candidates.items() if matches(label, names)}


def _map(
    gmsh: Any,
    cad: CadFile,
    solids: Mapping[int, str],
    region_tags: Mapping[str, int],
    boundary_tags: Mapping[str, int],
) -> dict[str, Any]:
    """Create the physical groups; return the mapping report.

    Raises
    ------
    SimulationError
        If a selector matches nothing or overlaps another, a solid has no
        region, or a boundary takes faces between two solids.
    """
    occ = gmsh.model.occ
    spec = cad.spec
    region_names = list(region_tags)
    owner: dict[int, str] = {}
    regions_report: dict[str, Any] = {}
    available = ", ".join(sorted({cad_name(label) for label in solids.values() if label}))
    for name in region_names:
        explicit = name in spec.regions
        selector: Selector = spec.regions.get(name, name)
        chosen = _select(gmsh, 3, selector, solids)
        if not chosen and not explicit and len(region_names) == 1:
            selector, chosen = "(all solids)", set(solids)
        if not chosen:
            msg = (
                f"region {name}: no CAD solid matches {describe(selector)!r}; "
                f"solids in {cad.path.name}: {available or '(unnamed)'}"
            )
            raise SimulationError(msg)
        for tag in sorted(chosen):
            if tag in owner:
                msg = f"CAD solid {solids[tag] or tag} is in both regions {owner[tag]} and {name}"
                raise SimulationError(msg)
            owner[tag] = name
        gmsh.model.addPhysicalGroup(3, sorted(chosen), region_tags[name], name=name)
        regions_report[name] = {
            "selector": describe(selector),
            "cad_names": sorted({cad_name(solids[t]) for t in chosen if solids[t]}),
            "solids": len(chosen),
            "volume_m3": sum(occ.getMass(3, t) for t in chosen),
        }
    unassigned = sorted(set(solids) - set(owner))
    if unassigned:
        listed = ", ".join(cad_name(solids[t]) or f"#{t}" for t in unassigned)
        msg = f"CAD solids without a region: {listed}; add them to a region in geometry.source"
        raise SimulationError(msg)

    faces = {tag: gmsh.model.getEntityName(2, tag) for _, tag in gmsh.model.getEntities(2)}
    taken: dict[int, str] = {}
    boundaries_report: dict[str, Any] = {}
    for name in boundary_tags:
        selector = spec.boundaries.get(name, name)
        chosen = _select(gmsh, 2, selector, faces)
        if not chosen:
            msg = f"boundary {name}: no CAD face matches {describe(selector)!r}"
            if name not in spec.boundaries:
                msg += " (faces rarely have names in STEP files: select them with plane or box)"
            raise SimulationError(msg)
        for tag in sorted(chosen):
            if tag in taken:
                msg = f"CAD face #{tag} is in both boundaries {taken[tag]} and {name}"
                raise SimulationError(msg)
            up, _ = gmsh.model.getAdjacencies(2, tag)
            if len(up) > 1:
                msg = (
                    f"boundary {name} takes face #{tag}, which lies between two solids; "
                    "conditions apply on outer faces only for now"
                )
                raise SimulationError(msg)
            taken[tag] = name
        gmsh.model.addPhysicalGroup(2, sorted(chosen), boundary_tags[name], name=name)
        boundaries_report[name] = {
            "selector": describe(selector),
            "faces": len(chosen),
            "area_m2": sum(occ.getMass(2, t) for t in chosen),
        }
    outer = [t for t in faces if len(gmsh.model.getAdjacencies(2, t)[0]) == 1]
    return {
        "source": "cad",
        "file": str(cad.path),
        "sha256": hashlib.sha256(cad.path.read_bytes()).hexdigest(),
        "regions": regions_report,
        "boundaries": boundaries_report,
        "unselected_outer_faces": len([t for t in outer if t not in taken]),
    }


@dataclass(frozen=True, slots=True)
class CadEntity:
    """A solid or face of a CAD file, as ``omphys cad`` lists it.

    Parameters
    ----------
    dim : int
        3 for a solid, 2 for a face.
    tag : int
        Gmsh tag after fragmenting (stable for a given file).
    name : str
        CAD name (empty if none).
    size : float
        Volume in m^3 or area in m^2.
    low, high : tuple of float
        Bounding box corners, in m.
    """

    dim: int
    tag: int
    name: str
    size: float
    low: tuple[float, float, float]
    high: tuple[float, float, float]


def inventory(path: Path, unit: str | None = None) -> tuple[CadEntity, ...]:
    """List the solids and faces of a CAD file, in metres, as the CAD mesher sees them.

    Raises
    ------
    SimulationError
        If the file cannot be read, has no solid, or a BREP file has no unit.
    """
    kind = FORMATS.get(path.suffix.lower())
    if kind is None:
        msg = f"unknown CAD format {path.suffix!r}; use {', '.join(FORMATS)}"
        raise SimulationError(msg)
    if not path.is_file():
        msg = f"file not found: {path}"
        raise SimulationError(msg)
    if kind == "brep" and unit is None:
        msg = "a BREP file carries no unit; give one (e.g. --unit mm)"
        raise SimulationError(msg)
    scale = _meters(f"1 {unit}", "unit") if kind == "brep" else 1.0
    try:
        import gmsh
    except ImportError as error:
        raise engine_missing(error) from error
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        solids = _import(gmsh, CadFile(CadSource(cad=str(path)), path, kind, scale))
        entities = []
        for dim in (3, 2):
            for _, tag in gmsh.model.getEntities(dim):
                label = solids.get(tag, "") if dim == 3 else gmsh.model.getEntityName(2, tag)
                box = gmsh.model.getBoundingBox(dim, tag)
                entities.append(
                    CadEntity(
                        dim,
                        tag,
                        cad_name(label) if label else "",
                        float(gmsh.model.occ.getMass(dim, tag)),
                        (box[0], box[1], box[2]),
                        (box[3], box[4], box[5]),
                    )
                )
        return tuple(entities)
    finally:
        gmsh.finalize()
