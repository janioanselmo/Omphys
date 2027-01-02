"""The geometry in the GUI: preview with the solver's names, picks and selectors (ADR 0036 §6).

The preview is ``api.preview`` run in a separate Python process
(:mod:`omphys_gui.model.preview_job`): Gmsh installs a signal handler when it starts, which
Python allows only in the main thread, and a process of its own also keeps Gmsh's global
state and any crash of it out of the GUI. The process writes JSON; :class:`Preview` reads it.

A pick is a cell of the preview: :meth:`Preview.pick` gives its CAD face (``entity``) and its
names (region, boundary, interface). An unnamed CAD face gets a proposed selector
(:func:`propose_selector`): a ``plane`` (3D) or ``line`` (2D) through a flat face, else a
``box`` around it, checked against the CAD inventory (``api.cad_entities``) with the rule the
mesher applies, so that it takes exactly the picked face and nothing else. An unnamed side of
a box, rectangle or interval gets its side name (:func:`propose_side`).

No Qt, PyVista or VTK here (import-linter): a notebook or web front can reuse it.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Collection, Iterable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass, field, replace
from math import inf
from pathlib import Path
from typing import Any

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.language import current, later, tr
from omphys_gui.model.titles import choice_text

NO_TAG = 0
"""Tag of a cell that has no region, boundary or interface (as ``omphys.api.preview``)."""

PREVIEW_TIMEOUT_S = 300.0
"""Seconds after which a preview is given up (a large CAD file)."""

PICK_KINDS = ("regions", "boundaries", "interfaces")
"""The names a pick can fill (``x-omphys-picks`` of a field)."""

CAD_SUFFIXES = (".step", ".stp", ".iges", ".igs", ".brep")
STL_SUFFIX = ".stl"
FREECAD_SUFFIX = ".fcstd"
MESH_SUFFIX = ".msh"
IMPORTED_MESH_SUFFIXES = (".inp", ".bdf", ".nas", ".vtk", ".vtu", ".xdmf")
"""Meshes of other programs (ADR 0060): none says its length unit."""

IMPORT_FILTER = later(
    "Geometry files (*.step *.stp *.iges *.igs *.brep *.FCStd *.fcstd *.stl *.msh "
    "*.inp *.bdf *.nas *.vtk *.vtu *.xdmf);;"
    "CAD (*.step *.stp *.iges *.igs *.brep);;FreeCAD document (*.FCStd *.fcstd);;STL (*.stl);;"
    "Mesh (*.msh *.inp *.bdf *.nas *.vtk *.vtu *.xdmf);;All files (*)"
)
"""File dialog filter of *Import geometry file*."""

PRIMITIVES: Mapping[str, tuple[tuple[str, ...], Mapping[str, Any]]] = {
    "interval": (("1d",), {"size": ["10 cm"]}),
    "rectangle": (("2d", "2d_axisymmetric"), {"size": ["10 cm", "5 cm"]}),
    "disk": (("2d", "2d_axisymmetric"), {"radius": "5 cm"}),
    "annulus": (("2d", "2d_axisymmetric"), {"inner_radius": "2 cm", "outer_radius": "5 cm"}),
    "box": (("3d",), {"size": ["10 cm", "10 cm", "1 cm"]}),
    "cylinder": (("3d",), {"radius": "2 cm", "height": "10 cm"}),
    "sphere": (("3d",), {"radius": "5 cm"}),
}
"""Each Gmsh primitive: the spaces it fits and the fields of a new one (a starting size)."""

OUTLINED: Mapping[str, tuple[tuple[str, ...], Mapping[str, Any]]] = {
    "polygon": (
        ("2d", "2d_axisymmetric"),
        {"points": [["0 cm", "0 cm"], ["10 cm", "0 cm"], ["0 cm", "5 cm"]]},
    ),
    "profile": (
        ("2d", "2d_axisymmetric"),
        {
            "start": ["0 cm", "0 cm"],
            "segments": [
                {"to": ["10 cm", "0 cm"]},
                {"to": ["10 cm", "4 cm"], "through": ["12 cm", "2 cm"]},
                {"to": ["0 cm", "4 cm"]},
                {"to": ["0 cm", "0 cm"]},
            ],
        },
    ),
    "extrude": (
        ("3d",),
        {
            "points": [["0 cm", "0 cm"], ["10 cm", "0 cm"], ["0 cm", "5 cm"]],
            "height": "2 cm",
        },
    ),
    "revolve": (
        ("3d",),
        {"points": [["2 cm", "0 cm"], ["5 cm", "0 cm"], ["3 cm", "5 cm"], ["2 cm", "5 cm"]]},
    ),
}
"""The shapes made from an outline (ADR 0066, stage 3): only shapes, never a source alone."""

SHAPE_KINDS: Mapping[str, tuple[tuple[str, ...], Mapping[str, Any]]] = {**PRIMITIVES, **OUTLINED}
"""Every kind of shape, as :data:`PRIMITIVES`."""

_TITLES: Mapping[str, str] = {
    "interval": later("Interval"),
    "rectangle": later("Rectangle"),
    "disk": later("Disk"),
    "annulus": later("Annulus"),
    "box": later("Box"),
    "cylinder": later("Cylinder"),
    "sphere": later("Sphere"),
    "polygon": later("Polygon"),
    "profile": later("Profile"),
    "extrude": later("Extrude"),
    "revolve": later("Revolve"),
}

OUTLINE_KEYS = ("points", "start", "segments")
"""The fields of a shape that hold its outline."""

SIDED_PRIMITIVES = ("interval", "rectangle", "box")
"""Primitives with sides ``xmin``, ``xmax``... (the round ones: ``outer``, ``inner``...)."""

_AXES = ("x", "y", "z")

_OCC_PADDING = 1e-7
"""OpenCASCADE widens every bounding box by about this much, in m (as the CAD mesher)."""


# ---------------------------------------------------------------------- sides of shapes
def shape_of(side: str) -> str:
    """Return the shape a side is of, for one copy of a repeated shape too.

    Examples
    --------
    >>> shape_of("plate.xmax"), shape_of("hole[2].outer")
    ('plate', 'hole')
    """
    return side.rpartition(".")[0].partition("[")[0]


def every_copy(side: str) -> str:
    """Return the name that takes a side of every copy of a repeated shape.

    Examples
    --------
    >>> every_copy("hole[2].outer"), every_copy("plate.xmax")
    ('hole.outer', 'plate.xmax')
    """
    return f"{shape_of(side)}.{side.rpartition('.')[2]}"


def of_shape(side: str, name: str) -> str:
    """Return a side with its shape's name changed, the number of the copy kept.

    Examples
    --------
    >>> of_shape("hole[2].outer", "bore")
    'bore[2].outer'
    """
    return name + side[len(shape_of(side)) :]


def _by_number(side: str) -> list[tuple[int, str]]:
    """Order sides with copy 2 before copy 10, and the name of every copy first."""
    return [
        (int(part), "") if part.isdecimal() else (-1, part)
        for part in re.split(r"([0-9]+)", side.replace(".", "\0"))
        if part
    ]


# ---------------------------------------------------------------------- the preview
@dataclass(frozen=True, slots=True)
class CadFace:
    """A solid, face or edge of the CAD inventory (``api.cad_entities``), in m.

    Parameters
    ----------
    dim : int
        3 for a solid, 2 for a face, 1 for an edge.
    tag : int
        Gmsh tag: the ``entity`` of the preview's cells.
    name : str
        CAD name, empty if none.
    low, high : tuple of float
        Bounding box corners (as Gmsh gives them, padded by OpenCASCADE).
    between : tuple of str
        The two solids (2D: faces) a face (edge) separates; empty for an outer one.
    """

    dim: int
    tag: int
    name: str
    low: tuple[float, float, float]
    high: tuple[float, float, float]
    between: tuple[str, ...] = ()

    @property
    def outer(self) -> bool:
        """Whether it is on the outside (a boundary), not between two solids (an interface)."""
        return not self.between


@dataclass(frozen=True, slots=True)
class Pick:
    """What a picked cell of the preview is.

    Parameters
    ----------
    cell : int
        The cell of the preview.
    entity : int
        Its CAD face (2D: face or edge) tag; for a mesh file, the mesh entity.
    dimension : int
        Dimension of that entity (0, 1 or 2).
    facet : bool
        Whether it lies on a facet of the regions (a face in 3D, an edge in 2D), where a
        boundary or an interface can be.
    region, boundary, interface : str
        Its names; empty when it has none.
    sides : tuple of str
        For shapes combined by booleans, the sides that hold the face (``plate.xmax``).
    between : tuple of str
        The two regions the face lies between, for the same source; empty for an outer one.
    shape : str
        The shape it is of, when no region uses that shape: it then has no other name.
    """

    cell: int
    entity: int
    dimension: int
    facet: bool
    region: str = ""
    boundary: str = ""
    interface: str = ""
    sides: tuple[str, ...] = ()
    between: tuple[str, ...] = ()
    shape: str = ""

    def name_for(self, picks: str) -> str:
        """Return the name this pick gives a field that takes ``picks`` (empty if none)."""
        if picks == "regions":
            return self.region
        if picks == "boundaries":
            return self.boundary
        if picks == "interfaces":
            return self.interface
        return ""

    @property
    def text(self) -> str:
        """A line that says what was picked (status bar, log, accessible text)."""
        if self.shape:
            return tr("shape {0}, in no region").format(self.shape)
        what = tr("face #{0}") if self.facet else tr("region cell #{0}")
        parts = [what.format(self.entity)]
        if self.boundary:
            parts.append(tr("boundary {0}").format(self.boundary))
        if self.interface:
            parts.append(tr("interface {0}").format(self.interface))
        if self.region:
            parts.append(tr("region {0}").format(self.region))
        if self.sides:
            parts.append(tr("on {0}").format(", ".join(self.sides)))
        if self.between:
            parts.append(tr("an interface between {0}").format(_all_of(self.between)))
        elif self.facet and not self.boundary and not self.interface:
            parts.append(tr("no boundary name"))
        return ", ".join(parts)


@dataclass(frozen=True, slots=True)
class Touching:
    """Two regions with faces (2D: edges) in common and no interface declared between them.

    Parameters
    ----------
    between : tuple of str
        The regions, in the order the model declares them.
    cells : tuple of int
        The preview's cells on those faces.
    """

    between: tuple[str, str]
    cells: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class FaceSides:
    """The sides of shapes that hold a face (``FaceSides`` of ``omphys.api.preview``).

    Parameters
    ----------
    entity : int
        The face (2D: edge; 1D: point).
    sides : tuple of str
        The sides that hold it whole, ``plate.xmax``: any of them names it.
    partial : tuple of str
        The sides that hold only part of it.
    joint : bool
        Whether the partial ones hold it together (aligned faces a union merged).
    regions : tuple of str
        The region it bounds, or the two it lies between.
    """

    entity: int
    sides: tuple[str, ...]
    partial: tuple[str, ...] = ()
    joint: bool = False
    regions: tuple[str, ...] = ()

    @property
    def interface(self) -> bool:
        """Whether it lies between two regions."""
        return len(self.regions) > 1

    @property
    def names(self) -> tuple[str, ...]:
        """The sides that name it: those that hold it whole, else those that do together."""
        return self.sides or (self.partial if self.joint else ())


@dataclass(frozen=True, slots=True)
class Seen:
    """What is drawn of a geometry when some of it is hidden or see-through.

    Parameters
    ----------
    hidden : tuple of int
        The cells left out.
    faint : tuple of int
        Those that let what is behind them be seen.
    inner : tuple of int
        Those between two regions drawn whole: the body hides them.
    region : tuple of int
        The tag of the region each cell is drawn as: for a face between two, one that is seen.
    """

    hidden: tuple[int, ...]
    faint: tuple[int, ...]
    inner: tuple[int, ...]
    region: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Preview:
    """A coarse tessellation of the model's geometry with the solver's names.

    The fields are those of ``omphys.api.preview`` (``GeometryPreview``), plus the CAD
    inventory when the source is a CAD or STL file.
    """

    dimension: int
    points: tuple[tuple[float, float, float], ...]
    cells: tuple[tuple[int, ...], ...]
    cell_dimension: tuple[int, ...]
    entity: tuple[int, ...]
    region: tuple[int, ...]
    boundary: tuple[int, ...]
    interface: tuple[int, ...]
    region_tags: Mapping[str, int] = field(default_factory=dict)
    boundary_tags: Mapping[str, int] = field(default_factory=dict)
    interface_tags: Mapping[str, int] = field(default_factory=dict)
    inventory: tuple[CadFace, ...] = ()
    space: str = ""
    source_kind: str = ""
    primitive: str = ""
    touching: tuple[Touching, ...] = ()
    faces: tuple[FaceSides, ...] = ()
    unused: Mapping[str, tuple[int, ...]] = field(default_factory=dict)
    """The shapes that no region uses, each with the entities of its cells."""
    is_mesh: bool = False
    """Whether the cells are those that a run would have (ADR 0075)."""

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> Preview:
        """Read the ``preview`` object the preview process writes."""
        return cls(
            dimension=int(data["dimension"]),
            points=tuple(tuple(float(x) for x in p) for p in data["points"]),  # type: ignore[misc]
            cells=tuple(tuple(int(i) for i in c) for c in data["cells"]),
            cell_dimension=tuple(int(i) for i in data["cell_dimension"]),
            entity=tuple(int(i) for i in data["entity"]),
            region=tuple(int(i) for i in data["region"]),
            boundary=tuple(int(i) for i in data["boundary"]),
            interface=tuple(int(i) for i in data["interface"]),
            region_tags={str(k): int(v) for k, v in data.get("region_tags", {}).items()},
            boundary_tags={str(k): int(v) for k, v in data.get("boundary_tags", {}).items()},
            interface_tags={str(k): int(v) for k, v in data.get("interface_tags", {}).items()},
            inventory=tuple(
                CadFace(
                    int(e["dim"]),
                    int(e["tag"]),
                    str(e.get("name", "")),
                    _corner(e["low"]),
                    _corner(e["high"]),
                    tuple(str(n) for n in e.get("between", ())),
                )
                for e in data.get("inventory", ())
            ),
            is_mesh=bool(data.get("is_mesh", False)),
            space=str(data.get("space", "")),
            source_kind=str(data.get("source_kind", "")),
            primitive=str(data.get("primitive", "")),
            touching=tuple(
                Touching((str(a), str(b)), tuple(int(c) for c in cells))
                for (a, b), cells in data.get("touching", ())
            ),
            faces=tuple(
                FaceSides(
                    int(f["entity"]),
                    tuple(map(str, f["sides"])),
                    tuple(map(str, f.get("partial", ()))),
                    bool(f.get("joint", False)),
                    tuple(map(str, f.get("regions", ()))),
                )
                for f in data.get("faces", ())
            ),
            unused={str(k): tuple(map(int, v)) for k, v in data.get("unused", {}).items()},
        )

    def cells_unused(self, name: str | None = None) -> tuple[int, ...]:
        """Return the cells of a shape that no region uses (by default, of all of them)."""
        if not self.unused:
            return ()
        if name is None:
            wanted = {e for entities in self.unused.values() for e in entities}
        else:
            wanted = set(self.unused.get(name, ()))
        top = min(self.dimension, 2)
        return tuple(
            i
            for i, (e, d) in enumerate(zip(self.entity, self.cell_dimension, strict=True))
            if d == top and e in wanted
        )

    def _unused_at(self, entity: int, dimension: int) -> str:
        """Return the shape in no region that an entity is of (empty if none)."""
        if dimension != min(self.dimension, 2):
            return ""
        return next((name for name, found in self.unused.items() if entity in found), "")

    def face(self, entity: int) -> FaceSides | None:
        """Return the sides that hold a face, for shapes combined by booleans."""
        return next((face for face in self.faces if face.entity == entity), None)

    def sides(self) -> tuple[str, ...]:
        """Return every side of a shape on the outside of the geometry, sorted."""
        found = {s for f in self.faces if not f.interface for s in (*f.sides, *f.partial)}
        return tuple(sorted(found, key=_by_number))

    def side_choices(self) -> tuple[str, ...]:
        """Return the sides a boundary may take: :meth:`sides`, and that of every copy."""
        sides = self.sides()
        return tuple(sorted({*sides, *map(every_copy, sides)}, key=_by_number))

    def cells_on(self, sides: Iterable[str]) -> tuple[int, ...]:
        """Return the cells of the faces that some sides hold, whole or in part.

        ``hole.outer`` is that side of every copy of a repeated shape.
        """
        wanted = set(sides)
        held = {
            f.entity
            for f in self.faces
            if any(s in wanted or every_copy(s) in wanted for s in (*f.sides, *f.partial))
        }
        return self._facets_of(held)

    def cells_of_copy(self, shape: str) -> tuple[int, ...]:
        """Return the cells of the faces on the sides of a shape: its first copy, if repeated."""
        own = [side for side in self.sides() if shape_of(side) == shape]
        return self.cells_on([s for s in own if not re.search(r"\[(?!1(,1)*\])", s)])

    def box(self, cells: Iterable[int]) -> tuple[tuple[float, ...], tuple[float, ...]]:
        """Return the two corners of the box around some cells (m)."""
        points = [self.points[place] for cell in cells for place in self.cells[cell]]
        columns = list(zip(*points, strict=True))
        return tuple(map(min, columns)), tuple(map(max, columns))

    def cells_only_of(self, shapes: Iterable[str]) -> tuple[int, ...]:
        """Return the cells that some shapes alone make: what the view hides with them.

        They are the faces that lie on sides of these shapes and of no other (a side that
        holds only part of a face another holds whole does not count), the shapes no region
        uses and, in 1D and 2D, the regions with no other face.
        """
        wanted = set(shapes)
        if not wanted:
            return ()
        held: set[int] = set()
        whole: dict[str, bool] = {}
        for face in self.faces:
            makers = {shape_of(side) for side in face.sides or face.partial}
            only = bool(makers) and makers <= wanted
            if only:
                held.add(face.entity)
            for region in face.regions:
                whole[region] = whole.get(region, True) and only
        cells = {*self._facets_of(held)}
        if self.dimension < 3:
            for region, only in whole.items():
                if only:
                    cells.update(self.cells_named("regions", region))
        for name in wanted & set(self.unused):
            cells.update(self.cells_unused(name))
        return tuple(sorted(cells))

    def _facets_of(self, held: set[int]) -> tuple[int, ...]:
        return tuple(
            i
            for i, (e, d) in enumerate(zip(self.entity, self.cell_dimension, strict=True))
            if d == self.dimension - 1 and e in held
        )

    def around(
        self, between: Mapping[str, Sequence[str]] | None = None
    ) -> tuple[tuple[str, ...], ...]:
        """Return, for each cell, the regions that it is of or lies between.

        Parameters
        ----------
        between : Mapping, optional
            The two regions of each interface of the model: only for shapes do the faces of the
            preview say it.
        """
        names = {tag: name for name, tag in self.region_tags.items()}
        faces = {face.entity: face.regions for face in self.faces if face.regions}
        pairs = {
            tag: tuple((between or {}).get(name, ())) for name, tag in self.interface_tags.items()
        }
        touching = {cell: pair.between for pair in self.touching for cell in pair.cells}
        found = []
        for cell, (entity, size) in enumerate(zip(self.entity, self.cell_dimension, strict=True)):
            own = names.get(self.region[cell])
            regions: tuple[str, ...] = (own,) if own else ()
            if size == self.dimension - 1:
                regions = (
                    faces.get(entity)
                    or pairs.get(self.interface[cell])
                    or touching.get(cell)
                    or regions
                )
            found.append(regions)
        return tuple(found)

    def seen(
        self,
        shapes: Iterable[str] = (),
        hidden: Collection[str] = (),
        faint: Collection[str] = (),
        between: Mapping[str, Sequence[str]] | None = None,
    ) -> Seen:
        """Return what is drawn with some shapes and regions hidden, and others see-through.

        A face between two regions is drawn as the one of the two that is seen most, so that
        without a region the faces of those it touches are there.
        """
        out = set(self.cells_only_of(shapes))
        pale, inner, drawn = [], [], list(self.region)
        for cell, regions in enumerate(self.around(between)):
            whole = [r for r in regions if r not in hidden and r not in faint]
            pales = [r for r in regions if r in faint and r not in hidden]
            if len(whole) > 1:
                inner.append(cell)
            elif regions and not whole and not pales:
                out.add(cell)
            elif pales and not whole:
                pale.append(cell)
            left = whole or pales
            if left and self.name_of("regions", self.region[cell]) not in left:
                drawn[cell] = self.region_tags.get(left[0], self.region[cell])
        return Seen(
            tuple(sorted(out)),
            tuple(cell for cell in pale if cell not in out),
            tuple(inner),
            tuple(drawn),
        )

    def tags(self, kind: str) -> Mapping[str, int]:
        """Return the tags by name of ``regions``, ``boundaries`` or ``interfaces``."""
        return {
            "regions": self.region_tags,
            "boundaries": self.boundary_tags,
            "interfaces": self.interface_tags,
        }[kind]

    def column(self, kind: str) -> tuple[int, ...]:
        """Return the tag of every cell for ``regions``, ``boundaries`` or ``interfaces``."""
        return {"regions": self.region, "boundaries": self.boundary, "interfaces": self.interface}[
            kind
        ]

    def name_of(self, kind: str, tag: int) -> str:
        """Return the name of a tag of ``kind`` (empty for :data:`NO_TAG` or an unknown tag)."""
        return next((name for name, value in self.tags(kind).items() if value == tag), "")

    def regions_beside(self, kind: str) -> dict[str, set[str]]:
        """Return the regions that each name of ``kind`` bounds, where its cells say it."""
        regions = {tag: name for name, tag in self.region_tags.items()}
        names = {tag: name for name, tag in self.tags(kind).items()}
        found: dict[str, set[str]] = {}
        for tag, region in {*zip(self.column(kind), self.region, strict=True)}:
            if tag in names and region in regions:
                found.setdefault(names[tag], set()).add(regions[region])
        return found

    def cells_named(self, kind: str, name: str) -> tuple[int, ...]:
        """Return the cells that carry ``name`` as their region, boundary or interface.

        For regions in 3D these are the faces around the region (the preview has no
        volume cells); in 2D, the region's triangles. For ``sides``, those of its faces;
        for ``shapes``, those of a shape that no region uses.
        """
        if kind == "shapes":
            return self.cells_unused(name)
        if kind == "sides":
            return self.cells_on((name,))
        tag = self.tags(kind).get(name)
        if tag is None:
            return ()
        column = self.column(kind)
        if kind == "regions":
            own = self.dimension if self.dimension < 3 else 2
            return tuple(
                i for i, t in enumerate(column) if t == tag and self.cell_dimension[i] == own
            )
        return tuple(i for i, t in enumerate(column) if t == tag)

    def cells_of_entity(self, entity: int, dimension: int) -> tuple[int, ...]:
        """Return the cells that lie on one entity (a CAD face) of a given dimension."""
        return tuple(
            i
            for i, (e, d) in enumerate(zip(self.entity, self.cell_dimension, strict=True))
            if e == entity and d == dimension
        )

    def unnamed_facets(self) -> tuple[int, ...]:
        """Return the entities of the outer facets that have no boundary name, sorted.

        A facet between two regions without an interface is among them, except for shapes
        combined by booleans, where the preview tells it. The faces of a shape that no region
        uses are not: they are not of the geometry.
        """
        facet = self.dimension - 1
        inner = {face.entity for face in self.faces if face.interface}
        return tuple(
            sorted(
                {
                    e
                    for e, d, b, i in zip(
                        self.entity,
                        self.cell_dimension,
                        self.boundary,
                        self.interface,
                        strict=True,
                    )
                    if d == facet
                    and b == NO_TAG
                    and i == NO_TAG
                    and e not in inner
                    and not self._unused_at(e, d)
                }
            )
        )

    def pick(self, cell: int) -> Pick:
        """Say what a cell is (its entity and its names).

        Raises
        ------
        IndexError
            If there is no such cell.
        """
        if not 0 <= cell < len(self.cells):
            raise IndexError(f"no cell {cell} in the preview ({len(self.cells)} cells)")
        shape = self._unused_at(self.entity[cell], self.cell_dimension[cell])
        facet = self.cell_dimension[cell] == self.dimension - 1 and not shape
        face = self.face(self.entity[cell]) if facet else None
        return Pick(
            cell=cell,
            entity=self.entity[cell],
            dimension=self.cell_dimension[cell],
            facet=facet,
            region=self.name_of("regions", self.region[cell]),
            boundary=self.name_of("boundaries", self.boundary[cell]),
            interface=self.name_of("interfaces", self.interface[cell]),
            sides=face.names if face is not None else (),
            between=face.regions if face is not None and face.interface else (),
            shape=shape,
        )

    def bounds(self, cells: Iterable[int] | None = None) -> tuple[list[float], list[float]]:
        """Return the lowest and highest corner of some cells' points (all by default)."""
        chosen = range(len(self.cells)) if cells is None else cells
        indices = {p for c in chosen for p in self.cells[c]}
        if not indices:
            return [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
        coordinates = [self.points[i] for i in indices]
        low = [min(p[a] for p in coordinates) for a in range(3)]
        high = [max(p[a] for p in coordinates) for a in range(3)]
        return low, high


def _corner(values: Sequence[Any]) -> tuple[float, float, float]:
    padded = [float(v) for v in values] + [0.0] * (3 - len(values))
    return (padded[0], padded[1], padded[2])


@dataclass(frozen=True, slots=True)
class PreviewProblem:
    """Why a preview could not be built: the message and, when known, where in the model."""

    message: str
    location: KeyPath = ()
    line: int | None = None


@dataclass(frozen=True, slots=True)
class PreviewOutcome:
    """The result of :func:`run_preview`."""

    preview: Preview | None
    problems: tuple[PreviewProblem, ...] = ()
    seconds: float = 0.0
    geometry_only: bool = False
    """Whether only ``geometry`` and ``mesh`` were checked (the whole model does not validate)."""
    report: Mapping[str, Any] = field(default_factory=dict)
    """The cells: ``estimated_cells``, ``level`` and, with the full mesh, ``mesh`` (ADR 0075)."""
    late: bool = False
    """Whether it was given up for taking too long, which says nothing against the model."""

    @property
    def ok(self) -> bool:
        """Whether a preview was built."""
        return self.preview is not None


Runner = Callable[..., Any]
"""Runs a command (``subprocess.run``'s signature); tests replace it."""


def preview_command(model: Path, output: Path, options: Sequence[str] = ()) -> list[str]:
    """Return the command that previews ``model`` and writes JSON to ``output``."""
    return [
        *(sys.executable, "-P", "-m", "omphys_gui.model.preview_job", str(model), str(output)),
        current(),
        *options,
    ]


def run_preview(
    text: str,
    path: Path | None,
    base_folder: Path,
    *,
    saved: bool,
    timeout: float = PREVIEW_TIMEOUT_S,
    runner: Runner | None = None,
    options: Sequence[str] = (),
) -> PreviewOutcome:
    """Build the preview of a model in a separate Python process.

    A saved model is read from its file; otherwise the text goes to a hidden file next to
    it (so relative paths and materials resolve as in a run), removed afterwards, or to the
    temporary folder when that folder cannot be written.

    Parameters
    ----------
    text : str
        The model's YAML text.
    path : Path or None
        Its file, if it has one.
    base_folder : Path
        The folder relative paths start from.
    saved : bool
        Whether ``path`` holds ``text`` (nothing to write first).
    timeout : float, optional
        Seconds after which the preview is given up.
    runner : callable, optional
        ``subprocess.run`` by default.
    options : sequence of str, optional
        ``--mesh`` for the mesh that a run would have, ``--many`` even with too many cells.
    """
    start = time.monotonic()
    run = subprocess.run if runner is None else runner
    written: Path | None = None
    if saved and path is not None:
        model = path.resolve()
    else:
        written = write_beside(text, base_folder.resolve())
        model = written
    folder = Path(tempfile.mkdtemp(prefix="omphys-preview-"))
    output = folder / "preview.json"
    try:
        try:
            done = run(
                preview_command(model, output, options),
                cwd=str(base_folder),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                creationflags=int(getattr(subprocess, "CREATE_NO_WINDOW", 0)),
                check=False,
            )
        except subprocess.TimeoutExpired:
            late = tr(
                "the preview took longer than {0:g} s and was given up; the model can run all the "
                "same. Update preview (F6) tries again"
            ).format(timeout)
            return replace(_failed(late, start), late=True)
        except OSError as error:
            return _failed(tr("cannot start the preview: {0}").format(error), start)
        if not output.is_file():
            detail = (done.stderr or done.stdout or "").strip().splitlines()
            return _failed(
                tr("the preview process failed") + (f": {detail[-1]}" if detail else ""), start
            )
        return outcome_from_json(json.loads(output.read_text(encoding="utf-8")), start)
    finally:
        if written is not None:
            written.unlink(missing_ok=True)
        output.unlink(missing_ok=True)
        folder.rmdir()


def outcome_from_json(data: Mapping[str, Any], start: float | None = None) -> PreviewOutcome:
    """Read what the preview process wrote."""
    problems = tuple(
        PreviewProblem(
            str(item.get("message", "")),
            tuple(item.get("location") or ()),
            item.get("line"),
        )
        for item in data.get("problems", ())
    )
    raw = data.get("preview")
    preview = Preview.from_json({**raw, **_extras(data)}) if isinstance(raw, Mapping) else None
    seconds = time.monotonic() - start if start is not None else 0.0
    return PreviewOutcome(
        preview,
        problems,
        seconds,
        bool(data.get("geometry_only", False)),
        data.get("report") or {},
    )


def _extras(data: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: data[key]
        for key in ("inventory", "is_mesh", "space", "source_kind", "primitive", "touching")
        if key in data
    }


def _failed(message: str, start: float) -> PreviewOutcome:
    return PreviewOutcome(None, (PreviewProblem(message),), time.monotonic() - start)


def write_beside(text: str, folder: Path) -> Path:
    """Write a model to a hidden file in ``folder``, or in the temporary folder if it cannot be."""
    for where in (folder, Path(tempfile.gettempdir())):
        try:
            handle, name = tempfile.mkstemp(prefix=".omphys-preview-", suffix=".yaml", dir=where)
        except OSError:
            continue
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
        return Path(name)
    raise OSError(
        tr("cannot write a temporary model in {0} nor in the temporary folder").format(folder)
    )


# ---------------------------------------------------------------------- the source
def source_kind(source: Any) -> str:
    """Say what ``geometry.source`` is.

    One of ``cad``, ``freecad``, ``stl``, ``mesh``, ``primitive`` and ``shapes``; empty when
    there is none (or it is not a map).
    """
    if not isinstance(source, Mapping):
        return ""
    if "primitive" in source:
        return "primitive"
    if "shapes" in source:
        return "shapes"
    if "mesh" in source:
        return "mesh"
    if "freecad" in source:
        return "freecad"
    cad = source.get("cad")
    if isinstance(cad, str):
        return "stl" if cad.lower().endswith(STL_SUFFIX) else "cad"
    if isinstance(cad, Sequence):
        return "stl"
    return ""


def import_source(file: Path, base_folder: Path) -> dict[str, Any]:
    """Return the ``geometry.source`` that reads a CAD, FreeCAD, STL or mesh file.

    The path is written relative to the model's folder when the file is inside it (with
    ``/``, so the model works on every system), else absolute. A BREP or STL file, and
    a mesh of another program, carry no unit: ``mm`` is written, to be checked.

    Raises
    ------
    ValueError
        If the suffix is not one Omphys reads.
    """
    suffix = file.suffix.lower()
    try:
        shown = file.resolve().relative_to(base_folder.resolve()).as_posix()
    except ValueError:
        shown = str(file.resolve())
    if suffix in CAD_SUFFIXES:
        return {"cad": shown, **({"unit": "mm"} if suffix == ".brep" else {})}
    if suffix == FREECAD_SUFFIX:
        return {"freecad": shown}
    if suffix == STL_SUFFIX:
        return {"cad": shown, "unit": "mm"}
    if suffix == MESH_SUFFIX:
        return {"mesh": shown}
    if suffix in IMPORTED_MESH_SUFFIXES:
        return {"mesh": shown, "unit": "mm"}
    known = ", ".join((*CAD_SUFFIXES, ".FCStd", STL_SUFFIX, MESH_SUFFIX, *IMPORTED_MESH_SUFFIXES))
    raise ValueError(
        tr("Omphys does not read {0}; use {1}").format(suffix, known)
        if suffix
        else tr("Omphys does not read files without a suffix; use {0}").format(known)
    )


def shape_title(primitive: Any) -> str:
    """Return the name of a kind of shape in the language in use.

    Examples
    --------
    >>> shape_title("box"), shape_title("cone")
    ('Box', 'Cone')
    """
    title = _TITLES.get(str(primitive))
    return tr(title) if title else choice_text(primitive)


def shapes_for(space: Any) -> tuple[str, ...]:
    """Return the kinds of shape that fit a model's ``geometry.space`` (all of them when unset)."""
    return tuple(
        name for name, (spaces, _) in SHAPE_KINDS.items() if not space or str(space) in spaces
    )


def set_source(document: ModelDocument, source: Mapping[str, Any]) -> None:
    """Make ``source`` the model's ``geometry.source`` (block style, replacing the old one).

    A CAD or STL file that replaces another keeps the old source's ``regions``,
    ``boundaries`` and ``interfaces`` (the mapping of names to the file), with their
    comments; so does a FreeCAD document that replaces another. For a primitive,
    ``geometry.space`` is set to the primitive's first space when the model has none, and for a
    FreeCAD document, read in 3D only, to ``3d``.

    Raises
    ------
    DocumentError
        If the YAML text cannot be read.
    """
    if "primitive" in source and not document.value(("geometry", "space")):
        document.set_value(("geometry", "space"), PRIMITIVES[str(source["primitive"])][0][0])
    if "freecad" in source and not document.value(("geometry", "space")):
        document.set_value(("geometry", "space"), "3d")
    old = document.value(("geometry", "source"))
    if source_kind(source) == "mesh" and document.value(("mesh", "level")) is not None:
        document.remove(("mesh", "level"))  # the cells are those of the file
    files = ("freecad",) if source_kind(source) == "freecad" else ("cad", "stl")
    if (
        source_kind(old) in files
        and source_kind(source) in files
        and isinstance(old, MutableMapping)
    ):
        for key in ("cad", "unit"):
            if key in old and key not in source:
                del old[key]
        for key, value in source.items():
            old[key] = value
        document.set_value(("geometry", "source"), old)
        return
    document.set_value(("geometry", "source"), _block(source))


def _block(value: Any) -> Any:
    if isinstance(value, Mapping):
        block = CommentedMap()
        for key, item in value.items():
            block[key] = flow(item) if isinstance(item, Mapping | list) else item
        return block
    return value


def flow(value: Any) -> Any:
    """Return a value to be written on one line, ``{union: [a, b]}``."""
    if isinstance(value, Mapping):
        mapping = CommentedMap((key, flow(item)) for key, item in value.items())
        mapping.fa.set_flow_style()
        return mapping
    if isinstance(value, list):
        sequence = CommentedSeq(flow(item) for item in value)
        sequence.fa.set_flow_style()
        return sequence
    return value


def stacked(items: Sequence[Any]) -> CommentedSeq:
    """Return a list to be written with an item on each line, ``- [0 cm, 1 cm]``."""
    return CommentedSeq(flow(item) for item in items)


# ---------------------------------------------------------------------- selectors
@dataclass(frozen=True, slots=True)
class Proposal:
    """A boundary selector for an unnamed face, or why there is none.

    Parameters
    ----------
    selector : Any
        What to write under ``geometry.source.boundaries.<name>`` (a ``plane``, ``line`` or
        ``box`` selector), or for a primitive the side (``xmin``...) for
        ``geometry.source.sides.<name>``; ``None`` when nothing takes exactly the face.
    takes : tuple of int
        The faces the selector takes (checked against the inventory).
    message : str
        What was found, for the log.
    key : str
        Where it goes in ``geometry.source``: ``boundaries`` or ``sides``.
    """

    selector: Any
    takes: tuple[int, ...] = ()
    message: str = ""
    key: str = "boundaries"

    @property
    def ok(self) -> bool:
        """Whether a selector was found."""
        return self.selector is not None


def tolerance(inventory: Sequence[CadFace]) -> float:
    """Return the slack of the CAD mesher's selectors, in m: 1e-6 of the diagonal plus 1 um."""
    low, high = _extent(inventory)
    diagonal = sum((h - lo) ** 2 for lo, h in zip(low, high, strict=True)) ** 0.5
    return float(1e-6 * diagonal + 1e-6)


def _extent(inventory: Sequence[CadFace]) -> tuple[list[float], list[float]]:
    top = max((e.dim for e in inventory), default=0)
    solids = [e for e in inventory if e.dim == top] or list(inventory)
    if not solids:
        return [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
    low = [min(e.low[a] for e in solids) for a in range(3)]
    high = [max(e.high[a] for e in solids) for a in range(3)]
    return low, high


def selected(
    inventory: Sequence[CadFace], low: Sequence[float], high: Sequence[float]
) -> tuple[int, ...]:
    """Return the outer faces (2D: edges) whose bounding box lies inside a box, as the mesher.

    The CAD mesher takes the entities ``gmsh.model.getEntitiesInBoundingBox`` finds in the
    box widened by :func:`tolerance`; a boundary takes only outer ones.
    """
    top = max((e.dim for e in inventory), default=0)
    tol = tolerance(inventory)
    lo = [min(a, b) - tol for a, b in zip(low, high, strict=True)]
    hi = [max(a, b) + tol for a, b in zip(low, high, strict=True)]
    return tuple(
        sorted(
            e.tag
            for e in inventory
            if e.dim == top - 1
            and e.outer
            and all(lo[a] <= e.low[a] and e.high[a] <= hi[a] for a in range(3))
        )
    )


def propose_selector(inventory: Sequence[CadFace], entity: int, space: str) -> Proposal:
    """Propose a selector that takes exactly one unnamed outer face (2D: edge).

    Tries a ``plane`` (3D; ``line`` in 2D) through the face when it is flat across an axis,
    then a ``box`` around it, and keeps the first that takes only that face.

    Parameters
    ----------
    inventory : sequence of CadFace
        The CAD file's solids and faces (2D: faces and edges).
    entity : int
        The picked face's tag.
    space : str
        The model's ``geometry.space`` (``3d``, ``2d``, ``2d_axisymmetric``).
    """
    return propose_common(inventory, (entity,), space)


def propose_common(inventory: Sequence[CadFace], entities: Sequence[int], space: str) -> Proposal:
    """Propose one selector that takes exactly these outer faces, as :func:`propose_selector`.

    A boundary of a CAD or STL source has one plane or box, so faces with others between them
    cannot share a name.
    """
    wanted = tuple(sorted(set(entities)))
    alone = len(wanted) == 1
    what = tr("face #{0}").format(wanted[0]) if alone else tr("faces {0}").format(_tags(wanted))
    top = max((e.dim for e in inventory), default=0)
    faces = [e for e in inventory if e.dim == top - 1 and e.tag in wanted]
    if len(faces) != len(wanted):
        missing = [tag for tag in wanted if tag not in {f.tag for f in faces}]
        return Proposal(
            None, message=tr("face {0} is not in the CAD inventory").format(_tags(missing))
        )
    for face in faces:
        if not face.outer:
            between = _all_of(face.between)
            return Proposal(
                None,
                message=tr("face #{0} lies between {1}: an interface, not a boundary").format(
                    face.tag, between
                ),
            )
    planar = top == 2
    axes = (("r", "z") if space == "2d_axisymmetric" else ("x", "y")) if planar else _AXES
    count = 2 if planar else 3
    g_low, g_high = _extent(inventory)
    unit = "mm" if max(abs(v) for v in (*g_low, *g_high)) < 1.0 else "m"
    tol = tolerance(inventory)
    f_low, f_high = _extent(faces)
    tried: list[str] = []
    for axis in range(count):
        if f_high[axis] - f_low[axis] > 2 * tol:
            continue
        text, value = _length((f_low[axis] + f_high[axis]) / 2, unit)
        low, high = list(g_low), list(g_high)
        low[axis] = high[axis] = value
        takes = selected(inventory, low, high)
        kind = "line" if planar else "plane"
        if takes == wanted:
            return Proposal({kind: {axes[axis]: text}}, takes, f"{kind} {axes[axis]} = {text}")
        tried.append(
            f"{kind} {axes[axis]} = {text}: " + tr("takes faces {0}").format(_tags(takes))
        )
    corners_of = [_unpadded(face) for face in faces]
    inner_low = [min(low[a] for low, _ in corners_of) for a in range(3)]
    inner_high = [max(high[a] for _, high in corners_of) for a in range(3)]
    corners = (
        [_length(v, unit) for v in inner_low[:count]],
        [_length(v, unit) for v in inner_high[:count]],
    )
    low = [value for _, value in corners[0]] + [0.0] * (3 - count)
    high = [value for _, value in corners[1]] + [0.0] * (3 - count)
    if planar:
        low[2], high[2] = g_low[2], g_high[2]
    takes = selected(inventory, low, high)
    box = [[text for text, _ in corners[0]], [text for text, _ in corners[1]]]
    if takes == wanted:
        return Proposal(
            {"box": box}, takes, tr("box around the face") if alone else tr("box around the faces")
        )
    tried.append(
        (
            tr("a box around it takes faces {0}")
            if alone
            else tr("a box around them takes faces {0}")
        ).format(_tags(takes))
    )
    return Proposal(
        None,
        takes,
        tr(
            "no plane or box takes only {0} ({1}); name it in the CAD file, or select it by hand"
        ).format(what, "; ".join(tried))
        if alone
        else tr("no plane or box takes only {0} ({1})").format(what, "; ".join(tried)),
    )


def propose(preview: Preview, entities: Sequence[int]) -> Proposal:
    """Propose how one boundary takes these unnamed faces, whatever the geometry's source.

    A CAD or STL source gives a plane or a box, a primitive its sides.
    """
    if preview.source_kind in ("cad", "stl"):
        if not preview.inventory:
            return Proposal(None, message=tr("No CAD inventory: the face cannot be selected."))
        return propose_common(preview.inventory, entities, preview.space)
    if preview.source_kind == "freecad":
        return Proposal(
            None,
            message=tr(
                "Faces of a FreeCAD document are named in it, by a "
                "SubShapeBinder (then Geometry > Choose from FreeCAD "
                "document...), or by a plane or a box written in the YAML tab."
            ),
        )
    if preview.source_kind == "shapes" and preview.faces:
        return propose_sides(preview, entities)
    if preview.source_kind != "primitive":
        return Proposal(
            None,
            message=tr(
                "Faces of a {0} source are named there (mesh: physical groups; "
                "shapes: their boundaries)."
            ).format(preview.source_kind or "geometry"),
        )
    sides = [propose_side(preview, entity) for entity in entities]
    wrong = next((side for side in sides if not side.ok), None)
    if wrong is not None or len(sides) == 1:
        return wrong or sides[0]
    names = [str(side.selector) for side in sides]
    return Proposal(names, tuple(entities), tr("sides {0}").format(", ".join(names)), "sides")


def propose_sides(preview: Preview, entities: Sequence[int]) -> Proposal:
    """Propose the sides of shapes (``plate.xmax``) with which one boundary takes these faces.

    Of the sides that hold a face, the one that takes the fewest others is chosen, and none
    that takes a face of another boundary. A side may hold other faces, which come with it:
    the message says how many.
    """
    chosen: list[str] = []
    for entity in entities:
        face = preview.face(entity)
        if face is None or not face.names:
            return Proposal(None, message=tr("no side of a shape holds face #{0}").format(entity))
        if face.interface:
            between = _all_of(face.regions)
            return Proposal(
                None,
                message=tr(
                    "face #{0} lies between {1}: an interface, not a boundary "
                    "(Edit > Geometry > Name interfaces...)"
                ).format(entity, between),
            )
        options: list[tuple[str, ...]] = [(side,) for side in face.sides] or [face.partial]
        best = min(options, key=lambda option: _others(preview, entities, option))
        named = [n for n, e in _taken(preview, best) if n and e not in entities]
        if named:
            return Proposal(
                None,
                message=tr(
                    "{0} also holds a face of boundary {1}: add to it, or take the "
                    "side out of it first"
                ).format(", ".join(best), named[0]),
            )
        chosen.extend(side for side in best if side not in chosen)
    takes = tuple(sorted({entity for _, entity in _taken(preview, chosen)}))
    more = len(set(takes) - set(entities))
    chosen = _copies_together(preview, chosen)
    message = (tr("side {0}") if len(chosen) == 1 else tr("sides {0}")).format(", ".join(chosen))
    if more:
        extra = tr("takes 1 more face") if more == 1 else tr("takes {0} more faces").format(more)
        message += f" ({extra})"
    if len(chosen) == 1 and (every := every_copy(chosen[0])) != chosen[0]:
        message += "; " + tr("{0} takes every copy").format(every)
    return Proposal(chosen[0] if len(chosen) == 1 else chosen, takes, message)


def _copies_together(preview: Preview, sides: Sequence[str]) -> list[str]:
    """Write the sides of all the copies of a shape, two or more, as that of the shape."""
    copies: dict[str, set[str]] = {}
    for side in preview.sides():
        copies.setdefault(every_copy(side), set()).add(side)
    written = []
    for side in sides:
        every = every_copy(side)
        together = len(copies.get(every, ())) > 1 and copies[every] <= set(sides)
        written.append(every if together else side)
    return list(dict.fromkeys(written))


def _taken(preview: Preview, sides: Iterable[str]) -> list[tuple[str, int]]:
    """Return the outer faces some sides hold whole or in part: boundary name and entity."""
    wanted = set(sides)
    return [
        (preview.name_of("boundaries", _tag_of(preview, face.entity)), face.entity)
        for face in preview.faces
        if not face.interface and wanted & {*face.sides, *face.partial}
    ]


def _others(preview: Preview, entities: Sequence[int], sides: Iterable[str]) -> tuple[int, int]:
    """Count the faces of other boundaries, and all the others, that some sides take too."""
    others = [name for name, entity in _taken(preview, sides) if entity not in entities]
    return sum(1 for name in others if name), len(others)


def _tag_of(preview: Preview, entity: int) -> int:
    facet = preview.dimension - 1
    return next(
        (
            b
            for e, d, b in zip(
                preview.entity, preview.cell_dimension, preview.boundary, strict=True
            )
            if e == entity and d == facet
        ),
        NO_TAG,
    )


def propose_side(preview: Preview, entity: int) -> Proposal:
    """Propose the side (``xmin``...) of a box, rectangle or interval for an unnamed facet."""
    if preview.primitive not in SIDED_PRIMITIVES:
        return Proposal(
            None,
            message=tr(
                "the sides of a {0} are named in its geometry.source (see the "
                "model file reference)"
            ).format(preview.primitive or "shape"),
            key="sides",
        )
    facet = preview.dimension - 1
    cells = preview.cells_of_entity(entity, facet)
    if not cells:
        return Proposal(
            None, message=tr("no facet #{0} in the preview").format(entity), key="sides"
        )
    low, high = preview.bounds(cells)
    g_low, g_high = preview.bounds()
    diagonal = sum((h - lo) ** 2 for lo, h in zip(g_low, g_high, strict=True)) ** 0.5
    tol = 1e-6 * diagonal + 1e-12
    for axis in range(preview.dimension):
        if high[axis] - low[axis] > tol:
            continue
        if abs(low[axis] - g_low[axis]) <= tol:
            return Proposal(
                f"{_AXES[axis]}min", (entity,), tr("side {0}min").format(_AXES[axis]), "sides"
            )
        if abs(high[axis] - g_high[axis]) <= tol:
            return Proposal(
                f"{_AXES[axis]}max", (entity,), tr("side {0}max").format(_AXES[axis]), "sides"
            )
    return Proposal(None, message=tr("facet #{0} is not a side").format(entity), key="sides")


def _unpadded(face: CadFace) -> tuple[list[float], list[float]]:
    """Return the face's bounding box without OpenCASCADE's padding (where wider than it)."""
    low, high = list(face.low), list(face.high)
    for axis in range(3):
        if high[axis] - low[axis] >= 2 * _OCC_PADDING:
            low[axis] += _OCC_PADDING
            high[axis] -= _OCC_PADDING
    return low, high


def _length(value: float, unit: str) -> tuple[str, float]:
    """Write a length in ``unit`` with 6 significant digits; return the text and its value in m."""
    scale = 1e-3 if unit == "mm" else 1.0
    number = float(f"{value / scale:.6g}")
    number = 0.0 if number == 0 else number
    text = f"{number:g} {unit}" if number else f"0 {unit}"
    return text, number * scale


def _all_of(names: Sequence[str]) -> str:
    """Name the regions a face is between: two, save in a mesh that is wrong."""
    return tr("{0} and {1}").format(*names) if len(names) == 2 else ", ".join(names)


def _tags(tags: Sequence[int]) -> str:
    return ", ".join(f"#{t}" for t in tags) if tags else tr("none")


# ---------------------------------------------------------------------- the document
def declared(document: ModelDocument, kind: str) -> tuple[str, ...]:
    """Return the names ``geometry.<kind>`` declares (regions, boundaries or interfaces)."""
    value = document.value(("geometry", kind))
    if isinstance(value, str):
        return (value,)
    if isinstance(value, Mapping):
        return tuple(str(name) for name in value)
    if isinstance(value, Sequence):
        return tuple(str(name) for name in value)
    return ()


def side_word(preview: Preview, entity: int) -> str:
    """Return the word for a side of a flat geometry, as it is drawn; empty where none is clear.

    A side has one when it is straight, lies on an end of the whole geometry and is alone there:
    the top of a plate, and not the tops of two. The word fits a name: it has letters without
    accents.
    """
    if preview.dimension != 2:
        return ""
    ends: dict[int, tuple[list[float], list[float]]] = {}
    for cell, points in enumerate(preview.cells):
        if preview.cell_dimension[cell] == 1:
            low, high = ends.setdefault(preview.entity[cell], ([inf] * 2, [-inf] * 2))
            for a in range(2):
                here = [preview.points[p][a] for p in points]
                low[a], high[a] = min(low[a], *here), max(high[a], *here)
    if entity not in ends:
        return ""
    whole_low = [min(low[a] for low, _ in ends.values()) for a in range(2)]
    whole_high = [max(high[a] for _, high in ends.values()) for a in range(2)]
    slack = 1e-6 * max(h - lo for lo, h in zip(whole_low, whole_high, strict=True))
    words = (
        (0, whole_low, later("left side")),
        (0, whole_high, later("right side")),
        (1, whole_low, later("bottom side")),
        (1, whole_high, later("top side")),
    )
    for axis, end, word in words:
        there = [
            tag
            for tag, (low, high) in ends.items()
            if abs(low[axis] - end[axis]) <= slack and abs(high[axis] - end[axis]) <= slack
        ]
        if there == [entity]:
            said = tr(word).replace(" ", "_")
            return (
                said if re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", said) else word.replace(" ", "_")
            )
    return ""


def unused_name(existing: Iterable[str], base: str) -> str:
    """Return ``base``, or ``base_2``, ``base_3``... the first that is not in ``existing``."""
    taken = set(existing)
    if base not in taken:
        return base
    number = 2
    while f"{base}_{number}" in taken:
        number += 1
    return f"{base}_{number}"


def add_boundary(document: ModelDocument, name: str, proposal: Proposal) -> None:
    """Declare a boundary and its selector: ``geometry.boundaries`` and ``geometry.source``.

    Raises
    ------
    DocumentError
        If the name is taken, the proposal has no selector, or the text cannot be read.
    """
    if not proposal.ok:
        raise DocumentError(proposal.message or tr("no selector to write"))
    name = name.strip()
    if not name:
        raise DocumentError(tr("a boundary needs a name"))
    names = declared(document, "boundaries")
    if name in names:
        raise DocumentError(tr("there is a boundary {0!r} already").format(name))
    current = document.value(("geometry", "boundaries"))
    if isinstance(current, list):
        document.set_value(("geometry", "boundaries", len(current)), name)
    else:
        document.set_value(("geometry", "boundaries"), flow([*names, name]))
    where = ("geometry", "source", proposal.key)
    if not isinstance(document.value(where), Mapping):
        document.set_value(where, CommentedMap())
    document.set_value((*where, name), flow(proposal.selector))


def add_boundaries(document: ModelDocument, wanted: Sequence[tuple[str, Proposal]]) -> None:
    """Declare several boundaries, each a name and its selector.

    Raises
    ------
    DocumentError
        If a name is empty or taken (by an interface too) or a face has no selector, before
        anything is written.
    """
    taken = {*declared(document, "boundaries"), *declared(document, "interfaces")}
    for name, proposal in wanted:
        if not name:
            raise DocumentError(tr("a boundary needs a name"))
        if name in taken:
            raise DocumentError(
                tr("there is a boundary or an interface {0!r} already").format(name)
            )
        if not proposal.ok:
            raise DocumentError(proposal.message or tr("no selector to write"))
        taken.add(name)
    for name, proposal in wanted:
        add_boundary(document, name, proposal)


def add_interfaces(
    document: ModelDocument, interfaces: Sequence[tuple[str, tuple[str, str]]]
) -> None:
    """Declare interfaces, each a name and the two regions it separates.

    Raises
    ------
    DocumentError
        If a name is empty or taken (by a boundary too), before anything is written.
    """
    taken = {*declared(document, "boundaries"), *declared(document, "interfaces")}
    for name, _ in interfaces:
        if not name:
            raise DocumentError(tr("an interface needs a name"))
        if name in taken:
            raise DocumentError(
                tr("there is a boundary or an interface {0!r} already").format(name)
            )
        taken.add(name)
    if not isinstance(document.value(("geometry", "interfaces")), Mapping):
        document.set_value(("geometry", "interfaces"), CommentedMap())
    for name, between in interfaces:
        document.set_value(("geometry", "interfaces", name), flow({"between": list(between)}))
