"""The Nastran bulk-data reader: field formats, properties, and what it refuses (ADR 0060)."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.infrastructure.io.meshes import read_mesh
from omphys.infrastructure.io.meshes.imported import (
    LINE,
    TETRAHEDRON,
    TETRAHEDRON10,
    TRIANGLE,
    TRIANGLE6,
    Element,
    MeshFileError,
)
from omphys.infrastructure.io.meshes.nastran import parse_nastran

DATA = Path(__file__).parents[2] / "data" / "meshes"

GRIDS = "".join(f"GRID,{i},,{i}.,0.,0.\n" for i in range(1, 11))  # lines 1 to 10


def _small(*fields: object) -> str:
    return "".join(str(f).ljust(8) for f in fields).rstrip() + "\n"


def _large(name: str, *fields: object) -> str:
    return name.ljust(8) + "".join(str(f).ljust(16) for f in fields).rstrip() + "\n"


def test_the_hand_written_file() -> None:
    """The three formats in one file, defaults, and text around the bulk data."""
    mesh = read_mesh(DATA / "plate.bdf")
    assert mesh.points == {
        10: (0.0, 0.0, 0.0),
        20: (1.0, 0.0, 0.0),
        30: (1.0, 1.0, 0.0),
        40: (0.0, 1.0, 0.0),
        50: (2.0, 0.0, 0.0),
        60: (2.0, 1.0, 0.0),
    }
    assert mesh.groups == {"1": [1, 2], "2": [7, 5], "11": [11], "12": [12]}
    assert mesh.elements[1] == Element(TRIANGLE, (10, 20, 30))
    assert mesh.elements[2] == Element(TRIANGLE, (10, 30, 40))
    assert mesh.elements[11] == Element(LINE, (40, 10))
    assert mesh.skipped == {"PSHELL": 2, "MAT1": 1, "CORD2R": 1, "FORCE": 1}


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1.5-3", 1.5e-3),
        ("-.5+2", -50.0),
        ("+1.5", 1.5),
        ("-1.5", -1.5),
        ("7.E-1", 0.7),
        ("7.d-1", 0.7),
        ("-7.-1", -0.7),
        ("", 0.0),
    ],
)
def test_reals(text: str, value: float) -> None:
    for line in (f"GRID,1,,{text},0.,0.", _small("GRID", 1, "", text)):
        mesh = parse_nastran(line + "\nGRID,2,,9.,0.,0.\nCROD,1,1,1,2\n", "t.bdf")
        assert mesh.points[1] == (value, 0.0, 0.0)


SECOND = Element(TETRAHEDRON10, tuple(range(1, 11)))


@pytest.mark.parametrize(
    "card",
    [
        "CTETRA,1,3,1,2,3,4,5,6\n,7,8,9,10\n",
        "CTETRA,1,3,1,2,3,4,5,6,+A\n+A,7,8,9,10\n",
        _small("CTETRA", 1, 3, 1, 2, 3, 4, 5, 6) + _small("", 7, 8, 9, 10),
        _small("CTETRA", 1, 3, 1, 2, 3, 4, 5, 6, "+A") + _small("+A", 7, 8, 9, 10),
        _small("CTETRA", 1, 3, 1, 2, 3, 4, 5, 6, "+") + _small("+", 7, 8, 9, 10),
        _large("CTETRA*", 1, 3, 1, 2) + _large("*", 3, 4, 5, 6) + _large("*", 7, 8, 9, 10),
        _small("CTETRA", 1, 3, 1, 2, 3, 4, 5, 6) + _large("*", 7, 8, 9, 10),
        _large("CTETRA*", 1, 3, 1, 2) + _large("*", 3, 4, 5, 6) + "$ between\n\n,7,8,9,10\n",
    ],
)
def test_second_order_over_continuation_lines(card: str) -> None:
    mesh = parse_nastran(GRIDS + card, "t.bdf")
    assert mesh.elements == {1: SECOND}
    assert mesh.groups == {"3": [1]}


def test_blank_fields_and_what_follows_the_nodes() -> None:
    text = "CTRIA3,1,,1,2,3,30.\nCTRIA6,2,4,1,2,3,5,6,7,30.\nCTETRA,3,4,1,2,3,4\n,,,\n"
    mesh = parse_nastran(GRIDS + text, "t.bdf")
    assert mesh.elements == {
        1: Element(TRIANGLE, (1, 2, 3)),
        2: Element(TRIANGLE6, (1, 2, 3, 5, 6, 7)),
        3: Element(TETRAHEDRON, (1, 2, 3, 4)),
    }
    assert mesh.groups == {"1": [1], "4": [2, 3]}  # without PID, the number of the element


def test_a_default_coordinate_system_that_is_the_basic_one() -> None:
    mesh = parse_nastran("GRDSET,,0,,,,0,3\n" + GRIDS + "CROD,1,1,1,2\n", "t.bdf")
    assert len(mesh.points) == 10


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("GRID,11,5,1.,90.,0.\n", "line 11: grid point 11 is in coordinate system 5"),
        ("GRDSET,,5\n", "line 11: GRDSET puts the grid points in coordinate system 5"),
        ("GRID,1,,0.,0.,0.\n", "line 11: grid point 1 is defined twice"),
        ("GRID,x\n", "line 11: GRID has a field that is not a number"),
        ("GRID,*(1),=,*(0.1),==\n", "line 11: grid point"),
        ("INCLUDE 'more.bdf'\n", "line 11: INCLUDE is not known here"),
        ("include 'more.bdf'\n", "line 11: INCLUDE is not known here"),
        ("CHEXA,1,1,1,2,3,4,5,6\n,7,8\n", "line 11: CHEXA is not known here"),
        ("CTRIAX6,1,1,1,2,3,4,5,6\n", "line 11: CTRIAX6 is not known here"),
        ("RBE2,1,1,123,2,3\n", "line 11: RBE2 is not known here"),
        ("SPOINT,20\n", "line 11: SPOINT is not known here"),
        ("CTRIA3,1,1,1,2\n", "line 11: CTRIA3 1: a triangle needs 3 grid points, not 2"),
        ("CTETRA,1,1,1,2,3,4,5\n", "a second-order tetrahedron needs 10 grid points, not 5"),
        ("CROD,1,1,1,2\nCROD,1,1,2,3\n", "line 12: element 1 is defined twice"),
        ("CROD,1,1,1,99\n", "element 1 has node 99, which is not in the file"),
        ("CROD,1,1,1,1\n", "element 1 has the same node twice"),
        ("CTETRA,1,1,1,2,3,4,5,6,+A\n+B,7,8,9,10\n", "line 12: it continues a card that is not"),
        ("CTETRA,1,1,1,2,3,4,5,6,7,8,9,10\n", "line 11: a line of 13 fields"),
    ],
)
def test_what_could_change_the_mesh_is_refused_with_its_line(text: str, message: str) -> None:
    with pytest.raises(MeshFileError, match=message):
        parse_nastran(GRIDS + text, "t.bdf")


def test_data_of_another_file_is_refused_before_the_bulk_data_too() -> None:
    with pytest.raises(MeshFileError, match="line 1: INCLUDE takes data from another file"):
        parse_nastran("INCLUDE 'a.bdf'\nBEGIN BULK\n" + GRIDS, "t.bdf")
    with pytest.raises(MeshFileError, match="line 1: it continues"):
        parse_nastran(",7,8\n", "t.bdf")
    with pytest.raises(MeshFileError, match="has no nodes"):
        parse_nastran("BEGIN BULK\nENDDATA\n" + GRIDS, "t.bdf")
