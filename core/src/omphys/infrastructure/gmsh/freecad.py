"""``GeometryMesher`` adapter for FreeCAD documents (``.FCStd``), read from the file (ADR 0067).

::

    geometry:
      space: 3d
      regions: [plate, foam]
      boundaries: [heated, cooled]
      source:
        freecad: part.FCStd               # relative to the model; lengths are in mm
        regions:                          # labels of solids, bodies or groups;
          plate: Plate                    #   by default the region's name
          foam: [Foam, Cover]
        boundaries:
          heated: Heated                  # label of a SubShapeBinder; by default the
          cooled: {plane: {x: 40 mm}}     #   boundary's name; or a selector of CAD files
        cells: {hole_radius: $radius}     # values for cells of its Spreadsheets, by alias

:mod:`omphys.infrastructure.freecad.document` reads the document. Here Gmsh imports the shapes
that the model uses and puts them in place. The faces of the binders are fragmented together
with the solids, and Gmsh says which faces of the solids they became. From there on the path is
that of the CAD files (:mod:`~omphys.infrastructure.gmsh.cad`).

If ``cells`` has a value that is not the one in the file, FreeCAD recomputes a copy first
(:mod:`omphys.infrastructure.freecad.recompute`), on rank 0 only, and that copy is read.
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from omphys.application.dto.convert import quantity
from omphys.application.dto.selectors import (
    BoxSelector,
    PlaneSelector,
    check_selector,
)
from omphys.application.ports.documents import Location, dotted
from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.domain.shared import DomainError, Quantity
from omphys.infrastructure.freecad.cells import Cell, check_dimension, is_same, shown
from omphys.infrastructure.freecad.document import (
    SUFFIX,
    FreeCadDocument,
    FreeCadError,
    Shape,
    read_document,
)
from omphys.infrastructure.freecad.recompute import Change, recompute
from omphys.infrastructure.gmsh.cad import (
    CadFile,
    CadSource,
    Named,
    Selector,
    describe,
    fragment_entities,
    map_entities,
    map_interfaces,
)
from omphys.infrastructure.gmsh.common import (
    GmshPlan,
    apply_mesh_settings,
    check_mesh_settings,
    mesh_plan,
    model_tags,
    outer_boundary_names,
    tag_interfaces,
)
from omphys.infrastructure.gmsh.locations import SOURCE, check_declared, located, malformed

MILLIMETRE = 1e-3
"""Metres in the unit of length of FreeCAD's shapes."""

FILE: Location = (*SOURCE, "freecad")
"""Key path of the document."""

CELLS: Location = (*SOURCE, "cells")
"""Key path of the values of cells."""

Labels = str | Annotated[list[str], Field(min_length=1)]


class FreeCadSource(BaseModel):
    """Shape of ``geometry.source`` for a FreeCAD document."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    freecad: str
    regions: dict[str, Labels] = Field(default_factory=dict)
    boundaries: dict[str, BoxSelector | PlaneSelector | Labels] = Field(default_factory=dict)
    interfaces: dict[str, BoxSelector | PlaneSelector | Labels] = Field(default_factory=dict)
    cells: dict[str, str | float] = Field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class FreeCadFile:
    """A checked FreeCAD source.

    Parameters
    ----------
    cad : CadFile
        The same source in the terms of the CAD files.
    document : FreeCadDocument
        The document.
    solids : Mapping of str to tuple of Shape
        Solids of each label that a region uses.
    faces : Mapping of str to Shape
        Faces of each binder that a boundary or an interface uses.
    places : Mapping of str to Location
        Where the model file uses each binder.
    cells : Mapping of str to tuple of Cell and Quantity
        The cells that the model sets, by the key it uses, and their values.
    program : str, optional
        Version of the FreeCAD that recomputed the document; empty if none did.
    """

    cad: CadFile
    document: FreeCadDocument
    solids: Mapping[str, tuple[Shape, ...]]
    faces: Mapping[str, Shape]
    places: Mapping[str, Location]
    cells: Mapping[str, tuple[Cell, Quantity]]
    program: str = ""

    @property
    def changes(self) -> tuple[Change, ...]:
        """The cells whose value is not the one in the file; FreeCAD is needed for them."""
        return tuple(
            Change(cell, value)
            for cell, value in self.cells.values()
            if not is_same(cell.value, value)
        )


def _names(selector: Selector) -> list[str]:
    """Labels of a selector; none if it is geometric."""
    if isinstance(selector, str):
        return [selector]
    return selector if isinstance(selector, list) else []


def parse_freecad_source(
    model: SimulationModel, source: Mapping[str, Any], base_dir: Path
) -> FreeCadFile:
    """Check a FreeCAD ``geometry.source`` against the model and the document, without Gmsh.

    Raises
    ------
    SimulationError
        If the source is malformed, the space is not 3D, the document cannot be read, a label
        is not one that can be used, a solid is in two regions, or a cell cannot be set.
    """
    try:
        spec = FreeCadSource.model_validate(source)
    except ValidationError as error:
        raise malformed(error, source) from error
    space = model.geometry.space
    if space is not Space.SOLID:
        msg = (
            f"a FreeCAD document is read in space 3d only, not {space.value}, for now; "
            "for a section, export its faces to STEP and use cad"
        )
        raise SimulationError(msg, ("geometry", "space"))
    geometry = model.geometry
    outer = outer_boundary_names(model)
    check_declared("regions", geometry.region_names, spec.regions)
    check_declared("boundaries", outer, spec.boundaries)
    check_declared("interfaces", geometry.interface_names, spec.interfaces)
    regions: dict[str, Any] = {
        str(n): spec.regions.get(str(n), str(n)) for n in geometry.region_names
    }
    boundaries: dict[str, Any] = {name: spec.boundaries.get(name, name) for name in outer}
    for what, selectors in (("boundaries", boundaries), ("interfaces", spec.interfaces)):
        for name, selector in selectors.items():
            check_selector(selector, space, (*SOURCE, what, name))

    path = Path(spec.freecad)
    if not path.is_absolute():
        path = base_dir / path
    if path.suffix.lower() != SUFFIX:
        msg = f"{dotted(FILE)}: expected a FreeCAD document (.FCStd), got {path.name}"
        raise SimulationError(msg, FILE)
    if not path.is_file():
        msg = f"{dotted(FILE)}: file not found: {path}"
        raise SimulationError(msg, FILE)
    try:
        document = read_document(path)
    except FreeCadError as error:
        raise SimulationError(str(error), FILE) from error

    solids, faces, places = _shapes(document, regions, boundaries, spec.interfaces)
    cells = _cells(document, spec.cells, solids)
    cad = CadFile(
        CadSource(
            cad=str(path), regions=regions, boundaries=boundaries, interfaces=dict(spec.interfaces)
        ),
        path,
        "freecad",
        MILLIMETRE,
        space,
    )
    return FreeCadFile(cad, document, solids, faces, places, cells)


def _shapes(
    document: FreeCadDocument,
    regions: Mapping[str, Selector],
    boundaries: Mapping[str, Selector],
    interfaces: Mapping[str, Selector],
) -> tuple[dict[str, tuple[Shape, ...]], dict[str, Shape], dict[str, Location]]:
    """Solids and faces of each label that the model uses, and where it uses the faces."""
    solids = _solids(document, regions)
    faces: dict[str, Shape] = {}
    places: dict[str, Location] = {}
    for what, selectors in (("boundaries", boundaries), ("interfaces", interfaces)):
        for name, selector in selectors.items():
            where: Location = (*SOURCE, what, name)
            for label in _names(selector):
                try:
                    faces[label] = document.faces(label)
                except FreeCadError as error:
                    raise SimulationError(str(error), where) from error
                places.setdefault(label, where)
    return solids, faces, places


def _cells(
    document: FreeCadDocument,
    given: Mapping[str, str | float],
    solids: Mapping[str, tuple[Shape, ...]],
) -> dict[str, tuple[Cell, Quantity]]:
    """Cells that the model sets, by key, with their values; each must move something used."""
    cells: dict[str, tuple[Cell, Quantity]] = {}
    used = [shape.name for shapes in solids.values() for shape in shapes]
    for key, raw in given.items():
        where: Location = (*CELLS, key)
        try:
            cell, value = document.cell(key), quantity(raw)
            check_dimension(cell, value)
        except (FreeCadError, DomainError) as error:
            raise SimulationError(str(error), where) from error
        for other, (known, _) in cells.items():
            if known == cell:
                raise SimulationError(f"{other} and {key} are the same cell", where)
        if not any(document.is_driven_by(name, cell.sheet) for name in used):
            msg = (
                f"no solid of the model depends on the Spreadsheet {cell.label}, so the cell "
                f"{cell.alias} would change nothing; use the cell in an expression of the part"
            )
            raise SimulationError(msg, where)
        cells[key] = (cell, value)
        if not is_same(cell.value, value):  # FreeCAD will open the document
            try:
                document.check_alone()
            except FreeCadError as error:
                raise SimulationError(str(error), where) from error
    return cells


def changes_cells(file: FreeCadFile, values: Mapping[str, str | float]) -> bool:
    """Whether other values of the same cells are not those of the document."""
    return any(not is_same(file.cells[key][0].value, quantity(v)) for key, v in values.items())


def recomputed(file: FreeCadFile) -> FreeCadFile:
    """Return the source with its document recomputed by FreeCAD, if a cell has another value.

    The labels are looked up again in the new document, with the same checks: an object that
    could not be computed, or a binder that lost its face, is an error here.

    Raises
    ------
    SimulationError
        If FreeCAD is missing or fails, or the new document cannot give what the model uses.
    """
    changes = file.changes
    if not changes:
        return file
    spec = file.cad.spec
    try:
        result = recompute(file.document, changes)
    except FreeCadError as error:
        raise SimulationError(str(error), CELLS) from error
    document = result.document
    try:
        solids, faces, places = _shapes(document, spec.regions, spec.boundaries, spec.interfaces)
        shapes = [*(shape for group in solids.values() for shape in group), *faces.values()]
        document.check_recomputed([shape.name for shape in shapes], result.lifeless)
    except (FreeCadError, SimulationError) as error:
        values = ", ".join(str(change) for change in changes)
        where = error.location if isinstance(error, SimulationError) else CELLS
        raise SimulationError(f"with {values}: {error}", where) from error
    return replace(
        file,
        document=document,
        solids=solids,
        faces=faces,
        places=places,
        program=result.program,
    )


def _solids(
    document: FreeCadDocument, regions: Mapping[str, Selector]
) -> dict[str, tuple[Shape, ...]]:
    """Solids of each label used; an object may be in one region only."""
    solids: dict[str, tuple[Shape, ...]] = {}
    owner: dict[str, str] = {}
    for region, selector in regions.items():
        where: Location = (*SOURCE, "regions", region)
        for label in _names(selector):
            try:
                solids[label] = document.solids(label)
            except FreeCadError as error:
                raise SimulationError(str(error), where) from error
            for shape in solids[label]:
                if owner.setdefault(shape.name, region) != region:
                    msg = f"{shape.label} is in both regions {owner[shape.name]} and {region}"
                    raise SimulationError(msg, where)
    return solids


class GmshFreeCadMesher:
    """Import the shapes of a FreeCAD document and map them to regions and boundaries."""

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        """Build and mesh the geometry of the document described by ``source``.

        Raises
        ------
        SimulationError
            If the source or the document is refused, a binder is not on the solids, two
            solids overlap, or a boundary overlaps another.
        """
        plan = self.plan(model, source, base_dir)
        meshed = mesh_plan(plan, model)
        return tag_interfaces(meshed, model, model_tags(model)[2], plan.selectors)

    def plan(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> GmshPlan:
        """Check ``source`` and the document, and return how to build the geometry in Gmsh.

        Raises
        ------
        SimulationError
            As :func:`parse_freecad_source`; the plan's ``build`` raises it for the problems
            found in the shapes.
        """
        file = parse_freecad_source(model, source or {}, base_dir)
        check_mesh_settings(model)
        region_tags, boundary_tags, interface_tags = model_tags(model)

        def build(gmsh: Any, generate: int) -> dict[str, Any]:
            ready = recomputed(file)  # here, so on rank 0 only
            gmsh.model.add(str(model.name))
            with located(FILE):  # what is wrong is in the document
                entities, named = _import(gmsh, ready)
            report = map_entities(gmsh, file.cad, entities, region_tags, boundary_tags, named)
            map_interfaces(gmsh, file.cad, model, region_tags, interface_tags, named)
            report.update(_origin(file, ready))
            report.update(apply_mesh_settings(gmsh, model))
            gmsh.model.mesh.generate(generate)
            return report

        selectors = {name: describe(s) for name, s in file.cad.spec.interfaces.items()}
        return GmshPlan(file.cad.dim, build, selectors)


def _origin(file: FreeCadFile, ready: FreeCadFile) -> dict[str, Any]:
    """Return what the report says of the document: its FreeCAD, cells and solids left out."""
    used = [shape.name for shapes in ready.solids.values() for shape in shapes]
    origin: dict[str, Any] = {
        "format": "freecad",
        "freecad_version": file.document.program,
        "solids_not_used": list(ready.document.not_used(used)),
    }
    if file.cells:
        origin["cells"] = {
            key: {"value": shown(value), "in_file": shown(cell.value)}
            for key, (cell, value) in file.cells.items()
        }
    if ready.program:
        origin["recomputed_with"] = ready.program
    return origin


def _import(gmsh: Any, file: FreeCadFile) -> tuple[dict[int, str], Named]:
    """Import the shapes in metres, put them in place and fragment them.

    Returns
    -------
    tuple
        Label of each solid, by tag, and the tags of each label that the model uses.

    Raises
    ------
    SimulationError
        If a shape cannot be read, has not what its label says, two solids overlap, or a
        binder's face is not on the solids.
    """
    shapes = {shape.name: shape for group in file.solids.values() for shape in group}
    tags: dict[str, list[int]] = {}
    side_tags: dict[str, list[int]] = {}
    with (
        _scaled(gmsh, file.cad.scale),
        tempfile.TemporaryDirectory(prefix="omphys-freecad-") as folder,
    ):
        for name, shape in shapes.items():
            tags[name] = _import_shape(gmsh, file, shape, 3, Path(folder))
        for label, shape in file.faces.items():
            side_tags[label] = _import_shape(gmsh, file, shape, 2, Path(folder))
            if len(side_tags[label]) != shape.faces:
                msg = (
                    f"the binder {label} refers to {shape.faces} face(s) and its shape has "
                    f"{len(side_tags[label])}; recompute the document in FreeCAD and save it"
                )
                raise SimulationError(msg, file.places[label])
    gmsh.model.occ.synchronize()
    owner = {str(tag): shapes[name] for name, group in tags.items() for tag in group}
    flat = [tag for group in side_tags.values() for tag in group]
    pieces, became = fragment_entities(
        gmsh, 3, {int(tag): tag for tag in owner}, flat, lambda tag: owner[tag].label
    )
    faces = dict(zip(flat, became, strict=True))
    sides = {
        label: {piece for tag in group for piece in faces[tag]}
        for label, group in side_tags.items()
    }
    bounding = _bounding(gmsh, pieces)
    for label, group in sides.items():
        if not group <= bounding:
            msg = (
                f"the binder {label} has a face that is not on the solids of the model; "
                "refer it to a face of an object that a region uses"
            )
            raise SimulationError(msg, file.places[label])
    solids = {
        label: {t for t, tag in pieces.items() if owner[tag].name in {s.name for s in group}}
        for label, group in file.solids.items()
    }
    return {t: owner[tag].label for t, tag in pieces.items()}, Named(solids, sides)


@contextmanager
def _scaled(gmsh: Any, scale: float) -> Iterator[None]:
    """Import shapes at a scale, and only here: Gmsh keeps its options after it is finalized.

    The import applies a similarity, which keeps planes and cylinders what they are. Scaling
    the solids afterwards makes splines of them, and their volume then has an error of 1e-4.
    """
    gmsh.option.setNumber("Geometry.OCCScaling", scale)
    try:
        yield
    finally:
        gmsh.option.setNumber("Geometry.OCCScaling", 1.0)


def _import_shape(gmsh: Any, file: FreeCadFile, shape: Shape, dim: int, folder: Path) -> list[int]:
    """Import one shape and put it in place; return its tags."""
    occ = gmsh.model.occ
    copy = folder / "shape.brep"  # a name of ours, never one of the document
    try:
        copy.write_bytes(file.document.read_shape(shape))
        found = occ.importShapes(str(copy), highestDimOnly=True)
    except FreeCadError as error:
        raise SimulationError(str(error)) from error
    except Exception as error:  # Gmsh raises a bare Exception
        msg = f"cannot read the shape of {shape.label} in {file.cad.path.name}: {error}"
        raise SimulationError(msg) from error
    if not found or any(d != dim for d, _ in found):
        what = "a solid" if dim == 3 else "faces only"
        msg = f"the shape of {shape.label} in {file.cad.path.name} is not {what}"
        raise SimulationError(msg)
    for placement in shape.placements:
        if placement.angle:
            occ.rotate(found, 0, 0, 0, *placement.axis, placement.angle)
        occ.translate(found, *(x * file.cad.scale for x in placement.translation))
    return [int(tag) for _, tag in found]


def _bounding(gmsh: Any, solids: Mapping[int, str]) -> set[int]:
    """Faces on the boundary of a solid as it was: not loose, nor inside it, nor cutting it.

    ``solids`` has the solid that each piece comes from: only a face of a binder divides one.
    """
    around: dict[int, list[str]] = {}
    for tag, solid in solids.items():
        for _, face in gmsh.model.getBoundary([(3, tag)], oriented=False):
            around.setdefault(int(face), []).append(solid)
    return {face for face, sides in around.items() if len(sides) == len(set(sides))}
