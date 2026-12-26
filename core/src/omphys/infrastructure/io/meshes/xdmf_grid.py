"""Reader of XDMF 3 grids (``.xdmf``), with the numbers in HDF5 or as text in the file.

The file must have one mesh: a uniform grid with its own geometry and topology. Its groups
are the values of integer arrays on the cells, as in a VTK file: group ``3`` has the cells
where the array is 3. They are attributes of the grid itself (meshio), or of other grids that
share its geometry and list the cells they number (the ``MeshTags`` that dolfinx writes). A
boundary is a group of cells one dimension lower.

The XML is read here, without external entities, and the HDF5 data with h5py
(BSD-3-Clause), which is optional and imported inside the function. VTK also reads XDMF, but
its reader ends the process if a dataset is missing, and gives zeros, or part of the data, if a
size is not that of the file (ADR 0060).
"""

from __future__ import annotations

import importlib
import math
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import numpy as np

from omphys.infrastructure.io.meshes.imported import (
    LINE,
    LINE3,
    TETRAHEDRON,
    TETRAHEDRON10,
    TRIANGLE,
    TRIANGLE6,
    VERTEX,
    Element,
    ImportedMesh,
    MeshFileError,
    Simplex,
)
from omphys.infrastructure.io.xml_text import XmlError, parse_xml

_KINDS = {
    "polyvertex": VERTEX,
    "polyline": LINE,
    "triangle": TRIANGLE,
    "tetrahedron": TETRAHEDRON,
    "edge_3": LINE3,
    "triangle_6": TRIANGLE6,
    "tri_6": TRIANGLE6,
    "tetrahedron_10": TETRAHEDRON10,
    "tet_10": TETRAHEDRON10,
}
"""XDMF topologies that are simplices of order 1 or 2; the nodes are in VTK's order."""

_MIXED = {
    1: VERTEX,
    2: LINE,
    4: TRIANGLE,
    6: TETRAHEDRON,
    34: LINE3,
    36: TRIANGLE6,
    38: TETRAHEDRON10,
}
"""Number of each kind in a ``Mixed`` topology; 1 and 2 are followed by the count of nodes."""

_AXES = {"XYZ": 3, "XY": 2}
_INTEGERS = ("int", "uint")

_KNOWN = {
    "Topology": {
        "Name",
        "TopologyType",
        "Type",
        "NumberOfElements",
        "Dimensions",
        "NodesPerElement",
    },
    "Geometry": {"Name", "GeometryType", "Type"},
    "DataItem": {
        "Name",
        "ItemType",
        "Dimensions",
        "NumberType",
        "DataType",
        "Precision",
        "Format",
    },
}
"""XML attributes understood; another one could change the mesh, so it is refused."""

_ONLY = "only points, lines, triangles and tetrahedra of first or second order are read"


@dataclass(slots=True)
class _Array:
    """An integer array on the elements of a grid, not read yet."""

    name: str
    item: ElementTree.Element
    labels: list[int]


@dataclass(slots=True)
class _File:
    """The file, and the HDF5 files it names, open while it is read."""

    path: Path
    data: dict[Path, Any] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.path.name

    def error(self, text: str) -> MeshFileError:
        return MeshFileError(f"{self.name}: {text}")

    def dataset(self, item: ElementTree.Element) -> Any:
        """Return the HDF5 dataset of a data item, checked to be in a file of this folder."""
        text = (item.text or "").strip()
        file, separator, inside = text.rpartition(":/")
        if not separator or not file or "|" in text:
            msg = f"expected HDF5 data as file.h5:/path/of/the/dataset, got {text!r}"
            raise self.error(msg)
        folder = self.path.parent.resolve()
        place = (folder / file).resolve()
        if not place.is_relative_to(folder):
            msg = f"its data is in {file}, outside the folder of the file; put them together"
            raise self.error(msg)
        if not place.is_file():
            msg = f"its data file {file} is missing: keep it in the same folder"
            raise self.error(msg)
        if place not in self.data:
            try:
                h5py = importlib.import_module("h5py")
            except ImportError as error:
                msg = (
                    f"reading {self.name} needs h5py: install it with `pip install h5py`, "
                    "or write the file with its data as text (XML)"
                )
                raise MeshFileError(msg) from error
            try:
                self.data[place] = h5py.File(place, "r")
            except OSError as error:
                raise self.error(f"cannot read {file}: {error}") from error
        file_open = self.data[place]
        try:
            found = file_open[f"/{inside}"]
        except (KeyError, OSError, ValueError) as error:
            raise self.error(f"{file} has no dataset /{inside}") from error
        if not hasattr(found, "dtype"):
            raise self.error(f"/{inside} of {file} is not a dataset")
        if found.file.filename != file_open.filename or found.is_virtual or found.external:
            raise self.error(f"/{inside} of {file} has its data in another file")
        return found

    def is_integer(self, item: ElementTree.Element) -> bool:
        """Whether the item holds integers; for HDF5 the data says it, not the XML."""
        if _format(item) == "HDF":
            return self.dataset(item).dtype.kind in "iu"
        return _number_type(item) in _INTEGERS

    def read(self, item: ElementTree.Element, what: str, integers: bool) -> Any:
        """Return the numbers of a data item, whose size must be the one it declares."""
        shape = self.shape(item, what)
        if _format(item) == "HDF":
            dataset = self.dataset(item)
            if tuple(dataset.shape) != shape:
                msg = f"the {what} should be {_size(shape)} and its data is {_size(dataset.shape)}"
                raise self.error(msg)
            if dataset.dtype.kind not in ("iu" if integers else "iuf"):
                raise self.error(f"the {what} has data of type {dataset.dtype}")
            try:
                return np.asarray(dataset[()])
            except OSError as error:
                raise self.error(f"cannot read the {what}: {error}") from error
        words = (item.text or "").split()
        if len(words) != math.prod(shape):
            msg = f"the {what} should have {math.prod(shape)} numbers and has {len(words)}"
            raise self.error(msg)
        try:
            return np.array(words, dtype=np.int64 if integers else np.float64).reshape(shape)
        except (ValueError, OverflowError) as error:
            raise self.error(f"the {what} has something that is not a number") from error

    def shape(self, item: ElementTree.Element, what: str) -> tuple[int, ...]:
        """Return the size a data item declares, once it is of a form that is read."""
        self.known(item)
        if len(item) or item.get("ItemType", "Uniform") != "Uniform":
            msg = f"the {what} is computed from other data; write its numbers themselves"
            raise self.error(msg)
        if _format(item) not in ("HDF", "XML"):
            msg = f"the {what} is in format {item.get('Format')}; write it as HDF5 or XML"
            raise self.error(msg)
        words = item.get("Dimensions", "").split()
        if not words or not all(re.fullmatch(r"[0-9]+", w) for w in words):
            raise self.error(f"the {what} does not say its Dimensions")
        return tuple(int(w) for w in words)

    def known(self, node: ElementTree.Element) -> None:
        """Raise if an XML element has an attribute that is not understood."""
        other = sorted(set(node.attrib) - _KNOWN[node.tag])
        if other:
            raise self.error(f"{node.tag} has {', '.join(other)}, which is not read")

    def close(self) -> None:
        """Close the HDF5 files."""
        for file in self.data.values():
            file.close()


def read_xdmf(path: Path, cell_data: str | None = None) -> ImportedMesh:
    """Read the mesh of an XDMF 3 file; ``cell_data`` names the arrays of the groups.

    Without it there must be a single integer array on the cells, and at most one on the
    facets.

    Raises
    ------
    MeshFileError
        If h5py is missing, the file has no mesh or several, an element is of another
        type, the data is not what the file declares, or the array of the groups is
        missing or not clear.
    """
    file = _File(path)
    try:
        return _read(file, cell_data)
    finally:
        file.close()


def hdf5_files(path: Path) -> list[str]:
    """Return the HDF5 files an XDMF file names, as it writes them, without opening them.

    Raises
    ------
    MeshFileError
        If the file cannot be read or is not XML.
    """
    names = []
    for item in _parse(_File(path)).iter("DataItem"):
        if _format(item) == "HDF":
            name, _, _ = (item.text or "").strip().rpartition(":/")
            names.append(name)
    return list(dict.fromkeys(filter(None, names)))


def _read(file: _File, cell_data: str | None) -> ImportedMesh:
    mesh = ImportedMesh("XDMF")
    grids = _grids(file, mesh)
    own = [g for g in grids if g.find("Geometry") is not None]
    if len(own) != 1:
        names = ", ".join(_name(g) for g in own) or "(none)"
        msg = f"expected one uniform grid with its own geometry, the mesh; found {names}"
        raise file.error(msg)
    [base] = own
    _points(file, base, mesh)
    same: dict[frozenset[int], int] = {}
    if any(_tag(n) == "include" for n in base):
        raise file.error(f"grid {_name(base)} includes other parts of XML, which are not read")
    labels = _elements(file, base, mesh, same)
    if not labels:
        raise file.error("the mesh has no elements")
    arrays = _arrays(file, base, mesh, labels)
    dimension = mesh.dimension
    for grid in grids:
        if grid is not base:
            _shared(file, grid)
            if grid.find("Topology") is None:
                arrays += _arrays(file, grid, mesh, labels)
            else:
                there = _elements(file, grid, mesh, same, dimension)
                arrays += _arrays(file, grid, mesh, there)
    _groups(file, mesh, arrays, dimension, cell_data)
    mesh.data_files.extend(file.data)
    return mesh.check(file.name, len(mesh.points), len(mesh.elements))


def _grids(file: _File, mesh: ImportedMesh) -> list[ElementTree.Element]:
    """Return the uniform grids of the file's domain; time series are skipped."""
    root = _parse(file)
    version = root.get("Version", "")
    if root.tag != "Xdmf" or version.split(".")[0] != "3":
        msg = f"expected an XDMF 3 file, got <{root.tag}> of version {version or '(none)'}"
        raise file.error(msg)
    domains = root.findall("Domain")
    if len(domains) != 1:
        raise file.error(f"expected one Domain, found {len(domains)}")
    grids = []
    for node in domains[0]:
        if node.tag == "Information":
            _skip(mesh, "Information")
        elif node.tag != "Grid":
            raise file.error(f"the Domain has {_tag(node)}, which is not read")
        elif node.get("GridType", "Uniform") == "Uniform":
            grids.append(node)
        elif node.get("GridType") == "Collection" and node.get("CollectionType") == "Temporal":
            _skip(mesh, "time series")
        else:
            kind = node.get("CollectionType") or node.get("GridType")
            msg = f"grid {_name(node)} is a {kind} of grids; write the mesh as one uniform grid"
            raise file.error(msg)
    return grids


def _parse(file: _File) -> ElementTree.Element:
    """Parse the XML; a file that declares entities is refused, and none is fetched."""
    try:
        return parse_xml(file.path.read_bytes())
    except OSError as error:
        msg = f"cannot read {file.name}: {error}"
        raise MeshFileError(msg) from error
    except XmlError as error:
        raise file.error(str(error)) from error


def _points(file: _File, grid: ElementTree.Element, mesh: ImportedMesh) -> None:
    """Read the coordinates of the nodes, numbered from 0."""
    geometry = _one(file, grid, "Geometry")
    kind = (geometry.get("GeometryType") or geometry.get("Type") or "XYZ").upper()
    if kind not in _AXES:
        raise file.error(f"the geometry is of type {kind}; only XY and XYZ are read")
    x = file.read(_one(file, geometry, "DataItem"), "geometry", integers=False)
    if x.ndim != 2 or x.shape[1] != _AXES[kind]:
        raise file.error(f"the geometry is {kind} and its data is {_size(x.shape)}")
    if not np.isfinite(x).all():
        raise file.error("the geometry has a coordinate that is not a finite number")
    for i, row in enumerate(x.tolist()):
        mesh.points[i] = (float(row[0]), float(row[1]), float(row[2]) if len(row) == 3 else 0.0)


def _elements(
    file: _File,
    grid: ElementTree.Element,
    mesh: ImportedMesh,
    same: dict[frozenset[int], int],
    dimension: int | None = None,
) -> list[int]:
    """Add the elements of a grid to the mesh and return their labels, in the grid's order.

    ``dimension`` is that of the mesh, for a grid that numbers its cells or facets: an element
    already in the mesh keeps its label, and a cell that is not there is an error.
    """
    topology = _one(file, grid, "Topology")
    declared = topology.get("NumberOfElements") or topology.get("Dimensions")
    labels: list[int] = []
    for kind, nodes in _rows(file, topology, _name(grid)):
        key = frozenset(nodes)
        label = same.get(key) if dimension is not None else None
        if label is None:
            if dimension is not None and kind.dimension >= dimension:
                msg = f"grid {_name(grid)} has a {kind.name} that is not a cell of the mesh"
                raise file.error(msg)
            label = len(mesh.elements)
            mesh.elements[label] = Element(kind, nodes)
            same.setdefault(key, label)
        labels.append(label)
    if declared is not None and declared.split() != [str(len(labels))]:
        msg = f"grid {_name(grid)} should have {declared} elements and has {len(labels)}"
        raise file.error(msg)
    return labels


def _rows(
    file: _File, topology: ElementTree.Element, grid: str
) -> Iterator[tuple[Simplex, tuple[int, ...]]]:
    """Yield the kind and the nodes of each element of a topology."""
    name = topology.get("TopologyType") or topology.get("Type") or ""
    kind = _KINDS.get(name.lower())
    if kind is None and name.lower() != "mixed":
        raise file.error(f"grid {grid} is of {name or 'no topology type'}; {_ONLY}")
    data = file.read(_one(file, topology, "DataItem"), f"topology of {grid}", integers=True)
    if kind is None:
        yield from _mixed(file, data.ravel().tolist(), grid)
        return
    per_element = topology.get("NodesPerElement", str(data.shape[1]) if data.ndim == 2 else "")
    if per_element != str(kind.nodes) or data.size % kind.nodes:
        msg = f"grid {grid}: a {kind.name} has {kind.nodes} nodes, not {per_element or 'unknown'}"
        raise file.error(msg)
    if data.ndim == 2 and data.shape[1] != kind.nodes:
        raise file.error(f"grid {grid}: a {kind.name} has {kind.nodes} nodes, not {data.shape[1]}")
    for row in data.reshape(-1, kind.nodes).tolist():
        yield kind, tuple(row)


def _mixed(file: _File, data: list[int], grid: str) -> Iterator[tuple[Simplex, tuple[int, ...]]]:
    """Yield the elements of a ``Mixed`` topology: each is its number, then its nodes."""
    at = 0
    while at < len(data):
        kind = _MIXED.get(data[at])
        if kind is None:
            raise file.error(f"grid {grid} has an element of type {data[at]}; {_ONLY}")
        at += 1
        if kind in (VERTEX, LINE):
            if data[at : at + 1] != [kind.nodes]:
                msg = f"grid {grid} has a {kind.name} that does not have {kind.nodes} node(s)"
                raise file.error(msg)
            at += 1
        nodes = tuple(data[at : at + kind.nodes])
        if len(nodes) != kind.nodes:
            raise file.error(f"the topology of {grid} ends inside an element")
        at += kind.nodes
        yield kind, nodes


def _shared(file: _File, grid: ElementTree.Element) -> None:
    """Raise unless a grid without geometry takes that of the mesh, in the same file."""
    links = [n for n in grid if _tag(n) == "include"]
    targets = " ".join(n.get("xpointer", "") for n in links)
    if any(n.get("href") for n in links) or "Geometry" not in targets:
        raise file.error(f"grid {_name(grid)} has no geometry, or takes it from another file")
    if grid.find("Topology") is None and "Topology" not in targets:
        raise file.error(f"grid {_name(grid)} has no topology")


def _arrays(
    file: _File, grid: ElementTree.Element, mesh: ImportedMesh, labels: list[int]
) -> list[_Array]:
    """Return the integer arrays on the elements of a grid; other fields are skipped."""
    arrays = []
    for node in grid:
        tag = _tag(node)
        if tag == "Set":
            why = "a set of the file; number the cells or facets with an integer array instead"
            mesh.unusable[_name(node)] = why
        elif tag == "Attribute":
            item = node.find("DataItem")
            scalar = node.get("AttributeType", "Scalar") == "Scalar"
            on_cells = node.get("Center", "Node") == "Cell"
            if on_cells and scalar and item is not None and file.is_integer(item):
                arrays.append(_Array(_name(node), item, labels))
            else:
                _skip(mesh, "fields that number no cells")
        elif tag in ("Time", "Information"):
            _skip(mesh, tag)
        elif tag not in ("Geometry", "Topology", "include"):
            raise file.error(f"grid {_name(grid)} has {tag}, which is not read")
    return arrays


def _groups(
    file: _File, mesh: ImportedMesh, arrays: list[_Array], dimension: int, wanted: str | None
) -> None:
    """Make the groups of each dimension from the array that numbers its elements."""
    numbers = {id(a): _values(file, a) for a in arrays}
    named = {a.name for a in arrays}
    if wanted is not None and wanted not in named:
        listed = ", ".join(sorted(named)) or "(none)"
        raise file.error(f"there is no integer cell array {wanted}; the file has: {listed}")
    for d in range(dimension, -1, -1):
        there = [a for a in arrays if any(mesh.elements[i].kind.dimension == d for i in a.labels)]
        chosen = [a for a in there if a.name == wanted] or there
        listed = ", ".join(sorted(a.name for a in there)) or "(none)"
        what = "cells" if d == dimension else "facets"
        if len(chosen) > 1 and d >= dimension - 1:
            msg = (
                f"the groups are the values of an integer array on the {what}; name it in "
                f"cell_data, or leave one in the file (it has: {listed})"
            )
            raise file.error(msg)
        if not chosen and d == dimension:
            msg = (
                "the groups are the values of an integer array on the cells, and it has none: "
                "write one that numbers the regions (dolfinx: write_meshtags)"
            )
            raise file.error(msg)
        if len(chosen) == 1:
            [array] = chosen
            for label, value in zip(array.labels, numbers[id(array)], strict=True):
                if mesh.elements[label].kind.dimension == d:
                    mesh.groups.setdefault(str(value), []).append(label)


def _values(file: _File, array: _Array) -> list[int]:
    """Read an array, which must have one number per element."""
    data = file.read(array.item, f"cell array {array.name}", integers=True)
    if data.shape not in ((len(array.labels),), (len(array.labels), 1)):
        msg = f"{array.name} has {_size(data.shape)} values for {len(array.labels)} elements"
        raise file.error(msg)
    return [int(v) for v in data.ravel()]


def _one(file: _File, node: ElementTree.Element, tag: str) -> ElementTree.Element:
    """Return the only child of a kind, once its attributes are understood."""
    found = node.findall(tag)
    if len(found) != 1 or (node.tag != "Grid" and len(node) != 1):
        raise file.error(f"{node.tag} {_name(node)} should have one {tag} and nothing else")
    file.known(found[0])
    return found[0]


def _format(item: ElementTree.Element) -> str:
    return item.get("Format", "XML").upper()


def _number_type(item: ElementTree.Element) -> str:
    return (item.get("NumberType") or item.get("DataType") or "Float").lower()


def _name(node: ElementTree.Element) -> str:
    return node.get("Name") or "(no name)"


def _tag(node: ElementTree.Element) -> str:
    """Return the tag without its namespace, as for ``xi:include``."""
    return str(node.tag).rpartition("}")[2]


def _size(shape: tuple[int, ...]) -> str:
    return " x ".join(map(str, shape)) or "a single number"


def _skip(mesh: ImportedMesh, what: str) -> None:
    mesh.skipped[what] = mesh.skipped.get(what, 0) + 1
