"""The XDMF reader on data written as text, and what it refuses (ADR 0060).

HDF5 data and the files that dolfinx writes are in ``core/tests/integration/test_xdmf_meshes.py``.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from omphys.infrastructure.io.meshes import read_mesh
from omphys.infrastructure.io.meshes.imported import (
    LINE,
    TETRAHEDRON10,
    TRIANGLE,
    VERTEX,
    Element,
    ImportedMesh,
    MeshFileError,
)

DATA = Path(__file__).parents[2] / "data" / "meshes"

XY = (
    '<Geometry GeometryType="XY"><DataItem Dimensions="4 2" Format="XML">'
    "0 0 1 0 1 1 0 1</DataItem></Geometry>"
)
CELLS = (
    '<Topology TopologyType="Triangle" NumberOfElements="2" NodesPerElement="3">'
    '<DataItem Dimensions="2 3" NumberType="Int" Format="XML">0 1 2 0 2 3</DataItem></Topology>'
)
FACETS = (
    '<Topology TopologyType="PolyLine" NumberOfElements="2" NodesPerElement="2">'
    '<DataItem Dimensions="2 2" NumberType="Int">0 3 2 1</DataItem></Topology>'
)
SHARED = (
    '<xi:include xmlns:xi="https://www.w3.org/2001/XInclude" '
    'xpointer="xpointer(/Xdmf/Domain/Grid/Geometry)" />'
)


def _array(name: str, values: str, kind: str = "Int", center: str = "Cell") -> str:
    size = len(values.split())
    return (
        f'<Attribute Name="{name}" AttributeType="Scalar" Center="{center}">'
        f'<DataItem Dimensions="{size} 1" NumberType="{kind}">{values}</DataItem></Attribute>'
    )


MESH = f'<Grid Name="mesh" GridType="Uniform">{XY}{CELLS}</Grid>'
CELL_TAGS = f'<Grid Name="ct">{SHARED}{CELLS}{_array("ct", "5 6")}</Grid>'
FACET_TAGS = f'<Grid Name="ft">{SHARED}{FACETS}{_array("ft", "11 12")}</Grid>'
SERIES = '<Grid Name="T" GridType="Collection" CollectionType="Temporal"><Grid /></Grid>'


def _read(
    folder: Path, body: str, cell_data: str | None = None, head: str = "", version: str = "3.0"
) -> ImportedMesh:
    path = folder / "m.xdmf"
    text = f'{head}<Xdmf Version="{version}"><Domain>{body}</Domain></Xdmf>'
    path.write_text(text, encoding="utf-8")
    return read_mesh(path, cell_data)


def test_a_mixed_grid_with_one_array_for_cells_and_facets() -> None:
    """The file is as meshio writes it."""
    mesh = read_mesh(DATA / "plate.xdmf", "material")
    assert mesh.points[5] == (2.0, 1.0, 0.0)
    assert mesh.elements[2] == Element(TRIANGLE, (1, 5, 2))
    assert mesh.elements[4] == Element(LINE, (3, 0))
    assert mesh.groups == {"1": [0, 1], "2": [2, 3], "11": [4], "12": [5]}
    assert mesh.skipped == {"fields that number no cells": 1}
    with pytest.raises(MeshFileError, match=r"name it in cell_data.*material, partition"):
        read_mesh(DATA / "plate.xdmf")


def test_grids_that_number_the_cells_and_the_facets(tmp_path: Path) -> None:
    """The grids are as dolfinx writes them; the document type is not fetched."""
    head = '<?xml version="1.0"?>\n<!DOCTYPE Xdmf SYSTEM "Xdmf.dtd" []>\n'
    mesh = _read(tmp_path, MESH + CELL_TAGS + FACET_TAGS + SERIES, head=head)
    assert len(mesh.elements) == 4
    assert mesh.groups == {"5": [0], "6": [1], "11": [2], "12": [3]}
    assert mesh.skipped == {"time series": 1}


def test_some_of_the_cells_in_another_order(tmp_path: Path) -> None:
    """A grid of tags has only the cells with a number; they are found by their nodes."""
    one = CELLS.replace('"2"', '"1"').replace("2 3", "1 3", 1).replace("0 1 2 0 2 3", "0 2 3")
    mesh = _read(tmp_path, f'{MESH}<Grid Name="ct">{SHARED}{one}{_array("ct", "7")}</Grid>')
    assert mesh.groups == {"7": [1]}


def test_cell_data_chooses_where_there_are_several(tmp_path: Path) -> None:
    other = CELL_TAGS.replace('"ct"', '"part"').replace("5 6", "0 0")
    mesh = _read(tmp_path, MESH + CELL_TAGS + other + FACET_TAGS, "ct")
    assert mesh.groups == {"5": [0], "6": [1], "11": [2], "12": [3]}


def test_points_and_second_order_cells(tmp_path: Path) -> None:
    points = " ".join(f"{i} 0 0" for i in range(10))
    nodes = " ".join(map(str, range(10)))
    body = (
        f'<Grid><Geometry GeometryType="XYZ"><DataItem Dimensions="10 3">{points}</DataItem>'
        '</Geometry><Topology TopologyType="Mixed" NumberOfElements="2">'
        f'<DataItem Dimensions="14" NumberType="Int">38 {nodes} 1 1 4</DataItem></Topology>'
        f"{_array('a', '1 2')}</Grid>"
    )
    mesh = _read(tmp_path, body)
    assert mesh.elements[0] == Element(TETRAHEDRON10, tuple(range(10)))
    assert mesh.elements[1] == Element(VERTEX, (4,))


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (MESH, "an integer array on the cells, and it has none"),
        (MESH + CELL_TAGS + MESH, "one uniform grid with its own geometry, the mesh; found mesh"),
        (SERIES, r"found \(none\)"),
        (MESH + CELL_TAGS.replace("0 1 2 0 2 3", "0 1 2 0 1 3"), "not a cell of the mesh"),
        (MESH + CELL_TAGS.replace("5 6", "5 6 7"), "should have 2 numbers and has 3"),
        (MESH + CELL_TAGS.replace(SHARED, ""), "has no geometry, or takes it from another file"),
        (
            MESH + CELL_TAGS.replace("xpointer=", 'href="other.xdmf" xpointer='),
            "takes it from another file",
        ),
        (MESH.replace('"Uniform"', '"Tree"'), "is a Tree of grids"),
        (
            MESH.replace('"Uniform"', '"Collection" CollectionType="Spatial"'),
            "is a Spatial of grids",
        ),
        (MESH.replace('"Triangle"', '"Quadrilateral"'), "is of Quadrilateral; only points"),
        (MESH.replace('"Triangle"', '"Mixed"'), "an element of type 0; only points"),
        (MESH.replace('NumberOfElements="2"', 'NumberOfElements="3"'), "should have 3 elements"),
        (MESH.replace("<Topology ", '<Topology BaseOffset="1" '), "Topology has BaseOffset"),
        (MESH.replace("0 1 2 0 2 3", "0 1 2 0 2"), "should have 6 numbers and has 5"),
        (MESH.replace("0 1 2 0 2 3", "0 1 2 0 2 x"), "something that is not a number"),
        (MESH.replace('"2 3"', '"3 2"'), "a triangle has 3 nodes, not 2"),
        (MESH.replace('"XY"', '"ORIGIN_DXDY"'), "only XY and XYZ are read"),
        (MESH.replace('"XY"', '"XYZ"'), "the geometry is XYZ and its data is 4 x 2"),
        (MESH.replace("0 0 1 0", "0 nan 1 0"), "not a finite number"),
        (MESH.replace('"XML"', '"Binary"'), "is in format Binary; write it as HDF5 or XML"),
        (
            MESH.replace('Dimensions="4 2"', 'ItemType="HyperSlab" Dimensions="4 2"'),
            "is computed from other data",
        ),
        ("<DataItem />" + MESH, "the Domain has DataItem, which is not read"),
        (
            MESH + CELL_TAGS.replace("0 1 2 0 2 3", "0 1 2 0 2 9"),
            "not a cell of the mesh",
        ),
        (
            MESH.replace("0 1 2 0 2 3", "0 1 2 0 2 9") + CELL_TAGS.replace("2 3<", "2 9<"),
            "element 1 has node 9, which is not in the file",
        ),
    ],
)
def test_what_is_refused(tmp_path: Path, body: str, message: str) -> None:
    with pytest.raises(MeshFileError, match=message):
        _read(tmp_path, body)


def test_an_unknown_array_is_named(tmp_path: Path) -> None:
    with pytest.raises(MeshFileError, match="no integer cell array x; the file has: ct, ft"):
        _read(tmp_path, MESH + CELL_TAGS + FACET_TAGS, "x")
    real = CELL_TAGS.replace('NumberType="Int">5', 'NumberType="Float">5')
    with pytest.raises(MeshFileError, match=r"no integer cell array ct; the file has: \(none\)"):
        _read(tmp_path, MESH + real, "ct")


def test_a_set_gives_no_group(tmp_path: Path) -> None:
    body = MESH + CELL_TAGS.replace("</Grid>", '<Set Name="hot" SetType="Face" /></Grid>')
    assert "a set of the file" in _read(tmp_path, body).unusable["hot"]


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
@pytest.mark.parametrize("entity", ['a "5 6"', 'a SYSTEM "secret.txt"', '% a "x"'])
def test_entities_are_refused(tmp_path: Path, entity: str, encoding: str) -> None:
    text = (
        f'<?xml version="1.0" encoding="{encoding}"?><!DOCTYPE Xdmf [<!ENTITY {entity}>]>'
        f'<Xdmf Version="3.0"><Domain>{MESH}{CELL_TAGS}</Domain></Xdmf>'
    )
    (tmp_path / "m.xdmf").write_text(text, encoding=encoding)
    with pytest.raises(MeshFileError, match="declares XML entities"):
        read_mesh(tmp_path / "m.xdmf")


def test_other_files_are_refused(tmp_path: Path) -> None:
    with pytest.raises(
        MeshFileError, match=r"expected an XDMF 3 file, got <Xdmf> of version 2\.0"
    ):
        _read(tmp_path, MESH, version="2.0")
    (tmp_path / "m.xdmf").write_text("<Xdmf", encoding="utf-8")
    with pytest.raises(MeshFileError, match="it is not XML, or it is damaged"):
        read_mesh(tmp_path / "m.xdmf")
    with pytest.raises(MeshFileError, match=r"cannot read none\.xdmf"):
        read_mesh(tmp_path / "none.xdmf")


@pytest.mark.parametrize(
    ("place", "message"),
    [
        ("m.h5:/mesh/x", "reading m.xdmf needs h5py: install it"),
        ("none.h5:/mesh/x", "its data file none.h5 is missing"),
        ("../m.h5:/mesh/x", "outside the folder of the file"),
        ("m.h5", "expected HDF5 data as file.h5:/path"),
        ("m.h5:/mesh/x|0 0:1 1:4 2", "expected HDF5 data as file.h5:/path"),
    ],
)
def test_hdf5_data_that_cannot_be_reached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, place: str, message: str
) -> None:
    (tmp_path / "in").mkdir()
    for folder in (tmp_path, tmp_path / "in"):
        (folder / "m.h5").write_bytes(b"")
    monkeypatch.setitem(sys.modules, "h5py", None)
    body = MESH.replace('"XML">0 0 1 0 1 1 0 1<', f'"HDF">{place}<')
    with pytest.raises(MeshFileError, match=message):
        _read(tmp_path / "in", body)
