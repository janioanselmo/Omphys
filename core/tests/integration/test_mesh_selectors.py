"""Boundaries of ready-made meshes by plane, line or box (ADR 0060, ``gmsh/facets.py``).

- In every format, orders 1 and 2, the facets by place are those of the groups of the file.
- The rules for facets between regions, two names and empty selections.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.gmsh.meshfile import GmshMeshFileReader
from omphys.infrastructure.gmsh.preview import GmshPreviewer
from omphys.interfaces.api import validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")  # first: the unit runners have gmsh without its libraries
gmsh = pytest.importorskip("gmsh")

MODEL = """\
schema_version: 1
name: part
geometry:
  space: SPACE
  regions: [base, top]
  boundaries: [hot, cold, side]
  interfaces: {joint: {between: [base, top]}}
materials:
  m: {regions: [base, top], properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [hot], temperature: 100 degC}
studies:
  main: {steps: [{type: stationary}]}
"""
NAMES = ("hot", "cold", "side")
SPACES: dict[str, dict[str, Any]] = {
    "3d": {
        "hot": {"plane": {"z": "0 m"}},
        "cold": {"plane": {"z": "2 cm"}},
        "side": {"box": [["-1 cm", "-1 cm", "0 cm"], ["-1 cm", "1 cm", "1 cm"]]},
    },
    "2d": {
        "hot": {"line": {"y": "0 m"}},
        "cold": {"line": {"y": "2 cm"}},
        "side": {"line": {"x": "-1 cm"}},
    },
}
"""Where the boundaries of :func:`_write` are."""

Facet = frozenset[tuple[float, ...]]


@pytest.fixture
def session() -> Iterator[Any]:
    """Gmsh, started for the test."""
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    yield gmsh
    gmsh.finalize()


def _write(folder: Path, space: str, order: int) -> dict[str, int]:
    """Two regions, the upper one narrower (a cylinder in 3D), in cm, to every format.

    Return the number of each group.
    """
    occ = gmsh.model.occ
    dim = 3 if space == "3d" else 2
    if dim == 3:
        occ.addBox(-1, -1, 0, 2, 2, 1)
        occ.addCylinder(0, 0, 1, 0, 0, 1, 0.7)
    else:
        occ.addRectangle(-1, 0, 0, 2, 1)
        occ.addRectangle(-0.7, 1, 0, 1.4, 1)
    occ.fragment([(dim, 1)], [(dim, 2)])
    occ.synchronize()

    def centre(d: int, tag: int) -> tuple[float, float]:
        point = occ.getCenterOfMass(d, tag)
        return round(point[0], 6), round(point[dim - 1], 6)

    solids = sorted((centre(dim, t)[1], t) for _, t in gmsh.model.getEntities(dim))
    faces = {centre(dim - 1, t): t for _, t in gmsh.model.getEntities(dim - 1)}
    groups = {"base": [solids[0][1]], "top": [solids[1][1]]}
    groups |= {"hot": [faces[0.0, 0.0]], "cold": [faces[0.0, 2.0]], "side": [faces[-1.0, 0.5]]}
    numbers = {}
    for name, tags in groups.items():
        d = dim if name in ("base", "top") else dim - 1
        numbers[name] = gmsh.model.addPhysicalGroup(d, tags, name=name)
    gmsh.option.setNumber("Mesh.MeshSizeMax", 0.6)
    gmsh.model.mesh.generate(dim)
    gmsh.model.mesh.setOrder(order)
    gmsh.write(str(folder / "m.msh"))
    gmsh.write(str(folder / "m.inp"))
    gmsh.option.setNumber("Mesh.SaveElementTagType", 2)  # the number of the group
    gmsh.option.setNumber("Mesh.BdfFieldFormat", 2)  # large fields
    gmsh.write(str(folder / "m.bdf"))
    gmsh.option.setNumber("Mesh.SaveAll", 1)
    gmsh.write(str(folder / "m.vtk"))
    _to_vtu(folder)
    gmsh.clear()
    return numbers


def _to_vtu(folder: Path) -> None:
    from vtkmodules.vtkIOLegacy import vtkUnstructuredGridReader
    from vtkmodules.vtkIOXML import vtkXMLUnstructuredGridWriter

    reader, writer = vtkUnstructuredGridReader(), vtkXMLUnstructuredGridWriter()
    reader.ReadAllScalarsOn()
    reader.SetFileName(str(folder / "m.vtk"))
    writer.SetInputConnection(reader.GetOutputPort())
    writer.SetFileName(str(folder / "m.vtu"))
    assert writer.Write() == 1


def _to_xdmf(folder: Path, dim: int) -> None:
    from dolfinx.io import XDMFFile
    from dolfinx.io import gmsh as gmshio
    from mpi4py import MPI

    gmsh.clear()
    gmsh.open(str(folder / "m.msh"))
    data = gmshio.model_to_mesh(gmsh.model, MPI.COMM_SELF, 0, gdim=dim)
    data.mesh.topology.create_connectivity(dim - 1, dim)
    with XDMFFile(MPI.COMM_SELF, str(folder / "m.xdmf"), "w") as file:
        file.write_mesh(data.mesh)
        file.write_meshtags(data.cell_tags, data.mesh.geometry)
        file.write_meshtags(data.facet_tags, data.mesh.geometry)


def _named(dim: int) -> dict[str, list[Facet]]:
    """Facets of each physical group, as the places of their nodes; a list, to see repeats."""
    tags, x, _ = gmsh.model.mesh.getNodes()
    places = {
        int(t): tuple(round(float(c), 7) + 0.0 for c in x[3 * i : 3 * i + 3])
        for i, t in enumerate(tags)
    }
    found: dict[str, list[Facet]] = {}
    for d, tag in gmsh.model.getPhysicalGroups(dim - 1):
        facets = found.setdefault(gmsh.model.getPhysicalName(d, tag), [])
        for entity in gmsh.model.getEntitiesForPhysicalGroup(d, tag):
            for kind, _, nodes in zip(*gmsh.model.mesh.getElements(d, entity), strict=True):
                n = gmsh.model.mesh.getElementProperties(kind)[3]
                facets += [
                    frozenset(places[int(k)] for k in nodes[i : i + n])
                    for i in range(0, len(nodes), n)
                ]
    return found


Build = Callable[..., dict[str, Any]]


@pytest.fixture
def build(session: Any, tmp_path: Path) -> Build:
    """Read a mesh of the folder with Gmsh alone and return the report."""

    def run(space: str, source: dict[str, Any]) -> dict[str, Any]:
        gmsh.clear()
        path = tmp_path / "model.yaml"
        path.write_text(MODEL.replace("SPACE", space), encoding="utf-8")
        model = validate(path).model
        assert model is not None
        plan = GmshMeshFileReader().plan(model, {"unit": "cm", **source}, tmp_path)
        return plan.build(gmsh, plan.dimension)

    return run


@pytest.mark.parametrize(
    "suffixes", [("msh", "inp", "bdf", "vtk", "vtu"), ("xdmf",)], ids=["most", "xdmf"]
)
@pytest.mark.parametrize("space", ["2d", "3d"])
@pytest.mark.parametrize("order", [1, 2])
def test_the_facets_are_those_of_the_groups(
    build: Build, tmp_path: Path, space: str, order: int, suffixes: tuple[str, ...]
) -> None:
    pytest.importorskip("vtkmodules")
    numbers = _write(tmp_path, space, order)
    if suffixes == ("xdmf",):
        pytest.importorskip("h5py")
        _to_xdmf(tmp_path, 3 if space == "3d" else 2)
    dim = 3 if space == "3d" else 2
    size = "area_m2" if dim == 3 else "length_m"
    exact = {
        "hot": 4e-4 if dim == 3 else 2e-2,
        "cold": math.pi * 0.49e-4 if dim == 3 else 1.4e-2,
        "side": 2e-4 if dim == 3 else 1e-2,
    }
    by_place = SPACES[space]
    for suffix in suffixes:
        named = suffix in ("msh", "inp")
        regions = {n: n if named else str(numbers[n]) for n in ("base", "top")}
        groups = {n: n if named else str(numbers[n]) for n in NAMES}
        file = {"mesh": f"m.{suffix}", "regions": regions}
        if (suffix, space, order) != ("bdf", "2d", 2):  # Gmsh writes its sides without the middle
            expected_report = build(space, {**file, "boundaries": groups})
            expected = _named(dim)
        if named:  # the groups of the file have the names of the boundaries
            with pytest.raises(SimulationError, match="has a group with this name too"):
                build(space, {**file, "boundaries": by_place})
            _rename(tmp_path / f"m.{suffix}")
        report = build(space, {**file, "boundaries": by_place})
        found = _named(dim)
        assert set(found) == set(NAMES)
        for name in NAMES:
            assert len(found[name]) == len(set(found[name]))
            assert set(found[name]) == set(expected[name]), (suffix, name)
            entry, other = report["boundaries"][name], expected_report["boundaries"][name]
            assert entry["facets"] == other["facets"] == len(found[name])
            assert entry[size] == pytest.approx(other[size], rel=1e-7)
            curved = dim == 3 and name == "cold"
            rel = 1e-7 if not curved else (0.1 if order == 1 else 2e-3)
            assert entry[size] == pytest.approx(exact[name], rel=rel)
        assert report["unselected_outer_facets"] > 0
        assert "note" not in report


def _rename(path: Path) -> None:
    """Give the groups of the boundaries names that are not those of the model."""
    text = path.read_text(encoding="utf-8")
    for name in NAMES:
        text = text.replace(f'"{name}"', f'"{name}_group"')
        text = text.replace(f"ELSET={name}\n", f"ELSET={name}_group\n")
    path.write_text(text, encoding="utf-8")


# ------------------------------------------------------------------ a mesh written by hand

PLATE_FOLDER = Path(__file__).parents[1] / "data" / "meshes"
PLATE = {"mesh": "plate.vtk", "cell_data": "material", "regions": {"base": "1", "top": "2"}}
"""Two squares of 1 cm side by side in x, two triangles each; the groups 11 (x = 0) and 12
(x = 2 cm)."""
HAND: dict[str, Any] = {
    "hot": "11",
    "cold": {"line": {"x": "2 cm"}},
    "side": {"line": {"y": "0 m"}},
}


@pytest.fixture
def plate(build: Build, tmp_path: Path) -> Callable[..., dict[str, Any]]:
    """Read ``plate.vtk`` with some of the names changed."""
    pytest.importorskip("vtkmodules")
    (tmp_path / "plate.vtk").write_bytes((PLATE_FOLDER / "plate.vtk").read_bytes())

    def run(space: str = "2d", **change: Any) -> dict[str, Any]:
        interfaces = change.pop("interfaces", {})
        return build(space, {**PLATE, "boundaries": {**HAND, **change}, "interfaces": interfaces})

    return run


def test_groups_and_places_together(plate: Callable[..., dict[str, Any]]) -> None:
    report = plate(interfaces={"joint": {"line": {"x": "10 mm"}}})
    found = {name: len(facets) for name, facets in _named(2).items()}
    assert found == {"hot": 1, "cold": 1, "side": 2, "joint": 1}
    assert report["boundaries"]["hot"]["groups"] == ["11"]
    assert report["boundaries"]["cold"] == {
        "selector": {"line": {"x": "2 cm"}},
        "facets": 1,
        "length_m": pytest.approx(0.01),
    }
    assert report["interfaces"]["joint"]["facets"] == 1
    assert report["unselected_outer_facets"] == 2


def test_the_axes_of_an_axisymmetric_section(plate: Callable[..., dict[str, Any]]) -> None:
    report = plate("2d_axisymmetric", cold={"line": {"r": "2 cm"}}, side={"line": {"z": "10 mm"}})
    assert [e["facets"] for e in report["boundaries"].values()] == [1, 1, 2]


def test_the_preview_has_the_names(tmp_path: Path) -> None:
    pytest.importorskip("vtkmodules")
    path = tmp_path / "model.yaml"
    boundaries = {"hot": {"line": {"x": "0 m"}}, **{n: HAND[n] for n in ("cold", "side")}}
    source = {**PLATE, "unit": "cm", "boundaries": boundaries}
    text = MODEL.replace("SPACE", "2d").replace("  regions:", f"  source: {source}\n  regions:", 1)
    path.write_text(text, encoding="utf-8")
    model = validate(path).model
    assert model is not None
    shown = GmshPreviewer().preview(model, source, PLATE_FOLDER)
    count = {name: shown.boundary.count(tag) for name, tag in shown.boundary_tags.items()}
    assert count == {"hot": 1, "cold": 1, "side": 2}
    assert shown.interface.count(shown.interface_tags["joint"]) == 1


def test_a_box_with_depth_leaves_the_interface_out(plate: Callable[..., dict[str, Any]]) -> None:
    whole = {"box": [["5 mm", "0 m"], ["15 mm", "1 cm"]]}  # only the interface is all inside
    with pytest.raises(
        SimulationError, match=r"1 facet\(s\) between two regions, such as base and"
    ):
        plate(side=whole)
    report = plate(
        hot={"box": [["0 m", "0 m"], ["15 mm", "1 cm"]]},
        side={"box": [["1 cm", "0 m"], ["2 cm", "0 m"]]},
    )
    assert report["boundaries"]["hot"]["facets"] == 3
    assert report["boundaries"]["hot"]["between_regions_left_out"] == 1
    assert report["boundaries"]["side"]["facets"] == 1
    assert report["unselected_outer_facets"] == 1


def test_a_side_that_is_not_quite_flat_gets_a_note(
    plate: Callable[..., dict[str, Any]], tmp_path: Path
) -> None:
    """One node 1 um above the line: half the side is taken, and the report says so."""
    path = tmp_path / "plate.vtk"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("0 1 0  2 0 0", "0 1 0  2 0.0001 0"), encoding="utf-8")
    report = plate()
    assert report["boundaries"]["side"]["facets"] == 1
    assert "boundary side: 1 more outer facet(s) lie along its plane" in report["note"]


@pytest.mark.parametrize(
    ("change", "message", "location"),
    [
        (
            {"side": {"line": {"x": "1 cm"}}},
            r"boundary side takes 1 facet\(s\) between two regions, such as base and top; "
            "boundaries are outer facets: declare those between two regions under",
            "boundaries.side",
        ),
        (
            {"side": {"line": {"y": "5 mm"}}},
            r"boundary side: no outer facet matches \{'line': \{'y': '5 mm'\}\} \(within "
            r"2\.24e-08 m\); the mesh goes from x = 0 m to 0\.02 m, y = 0 m to 0\.01 m",
            "boundaries.side",
        ),
        (
            {"side": {"line": {"x": "0 m"}}},
            r"1 facet\(s\) are in both boundary hot and boundary side, the first near "
            r"\(0, 0\.005\)",
            "boundaries.side",
        ),
        (
            {"side": {"box": [["1 cm", "0 m"], ["2 cm", "1 cm"]]}},
            r"1 facet\(s\) are in both boundary cold and boundary side",
            "boundaries.side",
        ),
        (
            {"interfaces": {"joint": {"line": {"x": "0 m"}}}},
            "interface joint: no facet between base and top matches",
            "interfaces.joint",
        ),
    ],
)
def test_what_a_selector_may_not_take(
    plate: Callable[..., dict[str, Any]], change: dict[str, Any], message: str, location: str
) -> None:
    with pytest.raises(SimulationError, match=message) as caught:
        plate(**change)
    assert ".".join(map(str, caught.value.location)) == f"geometry.source.{location}"
