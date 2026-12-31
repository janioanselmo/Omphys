"""``GeometryMesher`` adapter for ready-made meshes with named groups (RF-02, ADR 0060).

The mesh is made elsewhere (Gmsh's GUI, a script, another tool that writes
``.msh``); its physical groups give the regions (groups of the mesh dimension)
and the boundaries (one dimension lower)::

    geometry:
      space: 2d
      regions: [wall]
      boundaries: [hot_face, cooled_face]
      source:
        mesh: wall.msh                  # Gmsh mesh, format 2 to 4.1; relative to the model
        unit: mm                        # optional: length unit of the file (default m)
        regions:                        # optional; by default a region takes the physical
          wall: [Steel, Weld]           #   group named like it; here two groups
        boundaries:
          hot_face: Inner               # physical group "Inner"
          cooled_face: {line: {x: 40 mm}}   # or by place: plane (3d), line (2d) or box

Every cell must belong to a region, and boundary groups must lie on the outer
surface (a facet between two regions belongs to an interface). The selectors by place are
those of a CAD file (:mod:`~omphys.infrastructure.gmsh.facets`). The cells are simplices
of first or second order (curved), all of one order. ``mesh.max_size`` and
``mesh.min_size`` do not apply: the file's mesh is used as it is. The mapping is
reported in the run manifest. Gmsh, dolfinx and mpi4py are imported inside the
functions.

Meshes of other programs (``.inp``, ``.bdf``, ``.nas``, ``.vtk``, ``.vtu``, ``.xdmf``) are read by
``infrastructure/io/meshes`` and put into Gmsh with their groups; all the above then
holds for them, except that ``unit`` is required.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

from omphys.application.dto.quantities import quantity
from omphys.application.dto.schema import OneOrList
from omphys.application.dto.selectors import PlaceSelector, selector_limits
from omphys.application.ports.documents import Location
from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.geometry import Space
from omphys.domain.geometry.mesh_spec import SUPPORTED_GEOMETRIC_ORDERS
from omphys.domain.model import SimulationModel
from omphys.domain.shared import DomainError
from omphys.infrastructure.engine import engine_missing
from omphys.infrastructure.gmsh.common import (
    GEOMETRIC_ORDER,
    GmshPlan,
    MissingFileError,
    check_mesh_settings,
    mesh_plan,
    model_tags,
    outer_boundary_names,
    tag_interfaces,
)
from omphys.infrastructure.gmsh.curved import refuse_folded, region_cells
from omphys.infrastructure.gmsh.facets import (
    NEARLY,
    TOLERANCE,
    Facets,
    add_facets,
    facet_keys,
    flat_axis,
    measure,
    mesh_facets,
    span,
)
from omphys.infrastructure.gmsh.imported import coincident_nodes, load_imported
from omphys.infrastructure.gmsh.locations import SOURCE, check_declared, malformed
from omphys.infrastructure.gmsh.session import start_gmsh
from omphys.infrastructure.io.meshes import CELL_DATA_SUFFIXES, IMPORTED_SUFFIXES, MeshFileError

MESH_SUFFIXES = (".msh", *IMPORTED_SUFFIXES)
"""Mesh files read: Gmsh's own, and those of other programs."""

_SIMPLICES = {1: "Line", 2: "Triangle", 3: "Tetrahedron"}
"""Gmsh element family of the simplex of each dimension."""

_NEWEST_FORMAT = 4.1
"""Newest version of the MSH format that Gmsh 4 reads; Gmsh 5 writes 4.2 by default."""

_STARTS = (b"$MeshFormat", b"$Comments", b"$NOD", b"$NOE", b"$ELM", b"$PTS", b"$PARA")
"""First words of a mesh, in every format that Gmsh reads; it runs anything else as a script."""

_FORMAT = re.compile(rb"^\$MeshFormat\s+(\d+(?:\.\d+)?)\s", re.MULTILINE)


def _as_list(value: Any) -> Any:
    return [value] if isinstance(value, str) else value


GroupNames = Annotated[list[str], BeforeValidator(_as_list), OneOrList, Field(min_length=1)]

FacetSelector = PlaceSelector | GroupNames
"""Names of groups of the file, or a place: the selectors of a CAD file."""


class MeshFileSource(BaseModel):
    """A mesh file made by another program as the geometry."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    mesh: str
    unit: str | None = None
    cell_data: str | None = None
    regions: dict[str, GroupNames] = Field(default_factory=dict)
    boundaries: dict[str, FacetSelector] = Field(default_factory=dict)
    interfaces: dict[str, FacetSelector] = Field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class MeshFile:
    """A checked mesh-file source: the file, the scale to metres and the group names."""

    spec: MeshFileSource
    path: Path
    scale: float

    def groups(self, kind: str, name: str) -> list[str]:
        """Physical group names that make region, boundary or interface ``name``.

        Empty for one that is selected by place.
        """
        given: dict[str, FacetSelector] = getattr(self.spec, kind)
        selector = given.get(name, [name])
        return selector if isinstance(selector, list) else []

    def places(self, kind: str) -> dict[str, PlaceSelector]:
        """Boundaries or interfaces that are selected by place."""
        given: dict[str, FacetSelector] = getattr(self.spec, kind)
        return {name: s for name, s in given.items() if not isinstance(s, list)}


def parse_mesh_source(
    model: SimulationModel, source: Mapping[str, Any], base_dir: Path
) -> MeshFile:
    """Check a mesh-file ``geometry.source`` against the model, without opening the file.

    Raises
    ------
    SimulationError
        If the source is malformed, the file is missing, of another kind or of a newer
        MSH format, the unit is not a length (or is missing, for a file that is not
        Gmsh's), a selector does not fit the space or a name is not declared.
    """
    try:
        spec = MeshFileSource.model_validate(source)
    except ValidationError as error:
        raise malformed(error, source) from error
    for what, selectors in (("boundaries", spec.boundaries), ("interfaces", spec.interfaces)):
        for name, selector in selectors.items():
            if not isinstance(selector, list):
                selector_limits(selector, model.geometry.space, (*SOURCE, what, name))
    path = Path(spec.mesh)
    if not path.is_absolute():
        path = base_dir / path
    suffix = path.suffix.lower()
    if suffix not in MESH_SUFFIXES:
        msg = f"geometry.source.mesh: {_expected(suffix)}"
        raise SimulationError(msg, (*SOURCE, "mesh"))
    if spec.cell_data is not None and suffix not in CELL_DATA_SUFFIXES:
        msg = "geometry.source.cell_data: it names a cell array of a .vtk, .vtu or .xdmf file only"
        raise SimulationError(msg, (*SOURCE, "cell_data"))
    if not path.is_file():
        msg = f"geometry.source.mesh: file not found: {path}"
        raise MissingFileError(msg, (*SOURCE, "mesh"))
    if suffix == ".msh":
        _check_format(path, (*SOURCE, "mesh"))
    if spec.unit is None and suffix != ".msh":
        msg = (
            f"geometry.source.unit is required for a {suffix} file, which does not say its "
            "length unit: for example unit: mm"
        )
        raise SimulationError(msg, SOURCE)
    scale = 1.0
    if spec.unit is not None:
        try:
            scale = quantity(f"1 {spec.unit}").require_dimension("m", name="unit").si_value
        except DomainError as error:
            msg = f"geometry.source.unit: {error}"
            raise SimulationError(msg, (*SOURCE, "unit")) from error
    for what, declared, given in (
        ("regions", model.geometry.region_names, spec.regions),
        ("boundaries", outer_boundary_names(model), spec.boundaries),
        ("interfaces", model.geometry.interface_names, spec.interfaces),
    ):
        check_declared(what, declared, given)
    return MeshFile(spec, path, scale)


def _check_format(path: Path, location: Location = ()) -> None:
    """Refuse a ``.msh`` of a format newer than Gmsh 4 reads, from its header (no Gmsh needed).

    The version is text in the binary files too. A file that does not start as a mesh is refused
    here: Gmsh would read it as a script of its own.
    """
    with path.open("rb") as file:
        start = file.read(4096)
    if start and not start.startswith(_STARTS):
        msg = f"{path.name} is not a Gmsh mesh file: it must start with $MeshFormat"
        raise SimulationError(msg, location)
    header = _FORMAT.search(start)
    if header is None or float(header[1]) <= _NEWEST_FORMAT:
        return
    msg = (
        f"{path.name} is in the MSH format {header[1].decode()}, which Gmsh 4 does not read; "
        f"save it again in the format {_NEWEST_FORMAT}, with Mesh.MshFileVersion = "
        f"{_NEWEST_FORMAT} in the Gmsh that wrote it"
    )
    raise SimulationError(msg, location)


def open_mesh(gmsh: Any, path: Path) -> None:
    """Open a Gmsh mesh, and nothing but the mesh.

    Gmsh also runs a file of options beside it (``part.msh.opt``), which may do anything a script
    of Gmsh does. With one there, a copy of the mesh is opened from a folder of its own.
    """
    _check_format(path)
    if not path.with_name(f"{path.name}.opt").exists():
        gmsh.open(str(path))
        return
    with tempfile.TemporaryDirectory(prefix="omphys-") as folder:
        gmsh.open(shutil.copyfile(path, Path(folder) / "mesh.msh").as_posix())


def _expected(suffix: str) -> str:
    """Say which mesh files are read, and what to do with one that is not."""
    known = ", ".join(MESH_SUFFIXES)
    return (
        f"expected a mesh file {known}, got {suffix!r}; save it in one of these from the "
        "program that made it"
    )


class GmshMeshFileReader:
    """Read a mesh file, map its physical groups to regions and boundaries, and distribute it."""

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        """Read the mesh described by ``source``.

        Raises
        ------
        SimulationError
            If the source is invalid, a group is missing, a cell has no region,
            the elements are not simplices of one order (first or second), a boundary group is not
            on the outer surface, or (2d_axisymmetric) the mesh reaches r < 0.
        """
        plan = self.plan(model, source, base_dir)
        meshed = mesh_plan(plan, model)
        if plan.scale != 1.0:
            meshed.handle.mesh.geometry.x[:] *= plan.scale
        _check_outer(meshed, meshed.boundary_tags)
        if model.geometry.space is Space.AXISYMMETRIC:
            _check_radius(meshed)
        return tag_interfaces(meshed, model, model_tags(model)[2], plan.selectors)

    def plan(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> GmshPlan:
        """Check ``source`` and return how to read the mesh and name its groups in Gmsh.

        The plan's ``build`` opens the file and replaces its physical groups by
        those of the regions, boundaries and restricted interfaces; the mesh is
        not generated again.

        Raises
        ------
        SimulationError
            If the source is invalid or a mesh setting is not supported yet;
            the plan's ``build`` raises it for the problems found in the file.
        """
        if source is None:  # pragma: no cover - GmshMesher dispatches on "mesh"
            msg = "geometry.source is required"
            raise SimulationError(msg)
        spec = parse_mesh_source(model, source, base_dir)
        check_mesh_settings(model)
        if model.mesh.refinements:
            msg = "mesh.refinements do not apply to a ready-made mesh, which is used as it is"
            raise SimulationError(msg, ("mesh", "refinements"))
        if model.mesh.level is not None:
            msg = "mesh.level does not apply to a ready-made mesh, which is used as it is"
            raise SimulationError(msg, ("mesh", "level"))
        dimension = model.geometry.space.dimension
        region_tags, boundary_tags, interface_tags = model_tags(model)
        restricted = {name: interface_tags[name] for name in spec.spec.interfaces}

        def build(gmsh: Any, generate: int) -> dict[str, Any]:
            extra = _load(gmsh, spec, dimension, model)
            order = _check_elements(gmsh, dimension, spec, model)
            report = _map(gmsh, spec, dimension, region_tags, boundary_tags, restricted, model)
            if "note" in extra and "note" in report:
                extra["note"] = f"{report['note']}; {extra['note']}"
            report.update(extra)
            if order == 1:
                return report
            cells = region_cells(gmsh, dimension, region_tags.values())
            refuse_folded(gmsh, dimension, cells, (*SOURCE, "mesh"), scale=spec.scale)
            return {**report, "geometric_order": order}

        selectors = {
            name: s if isinstance(s, list) else s.model_dump()
            for name, s in spec.spec.interfaces.items()
        }
        return GmshPlan(dimension, build, selectors, spec.scale, ready_made=True)


def _load(gmsh: Any, spec: MeshFile, dimension: int, model: SimulationModel) -> dict[str, Any]:
    """Open the file in Gmsh; return what the report says of a file that is not Gmsh's."""
    if spec.path.suffix.lower() == ".msh":
        try:
            open_mesh(gmsh, spec.path)
        except SimulationError:
            raise
        except Exception as error:  # Gmsh raises a bare Exception
            msg = f"cannot read {spec.path.name}: {error}"
            raise SimulationError(msg, (*SOURCE, "mesh")) from error
        return {}
    try:
        found = load_imported(gmsh, spec.path, dimension, spec.spec.cell_data)
    except MeshFileError as error:
        key = "cell_data" if spec.spec.cell_data and "cell array" in str(error) else "mesh"
        raise SimulationError(str(error), (*SOURCE, key)) from error
    for kind, dim, names in (
        ("regions", dimension, model.geometry.region_names),
        ("boundaries", dimension - 1, outer_boundary_names(model)),
        ("interfaces", dimension - 1, spec.spec.interfaces),
    ):
        there = _groups(gmsh, dim)
        for name in map(str, names):
            for group in spec.groups(kind, name):
                if group in found.unusable and group not in there:
                    why = found.unusable[group]
                    msg = f"{_SINGULAR[kind]} {name}: no group {group}: {why}"
                    raise SimulationError(msg, (*SOURCE, kind, name))
    twice = coincident_nodes(found)
    note = (
        f"{twice} node(s) are at the place of another one: the cells there are not connected; "
        "merge them in the program that made the mesh unless it is a crack"
    )
    data_files = [
        {"file": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
        for p in found.data_files
    ]
    return {
        "format": found.format,
        "nodes": len(found.points),
        "elements": len(found.elements),
        **({"data_files": data_files} if data_files else {}),
        **({"unusable": found.unusable} if found.unusable else {}),
        **({"skipped": found.skipped} if found.skipped else {}),
        **({"note": note} if twice else {}),
    }


def _check_elements(gmsh: Any, dimension: int, spec: MeshFile, model: SimulationModel) -> int:
    """Return the order of the cells, which must be simplices of the model's dimension.

    The file decides the order: second-order cells are read as they are, also
    without ``mesh.geometric_order: 2``, which no file of first-order cells meets.

    Raises
    ------
    SimulationError
        For other elements, or orders above 2 or mixed.
    """
    types = gmsh.model.mesh.getElementTypes(dimension)
    if not len(types):
        msg = f"{spec.path.name} has no elements of dimension {dimension}"
        raise SimulationError(msg, (*SOURCE, "mesh"))
    simplex = _SIMPLICES[dimension]
    orders: set[int] = set()
    for kind in types:
        name, _, order, *_ = gmsh.model.mesh.getElementProperties(kind)
        if order not in SUPPORTED_GEOMETRIC_ORDERS or not str(name).startswith(simplex):
            msg = (
                f"{spec.path.name} has {name} elements; only first- and second-order "
                f"{simplex.lower()}s are supported for now"
            )
            raise SimulationError(msg, (*SOURCE, "mesh"))
        orders.add(int(order))
    if len(orders) > 1:
        msg = f"{spec.path.name} mixes first- and second-order {simplex.lower()}s; use one order"
        raise SimulationError(msg, (*SOURCE, "mesh"))
    found = orders.pop()
    if found < model.mesh.geometric_order:
        msg = (
            f"{spec.path.name} has first-order (straight) cells, and a ready-made mesh is used "
            "as it is: write it with second-order cells or leave geometric_order out"
        )
        raise SimulationError(msg, GEOMETRIC_ORDER)
    return found


def _elements(gmsh: Any, dim: int, tag: int) -> int:
    """Count the mesh elements on one entity."""
    _, tags, _ = gmsh.model.mesh.getElements(dim, tag)
    return sum(len(t) for t in tags)


def _groups(gmsh: Any, dim: int) -> dict[str, list[int]]:
    """Physical groups of one dimension: name (or ``#tag``) to their entities."""
    groups: dict[str, list[int]] = {}
    for _, tag in gmsh.model.getPhysicalGroups(dim):
        name = gmsh.model.getPhysicalName(dim, tag) or f"#{tag}"
        entities = gmsh.model.getEntitiesForPhysicalGroup(dim, tag)
        groups.setdefault(name, []).extend(int(e) for e in entities)
    return groups


_SINGULAR = {"regions": "region", "boundaries": "boundary", "interfaces": "interface"}


def _map(
    gmsh: Any,
    spec: MeshFile,
    dimension: int,
    region_tags: Mapping[str, int],
    boundary_tags: Mapping[str, int],
    interface_tags: Mapping[str, int],
    model: SimulationModel,
) -> dict[str, Any]:
    """Replace the file's physical groups with the model's; return the mapping report.

    ``interface_tags`` has the restricted interfaces only: their groups mark
    the facets they may take (the rest is found on the mesh).

    Raises
    ------
    SimulationError
        If a group is missing, an entity is in two regions or boundaries, a cell has no
        region, or a selector by place takes nothing or what it may not.
    """
    report: dict[str, Any] = {
        "source": "mesh",
        "file": str(spec.path),
        "sha256": hashlib.sha256(spec.path.read_bytes()).hexdigest(),
        "unit": spec.spec.unit or "m",
    }
    if model.mesh.max_size is not None or model.mesh.min_size is not None:
        report["note"] = "mesh.max_size and mesh.min_size do not apply to a mesh file"
    chosen: dict[str, dict[str, list[int]]] = {"regions": {}, "boundaries": {}, "interfaces": {}}
    for kind, dim, tags, what in (
        ("regions", dimension, region_tags, "cells"),
        ("boundaries", dimension - 1, boundary_tags, "facets"),
        ("interfaces", dimension - 1, interface_tags, "facets"),
    ):
        groups = _groups(gmsh, dim)
        owner: dict[int, str] = {}
        entries: dict[str, Any] = {}
        by_place = spec.places(kind) if kind != "regions" else {}
        for name in tags:
            if name in by_place:
                if name in groups:
                    msg = (
                        f"{_SINGULAR[kind]} {name}: {spec.path.name} has a group with this name "
                        "too; take the selector out to use the group, or change the name"
                    )
                    raise SimulationError(msg, (*SOURCE, kind, name))
                entries[name] = {}  # filled below, once the regions are known
                continue
            wanted = spec.groups(kind, name)
            missing = [g for g in wanted if g not in groups]
            if missing:
                available = ", ".join(sorted(groups)) or "(none)"
                msg = (
                    f"{_SINGULAR[kind]} {name}: no physical group "
                    f"{', '.join(missing)} of dimension {dim} in {spec.path.name}; "
                    f"groups: {available}"
                )
                raise SimulationError(msg, (*SOURCE, kind, name))
            entities = sorted({e for g in wanted for e in groups[g]})
            for entity in entities:
                if entity in owner and owner[entity] != name:
                    msg = (
                        f"mesh entity ({dim}, {entity}) is in both {kind} "
                        f"{owner[entity]} and {name}"
                    )
                    raise SimulationError(msg, (*SOURCE, kind, name))
                owner[entity] = name
            chosen[kind][name] = entities
            entries[name] = {
                "groups": wanted,
                what: sum(_elements(gmsh, dim, e) for e in entities),
            }
        report[kind] = entries
        if kind == "regions":
            meshed = [t for _, t in gmsh.model.getEntities(dim) if _elements(gmsh, dim, t)]
            orphans = [t for t in meshed if t not in owner]
            if orphans:
                cells = sum(_elements(gmsh, dim, t) for t in orphans)
                msg = (
                    f"{cells} cell(s) of {spec.path.name} belong to no region; "
                    "put them in a physical group of a region"
                )
                raise SimulationError(msg, (*SOURCE, "regions"))
    boundary_of = {e: n for n, entities in chosen["boundaries"].items() for e in entities}
    for name, entities in chosen["interfaces"].items():
        shared = sorted(set(entities) & set(boundary_of))
        if shared:
            msg = (
                f"mesh entity ({dimension - 1}, {shared[0]}) is in both boundary "
                f"{boundary_of[shared[0]]} and interface {name}"
            )
            raise SimulationError(msg, (*SOURCE, "interfaces", name))
    if spec.places("boundaries") or spec.places("interfaces"):
        _select(gmsh, spec, dimension, chosen, report, model)
    for kind in ("boundaries", "interfaces"):
        for name, entry in report[kind].items():
            entry.update(measure(gmsh, dimension, chosen[kind][name], spec.scale))
    for group in gmsh.model.getPhysicalGroups():  # Gmsh would keep the names for the new tags
        gmsh.model.removePhysicalName(gmsh.model.getPhysicalName(*group))
    gmsh.model.removePhysicalGroups()
    for name, tag in region_tags.items():
        gmsh.model.addPhysicalGroup(dimension, chosen["regions"][name], tag, name=name)
    for kind, tags in (("boundaries", boundary_tags), ("interfaces", interface_tags)):
        for name, tag in tags.items():
            gmsh.model.addPhysicalGroup(dimension - 1, chosen[kind][name], tag, name=name)
    return report


def _select(
    gmsh: Any,
    spec: MeshFile,
    dimension: int,
    chosen: dict[str, dict[str, list[int]]],
    report: dict[str, Any],
    model: SimulationModel,
) -> None:
    """Put the facets of each selector by place in an entity; add it to ``chosen`` and the report.

    Raises
    ------
    SimulationError
        If a selector takes no facet that it may, or a facet would have two names.
    """
    import numpy as np

    space = model.geometry.space
    facets = mesh_facets(gmsh, dimension, list(chosen["regions"].values()), spec.scale)
    number = {name: i for i, name in enumerate(chosen["regions"], start=1)}
    owner = {
        key: f"{_SINGULAR[kind]} {name}"
        for kind in ("boundaries", "interfaces")
        for name, entities in chosen[kind].items()
        for entity in entities
        for key in facet_keys(gmsh, dimension, entity)
    }
    notes = [report["note"]] if "note" in report else []
    unselected = facets.outer.copy()
    for kind in ("boundaries", "interfaces"):
        for name, selector in spec.places(kind).items():
            where = (*SOURCE, kind, name)
            what = f"{_SINGULAR[kind]} {name}"
            limits = selector_limits(selector, space, where)
            inside = facets.inside(limits)
            entry: dict[str, Any] = {"selector": selector.model_dump()}
            if kind == "boundaries":
                taken = inside & facets.outer
                shared = inside & facets.between
                count = int(np.count_nonzero(shared))
                if count and (flat_axis(limits) is not None or not taken.any()):
                    low, high = facets.regions[np.flatnonzero(shared)[0]]
                    pair = [str(r) for r, i in number.items() if i in (low, high)]
                    msg = (
                        f"{what} takes {count} facet(s) between two regions, such as "
                        f"{' and '.join(pair)}; boundaries are outer facets: declare those "
                        "between two regions under geometry.interfaces, or select only the outer "
                        "ones with a box"
                    )
                    raise SimulationError(msg, where)
                if count:
                    entry["between_regions_left_out"] = count
                sought = "outer facet"
            else:
                sides = [str(s) for s in model.geometry.boundary(name).sides or ()]
                pair_of = sorted(number[s] for s in sides)
                taken = inside & (facets.regions == pair_of).all(axis=1)
                sought = f"facet between {' and '.join(sides)}"
            if not taken.any():
                msg = (
                    f"{what}: no {sought} matches {selector.model_dump()!r} (within "
                    f"{TOLERANCE * facets.diagonal:.3g} m); {span(facets, space.coordinates)}"
                )
                raise SimulationError(msg, where)
            rows = np.flatnonzero(taken)
            _claim(owner, facets, rows, what, where)
            unselected &= ~taken
            if kind == "boundaries" and (close := facets.nearly(limits, taken)):
                notes.append(
                    f"{what}: {close} more outer facet(s) lie along its plane, up to "
                    f"{NEARLY * facets.diagonal:.3g} m from it, and were not taken; to take them, "
                    "use a box with some depth"
                )
            chosen[kind][name] = [add_facets(gmsh, dimension, facets.nodes[rows])]
            report[kind][name] = {**entry, "facets": len(rows)}
    named = [key in owner for key in map(tuple, facets.keys[unselected].tolist())]
    report["unselected_outer_facets"] = len(named) - sum(named)
    if notes:
        report["note"] = "; ".join(notes)


def _claim(
    owner: dict[tuple[int, ...], str], facets: Facets, rows: Any, name: str, where: Location
) -> None:
    """Give facets to a name; raise a :class:`SimulationError` if another one has some of them."""
    keys = [tuple(key) for key in facets.keys[rows].tolist()]
    twice = [i for i, key in enumerate(keys) if key in owner]
    if twice:
        place = facets.vertices[rows[twice[0]]].mean(axis=0)
        others = ", ".join(dict.fromkeys(owner[keys[i]] for i in twice))
        msg = (
            f"{len(twice)} facet(s) are in both {others} and {name}, the first near "
            f"({', '.join(f'{c:.4g}' for c in place)}) m; their selections must not overlap"
        )
        raise SimulationError(msg, where)
    owner.update(dict.fromkeys(keys, name))


def _check_outer(meshed: MeshedGeometry, boundary_tags: Mapping[str, int]) -> None:
    """Raise if a boundary has facets between two cells (conditions are on outer facets)."""
    import numpy as np
    from dolfinx.mesh import exterior_facet_indices
    from mpi4py import MPI

    data = meshed.handle
    topology = data.mesh.topology
    dim = topology.dim
    topology.create_connectivity(dim - 1, dim)
    outer = exterior_facet_indices(topology)
    owned = topology.index_map(dim - 1).size_local
    for name, tag in boundary_tags.items():
        facets = data.facet_tags.find(tag)
        facets = facets[facets < owned]
        inner = int(np.count_nonzero(~np.isin(facets, outer)))
        inner = data.mesh.comm.allreduce(inner, op=MPI.SUM)
        if inner:
            msg = (
                f"boundary {name} has {inner} facet(s) between two cells; boundaries are "
                "on the outer surface: declare facets between two regions under "
                "geometry.interfaces"
            )
            raise SimulationError(msg, (*SOURCE, "boundaries", name))


def _check_radius(meshed: MeshedGeometry) -> None:
    """Raise if a 2d_axisymmetric mesh reaches r < 0 (x is the radius)."""
    from mpi4py import MPI

    mesh = meshed.handle.mesh
    x = mesh.geometry.x
    low = float(x[:, 0].min()) if len(x) else 0.0
    low = mesh.comm.allreduce(low, op=MPI.MIN)
    span = float(abs(x[:, 0]).max()) if len(x) else 0.0
    span = mesh.comm.allreduce(span, op=MPI.MAX)
    if low < -1e-9 * max(span, 1.0):
        msg = (
            "a 2d_axisymmetric mesh must lie at r >= 0 (x is the radius); "
            f"it reaches r = {low:g} m"
        )
        raise SimulationError(msg, (*SOURCE, "mesh"))


@dataclass(frozen=True, slots=True)
class MeshGroup:
    """A named group of a mesh file, as listed by ``omphys cad``.

    Parameters
    ----------
    dim : int
        Dimension of the group (3 volumes, 2 surfaces, 1 curves, 0 points).
    tag : int
        Physical tag in the file.
    name : str
        Physical name (empty if the group has none).
    elements : int
        Number of mesh elements in the group.
    """

    dim: int
    tag: int
    name: str
    elements: int


def mesh_groups(path: Path, cell_data: str | None = None) -> tuple[MeshGroup, ...]:
    """List the named groups of a mesh file, highest dimension first.

    ``cell_data`` names the cell array that numbers the groups of a VTK or XDMF file.

    Raises
    ------
    SimulationError
        If the file is not a mesh file that is read, is missing or of a newer MSH format, or
        Gmsh is missing.
    """
    suffix = path.suffix.lower()
    if suffix not in MESH_SUFFIXES:
        raise SimulationError(_expected(suffix))
    if not path.is_file():
        msg = f"file not found: {path}"
        raise SimulationError(msg)
    if suffix == ".msh":
        _check_format(path)
    try:
        import gmsh
    except (ImportError, OSError) as error:  # OSError: the wheel misses a system library
        raise engine_missing(error) from error
    start_gmsh(gmsh)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        if suffix == ".msh":
            open_mesh(gmsh, path)
        else:
            try:
                load_imported(gmsh, path, cell_data=cell_data)
            except MeshFileError as error:
                raise SimulationError(str(error)) from error
        groups = []
        for dim, tag in sorted(gmsh.model.getPhysicalGroups(), key=lambda g: (-g[0], g[1])):
            entities = gmsh.model.getEntitiesForPhysicalGroup(dim, tag)
            elements = sum(_elements(gmsh, dim, int(e)) for e in entities)
            groups.append(MeshGroup(dim, tag, gmsh.model.getPhysicalName(dim, tag), elements))
        return tuple(groups)
    finally:
        gmsh.finalize()
