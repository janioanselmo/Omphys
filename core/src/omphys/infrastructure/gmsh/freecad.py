"""``GeometryMesher`` adapter for FreeCAD documents (``.FCStd``), read without FreeCAD (ADR 0067).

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

:mod:`omphys.infrastructure.freecad.document` reads the document. Here Gmsh imports the shapes
that the model uses and puts them in place. The faces of the binders are fragmented together
with the solids, and Gmsh says which faces of the solids they became. From there on the path is
that of the CAD files (:mod:`~omphys.infrastructure.gmsh.cad`).
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from omphys.application.dto.selectors import (
    BoxSelector,
    PlaneSelector,
    check_selector,
)
from omphys.application.ports.documents import Location, dotted
from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.infrastructure.freecad.document import (
    SUFFIX,
    FreeCadDocument,
    FreeCadError,
    Shape,
    read_document,
)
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

Labels = str | Annotated[list[str], Field(min_length=1)]


class FreeCadSource(BaseModel):
    """Shape of ``geometry.source`` for a FreeCAD document."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    freecad: str
    regions: dict[str, Labels] = Field(default_factory=dict)
    boundaries: dict[str, BoxSelector | PlaneSelector | Labels] = Field(default_factory=dict)
    interfaces: dict[str, BoxSelector | PlaneSelector | Labels] = Field(default_factory=dict)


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
    """

    cad: CadFile
    document: FreeCadDocument
    solids: Mapping[str, tuple[Shape, ...]]
    faces: Mapping[str, Shape]
    places: Mapping[str, Location]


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
        is not one that can be used, or a solid is in two regions.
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

    solids = _solids(document, regions)
    faces: dict[str, Shape] = {}
    places: dict[str, Location] = {}
    for what, selectors in (("boundaries", boundaries), ("interfaces", spec.interfaces)):
        for name, selector in selectors.items():
            where: Location = (*SOURCE, what, name)
            for label in _names(selector):
                try:
                    faces[label] = document.faces(label)
                except FreeCadError as error:
                    raise SimulationError(str(error), where) from error
                places.setdefault(label, where)
    cad = CadFile(
        CadSource(
            cad=str(path), regions=regions, boundaries=boundaries, interfaces=dict(spec.interfaces)
        ),
        path,
        "freecad",
        MILLIMETRE,
        space,
    )
    return FreeCadFile(cad, document, solids, faces, places)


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
            gmsh.model.add(str(model.name))
            with located(FILE):  # what is wrong is in the document
                entities, named = _import(gmsh, file)
            report = map_entities(gmsh, file.cad, entities, region_tags, boundary_tags, named)
            map_interfaces(gmsh, file.cad, model, region_tags, interface_tags, named)
            report.update(_origin(file))
            report.update(apply_mesh_settings(gmsh, model))
            gmsh.model.mesh.generate(generate)
            return report

        selectors = {name: describe(s) for name, s in file.cad.spec.interfaces.items()}
        return GmshPlan(file.cad.dim, build, selectors)


def _origin(file: FreeCadFile) -> dict[str, Any]:
    """Return what the report says of the document: its FreeCAD and the solids left out."""
    used = [shape.name for shapes in file.solids.values() for shape in shapes]
    return {
        "format": "freecad",
        "freecad_version": file.document.program,
        "solids_not_used": list(file.document.not_used(used)),
    }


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
