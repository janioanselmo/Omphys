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

In 2D (``space: 2d`` or ``2d_axisymmetric``) the file holds planar faces in the
plane z = 0: regions take named faces, and boundaries take outer edges, by
``line`` (edges lying on a line normal to an axis) or ``box`` (two coordinates
per corner). Axes are the model's coordinates: ``x``/``y`` in 2d, ``r``/``z``
(the file's x and y) in 2d_axisymmetric, where the faces must lie at r >= 0::

    geometry:
      space: 2d_axisymmetric
      regions: [pipe, insulation]
      boundaries: [inner, outer]
      source:
        cad: section.step
        regions: {pipe: Steel, insulation: Foam}
        boundaries:
          inner: {line: {r: 10 mm}}
          outer: {box: [[30 mm, 0 m], [30 mm, 50 mm]]}

A solid's or face's CAD name is the last part of its label (STEP product name);
the full label also matches. Touching solids (faces) are fragmented so that the
mesh is conforming across them. Every solid (face) must belong to one region;
faces (edges) not selected get the physics' natural condition. The mapping is
reported in the run manifest (RF-31). Gmsh, dolfinx and mpi4py are imported
inside the functions.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from omphys.application.dto.selectors import (
    BoxSelector,
    LineSelector,
    PlaneSelector,
    check_selectors,
)
from omphys.application.ports.documents import Location, dotted
from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.infrastructure.engine import engine_missing
from omphys.infrastructure.gmsh.common import (
    GmshPlan,
    MissingFileError,
    apply_mesh_settings,
    check_mesh_settings,
    mesh_plan,
    model_tags,
    outer_boundary_names,
    scaled_import,
    tag_interfaces,
)
from omphys.infrastructure.gmsh.locations import SOURCE, check_declared, located, malformed, meters
from omphys.infrastructure.gmsh.periodic import match_sides
from omphys.infrastructure.gmsh.session import start_gmsh

FORMATS = {".step": "step", ".stp": "step", ".iges": "iges", ".igs": "iges", ".brep": "brep"}
"""CAD file suffixes and their format."""

FREECAD_HINT = "; a FreeCAD document is read as geometry.source.freecad"

ENTITY = {3: "solid", 2: "face", 1: "edge"}
"""Name of a CAD entity of each dimension."""


Selector = BoxSelector | PlaneSelector | LineSelector | str | list[str]
"""CAD names, or a geometric selector."""


class CadSource(BaseModel):
    """A CAD file (STEP, IGES or BREP) as the geometry."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    cad: str
    unit: str | None = None
    regions: dict[str, BoxSelector | str | list[str]] = Field(default_factory=dict)
    boundaries: dict[str, Selector] = Field(default_factory=dict)
    interfaces: dict[str, Selector] = Field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Named:
    """What each name selects, when the source knows it (a FreeCAD document, ADR 0067).

    Parameters
    ----------
    entities : Mapping of str to set of int
        Tags of the solids of each name that a region may use.
    sides : Mapping of str to set of int
        Tags of the faces of each name that a boundary or an interface may use.
    """

    entities: Mapping[str, set[int]] = field(default_factory=dict)
    sides: Mapping[str, set[int]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CadFile:
    """A checked CAD source: the file, its format, the scale to metres and the model's space."""

    spec: CadSource
    path: Path
    format: str
    scale: float
    space: Space = Space.SOLID

    @property
    def dim(self) -> int:
        """Dimension of the CAD entities that make the regions (3 solids, 2 faces)."""
        return self.space.dimension


def parse_cad_source(model: SimulationModel, source: Mapping[str, Any], base_dir: Path) -> CadFile:
    """Check a CAD ``geometry.source`` against the model, without opening the file.

    Raises
    ------
    SimulationError
        If the source is malformed, the file is missing or of an unknown kind,
        a BREP file has no unit, the space is 1D, a selector does not fit the
        space or a name is not declared.
    """
    try:
        spec = CadSource.model_validate(source)
    except ValidationError as error:
        raise malformed(error, source) from error
    space = model.geometry.space
    if space is Space.LINE:
        msg = f"CAD geometry needs space 3d, 2d or 2d_axisymmetric, not {space.value}"
        raise SimulationError(msg, ("geometry", "space"))
    blocks = selectors_by_name(model, spec.regions, spec.boundaries, spec.interfaces)
    check_selectors(blocks, space)
    path = Path(spec.cad)
    if not path.is_absolute():
        path = base_dir / path
    kind = FORMATS.get(path.suffix.lower())
    if kind is None:
        msg = (
            f"geometry.source.cad: unknown CAD format {path.suffix!r}; "
            f"use {', '.join(FORMATS)} or .stl"
            f"{FREECAD_HINT if path.suffix.lower() == '.fcstd' else ''}"
        )
        raise SimulationError(msg, (*SOURCE, "cad"))
    scale = 1.0
    if kind == "brep":
        if spec.unit is None:
            msg = "geometry.source.unit is required for BREP files, which carry no unit (e.g. mm)"
            raise SimulationError(msg, (*SOURCE, "unit"))
        scale = meters(f"1 {spec.unit}", (*SOURCE, "unit"))
    elif spec.unit is not None:
        msg = f"geometry.source.unit is only for BREP files; a {kind.upper()} file has its own"
        raise SimulationError(msg, (*SOURCE, "unit"))
    geometry = model.geometry
    for what, declared, given in (
        ("regions", geometry.region_names, spec.regions),
        ("boundaries", outer_boundary_names(model), spec.boundaries),
        ("interfaces", geometry.interface_names, spec.interfaces),
    ):
        check_declared(what, declared, given)
    if not path.is_file():
        msg = f"geometry.source.cad: file not found: {path}"
        raise MissingFileError(msg, (*SOURCE, "cad"))
    if kind == "step":
        _check_step_names(path, blocks, space)
    return CadFile(spec, path, kind, scale, space)


def selectors_by_name(
    model: SimulationModel,
    regions: Mapping[str, Selector],
    boundaries: Mapping[str, Selector],
    interfaces: Mapping[str, Selector],
) -> dict[str, dict[str, Selector]]:
    """Return the selectors of a source with those left out, which are the names themselves.

    The one region of a model without a selector takes everything, so it is not there.
    """
    names = [str(name) for name in model.geometry.region_names]
    outer = outer_boundary_names(model)
    own_regions: dict[str, Selector] = {} if len(names) == 1 else {name: name for name in names}
    own_boundaries: dict[str, Selector] = {name: name for name in outer}
    return {
        "regions": {**own_regions, **regions},
        "boundaries": {**own_boundaries, **boundaries},
        "interfaces": dict(interfaces),
    }


_STEP_ENDS = ("ISO-10303-21;", "END-ISO-10303-21;")
_LARGEST_STEP = 20_000_000
"""Size, in bytes, of the largest STEP file whose names are looked up while it is checked."""
_OCC_NAMES = frozenset(
    ("ASSEMBLY", "COMPOUND", "COMPSOLID", "SOLID", "SHELL", "FACE", "WIRE", "EDGE", "VERTEX")
)
"""Names that OpenCASCADE gives to shapes that have none in the file."""


@lru_cache(maxsize=4)
def _step_text(path: Path, changed: int, size: int) -> str | None:
    """Text of a STEP file without its white space, or ``None`` if it is not a whole one.

    A name may be broken at the end of a line. ``changed`` and ``size`` are only for the cache.
    """
    text = "".join(path.read_text(encoding="latin-1").split())
    begins, ends = _STEP_ENDS
    return text if text.startswith(begins) and text.endswith(ends) else None


def _check_step_names(
    path: Path, blocks: Mapping[str, Mapping[str, Selector]], space: Space
) -> None:
    """Refuse a name that is nowhere in the text of a STEP file, without Gmsh.

    A name that is there may still be of something else: the run looks at the solids and faces.
    Names with characters that the file writes in another way are left to it too.

    Raises
    ------
    SimulationError
        At the selector that has the name.
    """
    about = path.stat()
    if about.st_size > _LARGEST_STEP:
        return
    text = _step_text(path, about.st_mtime_ns, about.st_size)
    if text is None:
        return
    by_place = "plane or box" if space is Space.SOLID else "line or box"
    for what, selectors in blocks.items():
        for name, selector in selectors.items():
            for given in names_of(selector):
                label = cad_name(given)
                plain = label.isascii() and label.isprintable() and not set("'\\") & set(label)
                if not plain or label in _OCC_NAMES or "".join(label.split()) in text:
                    continue
                where: Location = (*SOURCE, what, name)
                hint = "" if what == "regions" else f"; faces and edges are taken by {by_place}"
                msg = f"{dotted(where)}: nothing in {path.name} is named {given}{hint}"
                raise SimulationError(msg, where)


def names_of(selector: Selector) -> list[str]:
    """Return the names of a selector; none if it is a place."""
    if isinstance(selector, str):
        return [selector]
    return selector if isinstance(selector, list) else []


def cad_name(label: str) -> str:
    """CAD name of an entity: the last part of its Gmsh label (``Shapes/A/1/Plate``: ``Plate``)."""
    return label.rsplit("/", 1)[-1]


def matches(label: str, names: list[str]) -> bool:
    """Whether an entity label matches any of ``names`` (its CAD name or its full label)."""
    return bool(label) and (label in names or cad_name(label) in names)


def refuse_unmatched(names: list[str], labels: Iterable[str], where: Location) -> None:
    """Raise if some of the names of a list match a label and others match none.

    When none matches, the caller has a better message.

    Raises
    ------
    SimulationError
        Naming those that match nothing; they used to be ignored.
    """
    labels = list(labels)
    absent = [name for name in names if not any(matches(label, [name]) for label in labels)]
    if absent and len(absent) < len(names):
        msg = (
            f"{dotted(where)}: nothing here is named {', '.join(absent)}; remove it or correct it"
        )
        raise SimulationError(msg, where)


def describe(selector: Selector) -> Any:
    """JSON-friendly form of a selector, for the mapping report."""
    if isinstance(selector, BaseModel):
        return selector.model_dump()
    return selector


class GmshCadMesher:
    """Import a CAD file, map its solids (faces) and faces (edges) to regions and boundaries."""

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        """Build and mesh the CAD geometry described by ``source``.

        Raises
        ------
        SimulationError
            If the source is invalid, a selector matches nothing or overlaps
            another, a solid (face) has no region, the file does not fit the
            space, or the file cannot be read.
        """
        plan = self.plan(model, source, base_dir)
        meshed = mesh_plan(plan, model)
        return tag_interfaces(meshed, model, model_tags(model)[2], plan.selectors)

    def plan(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> GmshPlan:
        """Check ``source`` and return how to build the named CAD geometry in Gmsh.

        Raises
        ------
        SimulationError
            If the source is invalid or a mesh setting is not supported yet;
            the plan's ``build`` raises it for the problems found in the file.
        """
        if source is None:  # pragma: no cover - GmshMesher dispatches on "cad"
            msg = "geometry.source is required"
            raise SimulationError(msg)
        cad = parse_cad_source(model, source, base_dir)
        check_mesh_settings(model)
        region_tags, boundary_tags, interface_tags = model_tags(model)

        def build(gmsh: Any, generate: int) -> dict[str, Any]:
            gmsh.model.add(str(model.name))
            with located((*SOURCE, "cad")):  # what is wrong is in the file it names
                dim, entities = _import(gmsh, cad)
                _check_fits_space(gmsh, cad, dim)
            report = map_entities(gmsh, cad, entities, region_tags, boundary_tags)
            map_interfaces(gmsh, cad, model, region_tags, interface_tags)
            report.update(match_sides(gmsh, model))
            report.update(apply_mesh_settings(gmsh, model, generate))
            gmsh.model.mesh.generate(generate)
            return report

        selectors = {name: describe(s) for name, s in cad.spec.interfaces.items()}
        return GmshPlan(cad.dim, build, selectors)


def _import(gmsh: Any, cad: CadFile) -> tuple[int, dict[int, str]]:
    """Import the file in metres and fragment its highest-dimension entities.

    Returns
    -------
    tuple
        The dimension of the entities (3 solids, 2 faces) and their labels by
        tag after fragmenting.

    Raises
    ------
    SimulationError
        If the file has neither solid nor face, cannot be read, or two of its
        solids (faces) overlap.
    """
    occ = gmsh.model.occ
    if cad.format in ("step", "iges"):
        gmsh.option.setString("Geometry.OCCTargetUnit", "M")
    try:
        with scaled_import(gmsh, cad.scale):
            occ.importShapes(str(cad.path), highestDimOnly=True)
    except Exception as error:  # Gmsh raises a bare Exception
        msg = f"cannot read {cad.path.name}: {error}"
        raise SimulationError(msg) from error
    occ.synchronize()
    dim = 3 if gmsh.model.getEntities(3) else 2
    entities = gmsh.model.getEntities(dim)
    if not entities:
        msg = (
            f"{cad.path.name} has no solid or face; CAD geometry needs closed solids (3d) "
            "or planar faces (2d)"
        )
        raise SimulationError(msg)
    labels = {tag: gmsh.model.getEntityName(dim, tag) for _, tag in entities}
    return dim, fragment_entities(gmsh, dim, labels)[0]


def fragment_entities(
    gmsh: Any,
    dim: int,
    labels: Mapping[int, str],
    faces: Sequence[int] = (),
    shown: Callable[[str], str] = cad_name,
) -> tuple[dict[int, str], list[set[int]]]:
    """Cut the entities of a dimension where they touch, so that the mesh is conforming.

    Parameters
    ----------
    gmsh : module
        Gmsh, with the entities in its current model.
    dim : int
        Their dimension.
    labels : Mapping of int to str
        Label of each entity, by tag.
    faces : sequence of int, optional
        Tags of faces that are cut together with them.
    shown : callable, optional
        How to write a label in a message.

    Returns
    -------
    tuple
        The labels by tag after the cut, and the tags that each of ``faces`` became.

    Raises
    ------
    SimulationError
        If two entities overlap.
    """
    if len(labels) + len(faces) < 2:
        return dict(labels), [{tag} for tag in faces]
    occ = gmsh.model.occ
    tools = [(2, tag) for tag in faces]
    _, pieces = occ.fragment([(dim, tag) for tag in labels], tools)
    occ.synchronize()
    fragmented: dict[int, str] = {}
    for tag, parts in zip(labels, pieces, strict=False):  # the pieces of the faces come after
        for _, part in parts:
            if part in fragmented:
                msg = (
                    f"CAD {ENTITY[dim]}s {shown(labels[tag]) or tag} and "
                    f"{shown(fragmented[part]) or part} "
                    f"overlap; a point must belong to one {ENTITY[dim]} only"
                )
                raise SimulationError(msg)
            fragmented[part] = labels[tag]
    return fragmented, [{tag for _, tag in parts} for parts in pieces[len(labels) :]]


def _check_fits_space(gmsh: Any, cad: CadFile, dim: int) -> None:
    """Raise unless the imported entities suit the model's space.

    3D needs solids; 2D needs faces in the plane z = 0, and 2d_axisymmetric
    also needs them at r = x >= 0.

    Raises
    ------
    SimulationError
        If the file has solids in 2D or only faces in 3D, the faces of a 2D
        model leave the plane z = 0, or an axisymmetric section reaches r < 0.
    """
    space = cad.space
    if dim != cad.dim:
        msg = (
            f"space 3d needs closed solids, but {cad.path.name} has faces only "
            "(for a planar section use space 2d or 2d_axisymmetric)"
            if space is Space.SOLID
            else f"space {space.value} needs planar faces in the plane z = 0, "
            f"but {cad.path.name} has solids"
        )
        raise SimulationError(msg)
    if dim == 3:
        return
    padded = gmsh.model.getBoundingBox(-1, -1)
    box = [v + _OCC_PADDING for v in padded[:3]] + [v - _OCC_PADDING for v in padded[3:]]
    tol = _tolerance(gmsh)
    if box[2] < -tol or box[5] > tol:
        msg = (
            f"space {space.value} needs the faces of {cad.path.name} in the plane z = 0, "
            f"but they span z = {box[2]:.6g} m to {box[5]:.6g} m; "
            "move or project the section onto z = 0 in the CAD program"
        )
        raise SimulationError(msg)
    if space is Space.AXISYMMETRIC and box[0] < -tol:
        msg = (
            "a 2d_axisymmetric geometry must lie at r >= 0 (x is the radius); "
            f"{cad.path.name} reaches r = {box[0]:.6g} m"
        )
        raise SimulationError(msg)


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


def _select(
    gmsh: Any,
    dim: int,
    selector: Selector,
    candidates: Mapping[int, str],
    space: Space,
    where: Location,
    named: Mapping[str, set[int]] | None = None,
) -> set[int]:
    """Entities of ``candidates`` that a selector takes; ``where`` locates it in the model file.

    A name is looked up in ``named`` when it is given, else in the labels of the candidates.
    """
    if isinstance(selector, BoxSelector):
        corners = [
            [meters(value, (*where, "box", c, i)) for i, value in enumerate(corner)]
            + [0.0] * (3 - len(corner))
            for c, corner in enumerate(selector.box)
        ]
        return _in_box(gmsh, dim, corners[0], corners[1]) & set(candidates)
    if isinstance(selector, PlaneSelector | LineSelector):
        axis: str
        axes: tuple[str, ...]
        if isinstance(selector, PlaneSelector):
            [(axis, value)] = selector.plane.items()
            kind, axes = "plane", ("x", "y", "z")
        else:
            [(axis, value)] = selector.line.items()
            kind, axes = "line", space.coordinates
        index = axes.index(axis)
        box = gmsh.model.getBoundingBox(-1, -1)
        low, high = list(box[:3]), list(box[3:])
        low[index] = high[index] = meters(value, (*where, kind, axis))
        return _in_box(gmsh, dim, low, high) & set(candidates)
    names = [selector] if isinstance(selector, str) else selector
    if named is not None:
        return {tag for name in names for tag in named.get(name, ())}
    refuse_unmatched(names, candidates.values(), where)
    return {tag for tag, label in candidates.items() if matches(label, names)}


def map_interfaces(
    gmsh: Any,
    cad: CadFile,
    model: SimulationModel,
    region_tags: Mapping[str, int],
    interface_tags: Mapping[str, int],
    named: Named | None = None,
) -> None:
    """Mark the CAD faces (2D: edges) of each restricted interface with its tag (ADR 0020).

    An interface without a selector takes every facet between its two regions,
    found on the mesh (:func:`~omphys.infrastructure.gmsh.common.tag_interfaces`).

    Raises
    ------
    SimulationError
        If a selector takes no face between the interface's two regions.
    """
    dim = cad.dim
    side = ENTITY[dim - 1]
    regions = {
        name: {int(t) for t in gmsh.model.getEntitiesForPhysicalGroup(dim, tag)}
        for name, tag in region_tags.items()
    }
    sides = {
        tag: gmsh.model.getEntityName(dim - 1, tag) for _, tag in gmsh.model.getEntities(dim - 1)
    }
    for name, selector in cad.spec.interfaces.items():
        first, second = model.geometry.boundary(name).sides or ("", "")
        a, b = regions[str(first)], regions[str(second)]
        chosen = set()
        where = (*SOURCE, "interfaces", name)
        by_name = named.sides if named else None
        for tag in _select(gmsh, dim - 1, selector, sides, cad.space, where, by_name):
            up = set(gmsh.model.getAdjacencies(dim - 1, tag)[0])
            if len(up) == 2 and up & a and up & b:
                chosen.add(tag)
        if not chosen:
            msg = (
                f"interface {name}: no CAD {side} between {first} and {second} matches "
                f"{describe(selector)!r}"
            )
            raise SimulationError(msg, where)
        gmsh.model.addPhysicalGroup(dim - 1, sorted(chosen), interface_tags[name], name=name)


def map_entities(
    gmsh: Any,
    cad: CadFile,
    entities: Mapping[int, str],
    region_tags: Mapping[str, int],
    boundary_tags: Mapping[str, int],
    named: Named | None = None,
) -> dict[str, Any]:
    """Create the physical groups; return the mapping report.

    Regions take the solids (3D) or faces (2D) in ``entities``; boundaries
    take faces (3D) or edges (2D) of the outer boundary.

    Raises
    ------
    SimulationError
        If a selector matches nothing or overlaps another, a solid (face) has
        no region, or a boundary takes faces (edges) between two of them.
    """
    occ = gmsh.model.occ
    spec = cad.spec
    dim = cad.dim
    top, side = ENTITY[dim], ENTITY[dim - 1]
    size_key, side_size_key = ("volume_m3", "area_m2") if dim == 3 else ("area_m2", "length_m")
    region_names = list(region_tags)
    shown = str if named else cad_name  # a label of FreeCAD is a name, not a path
    owner: dict[int, str] = {}
    regions_report: dict[str, Any] = {}
    available = ", ".join(sorted({shown(label) for label in entities.values() if label}))
    for name in region_names:
        explicit = name in spec.regions
        selector: Selector = spec.regions.get(name, name)
        where: Location = (*SOURCE, "regions", name)
        by_name = named.entities if named else None
        chosen = _select(gmsh, dim, selector, entities, cad.space, where, by_name)
        if not chosen and not explicit and len(region_names) == 1:
            selector, chosen = f"(all {top}s)", set(entities)
        if not chosen:
            msg = (
                f"region {name}: no CAD {top} matches {describe(selector)!r}; "
                f"{top}s in {cad.path.name}: {available or '(unnamed)'}"
            )
            raise SimulationError(msg, where)
        for tag in sorted(chosen):
            if tag in owner:
                msg = (
                    f"CAD {top} {entities[tag] or tag} is in both regions {owner[tag]} and {name}"
                )
                raise SimulationError(msg, where)
            owner[tag] = name
        gmsh.model.addPhysicalGroup(dim, sorted(chosen), region_tags[name], name=name)
        regions_report[name] = {
            "selector": describe(selector),
            "cad_names": sorted({shown(entities[t]) for t in chosen if entities[t]}),
            f"{top}s": len(chosen),
            size_key: sum(occ.getMass(dim, t) for t in chosen),
        }
    unassigned = sorted(set(entities) - set(owner))
    if unassigned:
        listed = ", ".join(shown(entities[t]) or f"#{t}" for t in unassigned)
        msg = f"CAD {top}s without a region: {listed}; add them to a region in geometry.source"
        raise SimulationError(msg, (*SOURCE, "regions"))

    sides = {
        tag: gmsh.model.getEntityName(dim - 1, tag) for _, tag in gmsh.model.getEntities(dim - 1)
    }
    taken: dict[int, str] = {}
    boundaries_report: dict[str, Any] = {}
    for name in boundary_tags:
        selector = spec.boundaries.get(name, name)
        where = (*SOURCE, "boundaries", name)
        by_name = named.sides if named else None
        chosen = _select(gmsh, dim - 1, selector, sides, cad.space, where, by_name)
        if not chosen:
            msg = f"boundary {name}: no CAD {side} matches {describe(selector)!r}"
            if name not in spec.boundaries:
                how = "plane or box" if dim == 3 else "line or box"
                msg += f" ({side}s rarely have names in STEP files: select them with {how})"
            raise SimulationError(msg, where)
        for tag in sorted(chosen):
            if tag in taken:
                msg = f"CAD {side} #{tag} is in both boundaries {taken[tag]} and {name}"
                raise SimulationError(msg, where)
            up, _ = gmsh.model.getAdjacencies(dim - 1, tag)
            if len(up) > 1:
                msg = (
                    f"boundary {name} takes {side} #{tag}, which lies between two {top}s; "
                    f"boundaries are outer {side}s: declare a {side} between two regions "
                    "under geometry.interfaces"
                )
                raise SimulationError(msg, where)
            taken[tag] = name
        gmsh.model.addPhysicalGroup(dim - 1, sorted(chosen), boundary_tags[name], name=name)
        boundaries_report[name] = {
            "selector": describe(selector),
            f"{side}s": len(chosen),
            side_size_key: sum(occ.getMass(dim - 1, t) for t in chosen),
        }
    outer = [t for t in sides if len(gmsh.model.getAdjacencies(dim - 1, t)[0]) == 1]
    return {
        "source": "cad",
        "file": str(cad.path),
        "sha256": hashlib.sha256(cad.path.read_bytes()).hexdigest(),
        "regions": regions_report,
        "boundaries": boundaries_report,
        f"unselected_outer_{side}s": len([t for t in outer if t not in taken]),
    }


@dataclass(frozen=True, slots=True)
class CadEntity:
    """A solid, face or edge of a CAD file, as ``omphys cad`` lists it.

    Parameters
    ----------
    dim : int
        3 for a solid, 2 for a face, 1 for an edge.
    tag : int
        Gmsh tag after fragmenting (stable for a given file).
    name : str
        CAD name (empty if none).
    size : float
        Volume in m^3, area in m^2 or length in m.
    low, high : tuple of float
        Bounding box corners, in m.
    between : tuple of str, optional
        For a face (2D: edge) shared by two solids (faces), their CAD names
        (``#<tag>`` if unnamed): it can make an interface, not a boundary
        (ADR 0020). Empty for an outer face and for solids.
    """

    dim: int
    tag: int
    name: str
    size: float
    low: tuple[float, float, float]
    high: tuple[float, float, float]
    between: tuple[str, ...] = ()


def inventory(path: Path, unit: str | None = None) -> tuple[CadEntity, ...]:
    """List a CAD file's entities, in metres, as the CAD mesher sees them.

    A file with solids lists its solids and faces; a file of faces (a 2D
    section) lists its faces and edges.

    Raises
    ------
    SimulationError
        If the file cannot be read, has neither solid nor face, or a BREP file
        has no unit.
    """
    kind = FORMATS.get(path.suffix.lower())
    if kind is None:
        hint = FREECAD_HINT if path.suffix.lower() == ".fcstd" else ""
        msg = f"unknown CAD format {path.suffix!r}; use {', '.join(FORMATS)} or .stl{hint}"
        raise SimulationError(msg)
    if not path.is_file():
        msg = f"file not found: {path}"
        raise SimulationError(msg)
    if kind == "brep" and unit is None:
        msg = "a BREP file carries no unit; give one (e.g. --unit mm)"
        raise SimulationError(msg)
    scale = meters(f"1 {unit}", "unit") if kind == "brep" else 1.0
    try:
        import gmsh
    except (ImportError, OSError) as error:  # OSError: the wheel misses a system library
        raise engine_missing(error) from error
    start_gmsh(gmsh)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        top, labelled = _import(gmsh, CadFile(CadSource(cad=str(path)), path, kind, scale))
        entities = []
        for dim in (top, top - 1):
            for _, tag in gmsh.model.getEntities(dim):
                label = labelled.get(tag, "") if dim == top else gmsh.model.getEntityName(dim, tag)
                box = gmsh.model.getBoundingBox(dim, tag)
                up = gmsh.model.getAdjacencies(dim, tag)[0] if dim < top else []
                between = (
                    tuple(cad_name(labelled.get(int(t), "")) or f"#{t}" for t in up)
                    if len(up) == 2
                    else ()
                )
                entities.append(
                    CadEntity(
                        dim,
                        tag,
                        cad_name(label) if label else "",
                        float(gmsh.model.occ.getMass(dim, tag)),
                        (box[0], box[1], box[2]),
                        (box[3], box[4], box[5]),
                        between,
                    )
                )
        return tuple(entities)
    finally:
        gmsh.finalize()
