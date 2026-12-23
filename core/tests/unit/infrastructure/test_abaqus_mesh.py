"""The Abaqus input-file reader: sets, surfaces, and what it refuses with its line (ADR 0060)."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.infrastructure.io.meshes import read_mesh
from omphys.infrastructure.io.meshes.abaqus import parse_abaqus
from omphys.infrastructure.io.meshes.imported import (
    TETRAHEDRON10,
    TRIANGLE,
    Element,
    MeshFileError,
)

DATA = Path(__file__).parents[2] / "data" / "meshes"

TETS = """\
*NODE
1, 0, 0, 0
2, 1, 0, 0
3, 0, 1, 0
4, 0, 0, 1
5, 1, 1, 1
*ELEMENT, TYPE=C3D4, ELSET=body
1, 1, 2, 3, 4
2, 2, 5, 3, 4
"""


def test_the_hand_written_file() -> None:
    """One part, sets over several blocks, node sets, internal sets, surfaces and a step."""
    mesh = read_mesh(DATA / "plate.inp")
    assert len(mesh.points) == 6
    assert mesh.points[60] == (2.0, 1.0, 0.0)
    assert mesh.elements[2] == Element(TRIANGLE, (10, 30, 40))
    assert {name: sorted(labels) for name, labels in mesh.groups.items()} == {
        "Steel": [1, 2],
        "Copper": [5, 7],
        "Everything": [1, 2, 5, 7],
    }
    assert mesh.surfaces == {"Hot": [(2, 2)], "Cold": [(5, 1)]}
    assert mesh.elements[2].facet(2) == (40, 10)
    assert set(mesh.unusable) == {"Corner", "Rest"}
    assert "node set" in mesh.unusable["Corner"]
    assert "line 44 gives no face" in mesh.unusable["Rest"]
    assert mesh.skipped == {
        "*HEADING": 1,
        "*SOLID SECTION": 1,
        "*MATERIAL": 1,
        "*CONDUCTIVITY": 1,
        "*STEP": 1,
    }


def test_faces_of_tetrahedra_follow_the_numbering_of_the_format() -> None:
    faces = "".join(f"*SURFACE, NAME=s{i}\n1, S{i}\n" for i in (1, 2, 3, 4))
    mesh = parse_abaqus(TETS + faces, "t.inp")
    found = {
        name: set(mesh.elements[label].facet(face))
        for name, [(label, face)] in mesh.surfaces.items()
    }
    assert found == {"s1": {1, 2, 3}, "s2": {1, 4, 2}, "s3": {2, 4, 3}, "s4": {3, 4, 1}}


def test_the_middle_nodes_of_a_curved_facet() -> None:
    element = Element(TETRAHEDRON10, tuple(range(1, 11)))
    # middle nodes: 5 (1-2), 6 (2-3), 7 (3-1), 8 (1-4), 9 (2-4), 10 (3-4)
    assert element.facet(0) == (1, 2, 3, 5, 6, 7)
    assert element.facet(2) == (2, 4, 3, 9, 10, 6)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("*TIE, NAME=glue\na, b\n", r"line 10: \*TIE is not known here"),
        ("*NGEN\n1, 5, 1\n", r"line 10: \*NGEN is not known here"),
        ("*INCLUDE, INPUT=more.inp\n", r"line 10: \*INCLUDE takes data from another file"),
        ("*ELSET, ELSET=a, INPUT=x\n", r"line 10: \*ELSET takes data from another file"),
        ("*ELEMENT, TYPE=C3D8\n", "line 10: elements of type C3D8 are not lines"),
        ("*ELEMENT, TYPE=C3D4\n3, 1, 2, 3\n", "line 11: an element C3D4 has 4 nodes, not 3"),
        ("*ELEMENT, TYPE=C3D4\n3, 1, 2, 3,\n", "line 11: element 3 is not complete"),
        ("*ELEMENT, TYPE=C3D4\n2, 1, 2, 3, 4\n", "line 11: element 2 is defined twice"),
        ("*ELEMENT, TYPE=C3D4\n3, 1, 2, 3, 9\n", "element 3 has node 9, which is not"),
        ("*ELEMENT, TYPE=C3D4\n3, 1, 2, 3, 3\n", "element 3 has the same node twice"),
        ("*NODE\n1, 0, 0, 0\n", "line 11: node 1 is defined twice"),
        ("*NODE\n6, 0, x, 0\n", "line 11: node 6 has a coordinate that is not a number"),
        ("*NODE, SYSTEM=C\n", "line 10: only rectangular"),
        ("*ELSET, ELSET=a\n9\n", "line 11: element 9 of a set is not in the file"),
        ("*ELSET, ELSET=a\nb\n", "line 11: element set b is not in the file"),
        ("*ELSET, ELSET=a\na\n", "line 11: element set a contains itself"),
        ("*ELSET, ELSET=a, GENERATE\n1, 2, 0\n", "line 11: GENERATE needs"),
        ("*PART, NAME=a\n*PART, NAME=b\n", "line 11: a second part is not read"),
        ("*INSTANCE, NAME=a\n1., 0., 0.\n", "line 10: an instance that is moved"),
        ("*INSTANCE, NAME=a\n*INSTANCE, NAME=b\n", "line 11: a second instance"),
    ],
)
def test_what_could_change_the_mesh_is_refused_with_its_line(text: str, message: str) -> None:
    with pytest.raises(MeshFileError, match=message):
        parse_abaqus(TETS + text, "t.inp")


def test_an_empty_file_and_one_without_elements_are_refused() -> None:
    with pytest.raises(MeshFileError, match="no nodes"):
        parse_abaqus("", "t.inp")
    with pytest.raises(MeshFileError, match="no elements"):
        parse_abaqus("*NODE\n1, 0, 0\n", "t.inp")
    with pytest.raises(MeshFileError, match="second-order lines"):
        parse_abaqus("*NODE\n1,0\n2,1\n3,2\n*ELEMENT, TYPE=T3D3\n1,1,2,3\n", "t.inp")


def test_a_name_of_a_set_and_of_a_surface_is_no_group() -> None:
    mesh = parse_abaqus(TETS + "*SURFACE, NAME=BODY\n1, S1\n", "t.inp")
    assert "body" not in mesh.groups
    assert "BODY" not in mesh.surfaces
    assert "both" in mesh.unusable["BODY"]


def test_lines_may_end_with_a_comma() -> None:
    mesh = parse_abaqus("*NODE\n1,0,0,\n2,1,0,\n3,0,1,\n*ELEMENT,TYPE=S3R\n1,1,2,3,\n", "t.inp")
    assert len(mesh.points) == 3
    assert mesh.elements == {1: Element(TRIANGLE, (1, 2, 3))}
