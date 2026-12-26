"""Meshes of other programs put into Gmsh (ADR 0060); those of dolfinx: ``test_xdmf_meshes.py``.

- A mesh written by Gmsh to each format has, once read, the same cells, regions and
  boundaries as the ``.msh`` of the same mesh, node by node, for orders 1 and 2.
- The files written by hand (``core/tests/data/meshes``) give the groups they describe.
- What does not fit is refused with the key of the model file.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.gmsh.imported import load_imported
from omphys.infrastructure.gmsh.meshfile import GmshMeshFileReader, mesh_groups
from omphys.infrastructure.io.meshes import read_mesh
from omphys.interfaces.api import validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")  # first: the unit runners have gmsh without its libraries
gmsh = pytest.importorskip("gmsh")
pytest.importorskip("vtkmodules")

DATA = Path(__file__).parents[1] / "data" / "meshes"

Content = dict[tuple[int, str], set[frozenset[tuple[float, ...]]]]


@pytest.fixture
def session() -> Any:
    """Gmsh, started for the test."""
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    yield gmsh
    gmsh.finalize()


def _content(near: Any = None) -> Content:
    """Elements of each physical group of the current model, each as the places of its nodes.

    With ``near``, an array of points, the places are those of the nearest of them, which must
    be within 1e-8: a file with few digits then compares with the mesh it was written from.
    """
    tags, x, _ = gmsh.model.mesh.getNodes()
    x = x.reshape(-1, 3)
    if near is not None:
        distance = ((x[:, None, :] - near[None, :, :]) ** 2).sum(axis=2) ** 0.5
        assert distance.min(axis=1).max() < 1e-8
        x = near[distance.argmin(axis=1)]
    places = {int(t): tuple(round(float(c), 9) for c in x[i]) for i, t in enumerate(tags)}
    content: Content = {}
    for dim, tag in gmsh.model.getPhysicalGroups():
        name = gmsh.model.getPhysicalName(dim, tag)
        elements = content.setdefault((dim, name), set())
        for entity in gmsh.model.getEntitiesForPhysicalGroup(dim, tag):
            for kind, _, nodes in zip(*gmsh.model.mesh.getElements(dim, entity), strict=True):
                n = gmsh.model.mesh.getElementProperties(kind)[3]
                elements |= {
                    frozenset(places[int(k)] for k in nodes[i : i + n])
                    for i in range(0, len(nodes), n)
                }
    return content


def _two_solids(order: int) -> dict[str, int]:
    """A cylinder on a box, meshed; return the number of each named group."""
    occ = gmsh.model.occ
    occ.addBox(-1, -1, 0, 2, 2, 1)
    occ.addCylinder(0, 0, 1, 0, 0, 1, 0.7)
    occ.fragment([(3, 1)], [(3, 2)])
    occ.synchronize()
    solids = sorted((occ.getCenterOfMass(3, t)[2], t) for _, t in gmsh.model.getEntities(3))
    faces = {round(occ.getCenterOfMass(2, t)[2], 6): t for _, t in gmsh.model.getEntities(2)}
    groups = {"base": solids[0][1], "top": solids[1][1], "hot": faces[0.0], "cold": faces[2.0]}
    for name, entity in groups.items():
        dim = 3 if name in ("base", "top") else 2
        groups[name] = gmsh.model.addPhysicalGroup(dim, [entity], name=name)
    gmsh.option.setNumber("Mesh.MeshSizeMax", 0.8)
    gmsh.model.mesh.generate(3)
    gmsh.model.mesh.setOrder(order)
    return groups


def _positive() -> bool:
    """Whether every cell has its nodes in Gmsh's order, middle ones on their edges."""
    for kind in gmsh.model.mesh.getElementTypes(3):
        points, _ = gmsh.model.mesh.getIntegrationPoints(kind, "Gauss4")
        _, determinants, _ = gmsh.model.mesh.getJacobians(kind, points)
        if min(determinants) <= 0:
            return False
    return True


@pytest.mark.parametrize("order", [1, 2])
def test_the_same_mesh_from_every_format(session: Any, tmp_path: Path, order: int) -> None:
    from vtkmodules.vtkIOLegacy import vtkUnstructuredGridReader
    from vtkmodules.vtkIOXML import vtkXMLUnstructuredGridWriter

    numbers = _two_solids(order)
    expected = _content()
    points = gmsh.model.mesh.getNodes()[1].reshape(-1, 3)
    cells = {key: len(found) for key, found in expected.items()}
    assert set(cells) == {(3, "base"), (3, "top"), (2, "hot"), (2, "cold")}
    gmsh.write(str(tmp_path / "m.inp"))
    gmsh.option.setNumber("Mesh.SaveElementTagType", 2)  # the number of the physical group
    gmsh.option.setNumber("Mesh.BdfFieldFormat", 2)  # large fields; the others have fewer digits
    gmsh.write(str(tmp_path / "m.bdf"))
    gmsh.option.setNumber("Mesh.SaveAll", 1)
    gmsh.write(str(tmp_path / "m.vtk"))
    reader, writer = vtkUnstructuredGridReader(), vtkXMLUnstructuredGridWriter()
    reader.ReadAllScalarsOn()
    reader.SetFileName(str(tmp_path / "m.vtk"))
    writer.SetInputConnection(reader.GetOutputPort())
    writer.SetFileName(str(tmp_path / "m.vtu"))
    assert writer.Write() == 1

    for file in ("m.inp", "m.bdf", "m.vtk", "m.vtu"):
        gmsh.clear()
        load_imported(gmsh, tmp_path / file, 3)
        found = _content(points)
        for (dim, name), elements in expected.items():
            group = name if file == "m.inp" else str(numbers[name])
            assert found[dim, group] == elements, (file, name)
        assert _positive(), file


@pytest.mark.parametrize(
    ("order", "fields"), [(1, 0), (1, 1), (1, 2), (2, 0), (2, 1)], ids=lambda v: str(v)
)
def test_nastran_as_gmsh_reads_it(session: Any, tmp_path: Path, order: int, fields: int) -> None:
    """Free, small and large fields: the same labels, places, nodes and properties.

    Gmsh's own reader is right for these files (not for order 2 in large fields).
    """
    _two_solids(order)
    gmsh.option.setNumber("Mesh.BdfFieldFormat", fields)
    gmsh.write(str(tmp_path / "m.bdf"))
    ours = read_mesh(tmp_path / "m.bdf")
    gmsh.clear()
    gmsh.open(str(tmp_path / "m.bdf"))
    tags, x, _ = gmsh.model.mesh.getNodes()
    assert {int(t) for t in tags} == set(ours.points)
    for i, tag in enumerate(tags):
        assert ours.points[int(tag)] == pytest.approx(tuple(x[3 * i : 3 * i + 3]), abs=1e-12)
    seen = 0
    for dim, entity in gmsh.model.getEntities():
        for kind, labels, nodes in zip(*gmsh.model.mesh.getElements(dim, entity), strict=True):
            n = gmsh.model.mesh.getElementProperties(kind)[3]
            for i, label in enumerate(labels):
                there = [int(k) for k in nodes[n * i : n * (i + 1)]]
                if n == 10:  # Gmsh has the last two middle nodes the other way round
                    there[8:] = there[:7:-1]
                assert ours.elements[int(label)].nodes == tuple(there)
                assert int(label) in ours.groups[str(entity)]
                seen += 1
    assert seen == len(ours.elements)


@pytest.mark.parametrize(
    ("file", "names"),
    [
        ("plate.inp", ("Steel", "Copper", "Hot", "Cold")),
        ("plate.bdf", ("1", "2", "11", "12")),
        ("plate.vtk", ("1", "2", "11", "12")),
        ("plate.vtu", ("1", "2", "11", "12")),
        ("plate.xdmf", ("1", "2", "11", "12")),  # written by meshio 5.3.5, as text
    ],
)
def test_files_written_by_hand(session: Any, file: str, names: tuple[str, ...]) -> None:
    load_imported(gmsh, DATA / file, 2, None if file in ("plate.inp", "plate.bdf") else "material")
    found = _content()
    o, a, b, c, d, e = [
        (float(x), float(y), 0.0) for x, y in ((0, 0), (1, 0), (1, 1), (0, 1), (2, 0), (2, 1))
    ]
    steel, copper, hot, cold = names
    assert found[2, steel] == {frozenset((o, a, b)), frozenset((o, b, c))}
    assert found[2, copper] == {frozenset((a, e, b)), frozenset((a, d, e))}
    assert found[1, hot] == {frozenset((o, c))}
    assert found[1, cold] == {frozenset((d, e))}
    if file == "plate.inp":
        assert found[2, "Everything"] == found[2, steel] | found[2, copper]


def test_the_groups_are_listed() -> None:
    listed = {(g.dim, g.name, g.elements) for g in mesh_groups(DATA / "plate.inp")}
    assert listed == {
        (2, "Steel", 2),
        (2, "Copper", 2),
        (2, "Everything", 4),
        (1, "Hot", 1),
        (1, "Cold", 1),
    }
    with pytest.raises(SimulationError, match=r"cell_data \(the file has: material, partition\)"):
        mesh_groups(DATA / "plate.vtk")
    assert len(mesh_groups(DATA / "plate.vtk", "material")) == 4


MODEL = """\
schema_version: 1
name: plate
geometry: {space: SPACE, regions: [steel, copper], boundaries: [hot, cold]}
materials:
  m: {regions: [steel, copper], properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [hot], temperature: 100 degC}
      - {type: temperature, boundaries: [cold], temperature: 0 degC}
studies:
  main: {steps: [{type: stationary}]}
"""
SOURCE: dict[str, Any] = {
    "mesh": "plate.inp",
    "unit": "mm",
    "regions": {"steel": "Steel", "copper": "Copper"},
    "boundaries": {"hot": "Hot", "cold": "Cold"},
}


@pytest.fixture
def build(session: Any, tmp_path: Path) -> Callable[..., Any]:
    """Build the plan of a source, with Gmsh alone, and return its report."""

    def run(source: dict[str, Any], folder: Path = DATA, space: str = "2d") -> Any:
        path = tmp_path / "model.yaml"
        path.write_text(MODEL.replace("SPACE", space), encoding="utf-8")
        model = validate(path).model
        assert model is not None
        return GmshMeshFileReader().plan(model, source, folder).build(gmsh, 2)

    return run


def test_the_report_says_what_was_read_and_skipped(build: Callable[..., Any]) -> None:
    report = build(SOURCE)
    assert (report["nodes"], report["elements"]) == (6, 4)
    assert report["format"] == "Abaqus input file"
    assert report["skipped"]["*STEP"] == 1
    assert set(report["unusable"]) == {"Corner", "Rest"}
    assert report["regions"]["copper"] == {"groups": ["Copper"], "cells": 2}


@pytest.mark.parametrize(
    ("change", "space", "message", "location"),
    [
        ({"boundaries": {"hot": "Corner"}}, "2d", "no group Corner: a node set", "boundaries.hot"),
        ({"boundaries": {"hot": "Rest"}}, "2d", "no group Rest: line 44", "boundaries.hot"),
        ({"regions": {"steel": "Iron"}}, "2d", "no physical group Iron", "regions.steel"),
        ({"regions": {"steel": "Everything", "copper": "Copper"}}, "2d", "in both", "regions"),
        ({"regions": {"steel": "Steel", "copper": "Steel"}}, "2d", "in both", "regions.copper"),
        ({}, "3d", "elements of dimension 2, and the model's space needs 3", "mesh"),
        ({"mesh": "plate.vtk", "cell_data": "x"}, "2d", "no integer cell array x", "cell_data"),
        ({"mesh": "plate.vtk"}, "2d", "it in cell_data", "mesh"),
    ],
)
def test_what_does_not_fit_is_located(
    build: Callable[..., Any], change: dict[str, Any], space: str, message: str, location: str
) -> None:
    with pytest.raises(SimulationError, match=message) as caught:
        build({**SOURCE, **change}, space=space)
    assert ".".join(map(str, caught.value.location)).startswith(f"geometry.source.{location}")


def _write(tmp_path: Path, name: str, old: str, new: str) -> None:
    text = (DATA / name).read_text(encoding="utf-8")
    assert old in text
    (tmp_path / name).write_text(text.replace(old, new, 1), encoding="utf-8")


def test_a_plate_out_of_the_plane_is_refused(build: Callable[..., Any], tmp_path: Path) -> None:
    _write(tmp_path, "plate.inp", "2.,   0.,  0.", "2.,   0.,  0.5")
    with pytest.raises(SimulationError, match=r"must have z = 0; it goes from 0 to 0\.5"):
        build(SOURCE, tmp_path)


def test_the_same_cell_twice_is_refused(build: Callable[..., Any], tmp_path: Path) -> None:
    _write(tmp_path, "plate.inp", " 5, 20, 50, 60", " 5, 20, 50, 60\n 6, 60, 20, 50")
    with pytest.raises(SimulationError, match="elements 5 and 6 are the same cell twice"):
        build(SOURCE, tmp_path)


def test_a_boundary_inside_the_cells_is_refused(build: Callable[..., Any], tmp_path: Path) -> None:
    _write(tmp_path, "plate.vtk", "\n2 3 0\n", "\n2 3 1\n")
    source = {
        "mesh": "plate.vtk",
        "unit": "mm",
        "cell_data": "material",
        "regions": {"steel": "1", "copper": "2"},
        "boundaries": {"hot": "11", "cold": "12"},
    }
    with pytest.raises(SimulationError, match="no group 11: it has elements that are not facets"):
        build(source, tmp_path)


def test_parts_that_only_touch_are_noted(build: Callable[..., Any], tmp_path: Path) -> None:
    """A node doubled at the place of another one leaves the cells apart."""
    _write(tmp_path, "plate.inp", " 5, 20, 50, 60", " 5, 21, 50, 60")
    text = (tmp_path / "plate.inp").read_text(encoding="utf-8")
    text = text.replace("   30,   1.,   1.\n", "   30,   1.,   1.\n   21,   1.,   0.\n")
    (tmp_path / "plate.inp").write_text(text, encoding="utf-8")
    assert "1 node(s) are at the place of another one" in build(SOURCE, tmp_path)["note"]


@pytest.mark.parametrize(
    ("name", "old", "new", "message"),
    [
        ("plate.vtk", "5 5 5 5 3 3", "5 5 5 7 3 3", "cell 3 is a vtkPolygon"),
        ("plate.vtk", "UNSTRUCTURED_GRID", "UNSTRUCTURED_GRIT", "not a VTK unstructured grid"),
        ("plate.vtu", "</Points>", "</Point>", "not a VTK unstructured grid"),
    ],
)
def test_damaged_and_other_grids_are_refused(
    tmp_path: Path, name: str, old: str, new: str, message: str
) -> None:
    _write(tmp_path, name, old, new)
    with pytest.raises(SimulationError, match=message):
        mesh_groups(tmp_path / name, "material")
