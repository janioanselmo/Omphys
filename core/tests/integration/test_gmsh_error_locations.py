"""Errors found while Gmsh builds or reads the geometry carry the key at fault and its line.

The same located problem must come from the preview (Gmsh only) and from the
solver's mesher, on every process under ``mpirun -n 2``. The line expected is
the one that ends with ``# <-``; the errors found before Gmsh starts are in
``tests/unit/infrastructure/test_gmsh_error_locations.py``.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from omphys.application.use_cases.preview_model import PreviewReport
from omphys.interfaces import api

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")  # first: the unit runners have gmsh without its libraries
pytest.importorskip("gmsh")

TETRAHEDRON = [((0, 0, 0), (0, 1, 0), (1, 0, 0)), ((0, 0, 0), (1, 0, 0), (0, 0, 1))]
TETRAHEDRON += [((0, 0, 0), (0, 0, 1), (0, 1, 0)), ((1, 0, 0), (0, 1, 0), (0, 0, 1))]


def _stl(facets: list[tuple[tuple[int, int, int], ...]]) -> str:
    text = "solid body\n"
    for facet in facets:
        text += "facet normal 0 0 0\nouter loop\n"
        text += "".join(f"vertex {x} {y} {z}\n" for x, y, z in facet)
        text += "endloop\nendfacet\n"
    return text + "endsolid body\n"


@pytest.fixture(scope="module")
def files(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Two touching squares as a CAD file and as a mesh, two STL files and a broken mesh.

    Written by every process in its own folder, so that they do not race.
    """
    import gmsh

    folder = tmp_path_factory.mktemp("sources")
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        occ.addRectangle(0, 0, 0, 1, 1)
        occ.addRectangle(1, 0, 0, 1, 1)
        occ.fragment([(2, 1)], [(2, 2)])
        occ.synchronize()
        gmsh.write(str(folder / "squares.brep"))
        for name, tag in (("first", 1), ("second", 2)):
            gmsh.model.addPhysicalGroup(2, [tag], name=name)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(folder / "squares.msh"))
    finally:
        gmsh.finalize()
    (folder / "body.stl").write_text(_stl(TETRAHEDRON), encoding="utf-8")
    (folder / "open.stl").write_text(_stl(TETRAHEDRON[1:]), encoding="utf-8")
    (folder / "broken.brep").write_text("not a shape\n", encoding="utf-8")
    return folder


HEAD = """\
schema_version: 1
name: part
geometry:
  space: {space}
  regions: [a, b]
  boundaries: [hot]
"""
TAIL = """\
materials:
  steel: {regions: [a, b], properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [hot], temperature: 100 degC}
studies:
  main: {steps: [{type: stationary}]}
"""
SHAPES = """\
  source:
    shapes:
      one: {primitive: rectangle, size: [1 m, 1 m]}
      two: {primitive: rectangle, size: [1 m, 1 m], origin: [1 m, 0 m]}
      far: {primitive: rectangle, size: [1 m, 1 m], origin: [5 m, 0 m]}
"""
BREP = "  source:\n    cad: squares.brep\n    unit: m\n"
BOXES = """\
    regions:
      a: {box: [[0 m, 0 m], [1 m, 1 m]]}
      b: {box: [[1 m, 0 m], [2 m, 1 m]]}
"""
MESH = "  source:\n    mesh: squares.msh\n"

CASES = {
    "empty region": (
        SHAPES
        + """\
    regions:
      a: one
      b: {intersection: [two, far]}  # <-
    boundaries: {hot: one.xmin}
""",
        "geometry.source.regions.b",
        "gives an empty face",
    ),
    "regions overlap": (
        SHAPES
        + """\
    regions:
      a: {union: [one, far]}
      b: {union: [one, two]}  # <-
    boundaries: {hot: one.xmin}
""",
        "geometry.source.regions.b",
        "regions a and b overlap",
    ),
    "side between two regions": (
        SHAPES
        + """\
    regions: {a: one, b: {union: [two, far]}}
    boundaries:
      hot: one.xmax  # <-
""",
        "geometry.source.boundaries.hot",
        "they lie only between two regions",
    ),
    "refinement box outside": (
        SHAPES
        + """\
    regions: {a: one, b: {union: [two, far]}}
    boundaries: {hot: one.xmin}
mesh:
  refinements:
    zone:
      size: 1 mm
      box: [[50 m, 50 m], [51 m, 51 m]]  # <-
""",
        "mesh.refinements.zone.box",
        "lies outside the geometry",
    ),
    "refinement above the default": (
        SHAPES
        + """\
    regions: {a: one, b: {union: [two, far]}}
    boundaries: {hot: one.xmin}
mesh:
  refinements:
    zone:
      size: 9 m  # <-
      regions: a
""",
        "mesh.refinements.zone.size",
        "above the default size",
    ),
    "broken CAD file": (
        "  source:\n    cad: broken.brep  # <-\n    unit: m\n",
        "geometry.source.cad",
        "broken.brep",
    ),
    "no CAD face": (
        BREP + "    regions:\n      a: Steel  # <-\n      b: Foam\n",
        "geometry.source.regions.a",
        "no CAD face matches 'Steel'",
    ),
    "no CAD edge": (
        BREP + BOXES + "    boundaries:\n      hot: {line: {x: 7 m}}  # <-\n",
        "geometry.source.boundaries.hot",
        "no CAD edge matches",
    ),
    "selector that is not a length": (
        BREP + BOXES + "    boundaries:\n      hot: {line: {x: 7 s}}  # <-\n",
        "geometry.source.boundaries.hot.line.x",
        "expected a length with its unit",
    ),
    "CAD face in two regions": (
        BREP
        + """\
    regions:
      a: {box: [[0 m, 0 m], [2 m, 1 m]]}
      b: {box: [[1 m, 0 m], [2 m, 1 m]]}  # <-
    boundaries: {hot: {line: {x: 0 m}}}
""",
        "geometry.source.regions.b",
        "is in both regions a and b",
    ),
    "no mesh group": (
        MESH + "    regions:\n      a: first\n      b: third  # <-\n",
        "geometry.source.regions.b",
        "no physical group third",
    ),
}
STL_FACE = "    boundaries: {hot: {plane: {x: 0 m}}}\n"
SOLID_CASES = {
    "open STL file": (
        "  source:\n    cad:\n      - body.stl\n      - open.stl  # <-\n    unit: m\n" + STL_FACE,
        "geometry.source.cad",
        "is not closed",
    ),
    "malformed STL file": (
        "  source:\n    cad:\n      - body.stl\n      - broken.stl  # <-\n    unit: m\n"
        + STL_FACE,
        "geometry.source.cad[1]",
        "",
    ),
}


def _located(report: PreviewReport | api.RunReport) -> tuple[str, int | None, str]:
    [problem] = report.problems
    return problem.field, problem.line, problem.message


def _check(files: Path, text: str, field: str, message: str, marked: bool = True) -> None:
    path = files / "model.yaml"
    path.write_text(text, encoding="utf-8")
    line = next(n for n, x in enumerate(text.splitlines(), start=1) if x.endswith("# <-"))
    shown = _located(api.preview(path))
    assert shown[0] == field
    assert shown[1] == line if marked else shown[1] is not None
    assert message in shown[2]
    assert _located(api.preview(path, geometry_only=True)) == shown
    assert _located(api.run(path, files / "results")) == shown


@pytest.mark.parametrize("case", CASES)
def test_plane_geometry(case: str, files: Path) -> None:
    source, field, message = CASES[case]
    _check(files, HEAD.format(space="2d") + source + TAIL, field, message)


@pytest.mark.parametrize("case", SOLID_CASES)
def test_stl_files(case: str, files: Path) -> None:
    (files / "broken.stl").write_text("solid x\nvertex 1 2\n", encoding="utf-8")
    source, field, message = SOLID_CASES[case]
    # An open surface is found once the solids of every file are put together: the whole key.
    marked = field.endswith("]")
    _check(files, HEAD.format(space="3d") + source + TAIL, field, message, marked)


def test_an_interface_without_facets(files: Path) -> None:
    """Found on the distributed mesh, so only by the run."""
    text = HEAD.format(space="2d") + textwrap.dedent("""\
        #
          interfaces:
            joint: {between: [a, b]}  # <-
          source:
            shapes:
              one: {primitive: rectangle, size: [1 m, 1 m]}
              far: {primitive: rectangle, size: [1 m, 1 m], origin: [5 m, 0 m]}
            regions: {a: one, b: far}
            boundaries: {hot: one.xmin}
        """)
    path = files / "model.yaml"
    path.write_text(text + TAIL, encoding="utf-8")
    line = next(n for n, x in enumerate(text.splitlines(), start=1) if x.endswith("# <-"))
    field, found, message = _located(api.run(path, files / "results"))
    assert (field, found) == ("geometry.interfaces.joint", line)
    assert "they share no facet" in message


def test_a_periodic_constraint(files: Path) -> None:
    text = """\
schema_version: 1
name: part
geometry:
  space: 2d
  regions: [a]
  boundaries: [hot, low, high]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {hot: xmin, low: ymin, high: ymax}
constraints:
  repeat: {type: periodic, source: [low], target: [high], translation: [0 m, 2 m]}
"""
    path = files / "model.yaml"
    path.write_text(text + TAIL.replace("[a, b]", "[a]"), encoding="utf-8")
    field, line, message = _located(api.preview(path))
    assert (field, line) == ("constraints.repeat", 12)
    assert "largest gap 1 m" in message
