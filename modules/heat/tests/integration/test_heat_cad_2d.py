"""2D CAD geometry (planar faces of a STEP file): regions by face name, boundaries by edge.

- Plane wall of two layers (``space: 2d``): heat flux in through x = 0, fixed
  temperature at x = 3 mm, insulated top and bottom. The temperature is
  piecewise linear, so P1 is nodally exact: T_max = T_c + q (L1/k1 + L2/k2).
- Cylinder wall of two layers (``space: 2d_axisymmetric``, x = r): heat flux q
  in at r = a, fixed temperature at r = c, insulated ends. The conduction
  solution is logarithmic in each layer:
  T(a) = T_c + q a (ln(b/a)/k1 + ln(c/b)/k2), solved in P2. The heat flow out
  at r = c must equal q 2 pi a H, which checks the 2 pi r weighting.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import cad_entities, run

pytestmark = pytest.mark.integration

Rect = tuple[str, tuple[float, ...], tuple[float, ...]]
WALL: list[Rect] = [("Plate", (0, 0), (1, 10)), ("Insulation", (1, 0), (2, 10))]
PIPE: list[Rect] = [("Steel", (10, 0), (10, 10)), ("Foam", (20, 0), (10, 10))]

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [{regions}]
  boundaries: [heated, cooled]
  source:
{source}
mesh: {{max_size: {max_size}}}
materials:
  metal: {{regions: {first}, properties: {{thermal_conductivity: {k1} W/(m*K)}}}}
  foam: {{regions: {second}, properties: {{thermal_conductivity: 0.04 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: heat_flux, boundaries: heated, heat_flux: {flux} W/m^2}}
      - {{type: temperature, boundaries: cooled, temperature: 300 K}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

WALL_SOURCE = """\
cad: {cad}
regions:
  plate: Plate
  insulation: {{box: [[1 mm, 0 m], [3 mm, 10 mm]]}}
boundaries:
  heated: {{line: {{x: 0 m}}}}
  cooled: {{line: {{x: 3 mm}}}}
"""

PIPE_SOURCE = """\
cad: {cad}
boundaries:
  heated: {{line: {{r: 10 mm}}}}
  cooled: {{box: [[30 mm, 0 m], [30 mm, 10 mm]]}}
"""


def _model(
    name: str,
    source: str,
    space: str = "2d",
    regions: tuple[str, str] = ("plate", "insulation"),
    *,
    k1: float = 400,
    flux: float = 1000,
    degree: int = 1,
    max_size: str = "1 mm",
) -> str:
    indented = "\n".join(f"    {line}" for line in source.strip().splitlines())
    return MODEL.format(
        name=name,
        space=space,
        regions=", ".join(regions),
        source=indented,
        first=regions[0],
        second=regions[1],
        k1=k1,
        flux=flux,
        degree=degree,
        max_size=max_size,
    )


def _flows(report: Any) -> dict[str, float]:
    result = report.result
    assert result is not None
    return {q.boundary: q.value for q in result.boundary_quantities if q.name == "heat_flow"}


def test_two_layer_plane_wall_from_step(
    step_file: Callable[[str, list[Rect]], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    cad = step_file("wall", WALL)
    model = _model("wall", WALL_SOURCE.format(cad=cad.name))
    report = run(write_model("wall", model), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]

    [field] = report.result.fields if report.result else []
    expected = 300 + 1000 * (0.001 / 400 + 0.002 / 0.04)
    assert field.minimum == pytest.approx(300, rel=1e-12)
    assert field.maximum == pytest.approx(expected, rel=1e-9)
    assert _flows(report)["cooled"] == pytest.approx(1000 * 0.01, rel=1e-9)  # W/m

    geometry = report.manifest["geometry"]
    assert geometry["source"] == "cad"
    plate, insulation = geometry["regions"]["plate"], geometry["regions"]["insulation"]
    assert plate["cad_names"] == ["Plate"]
    assert plate["faces"] == 1
    assert plate["area_m2"] == pytest.approx(1e-5, rel=1e-6)
    assert insulation["cad_names"] == ["Insulation"]
    assert insulation["area_m2"] == pytest.approx(2e-5, rel=1e-6)
    for boundary in ("heated", "cooled"):
        assert geometry["boundaries"][boundary]["edges"] == 1
        assert geometry["boundaries"][boundary]["length_m"] == pytest.approx(0.01, rel=1e-6)
    assert geometry["unselected_outer_edges"] == 4  # top and bottom of each layer


def test_two_layer_cylinder_wall_from_step(
    step_file: Callable[[str, list[Rect]], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    cad = step_file("pipe", PIPE)
    model = _model(
        "pipe",
        PIPE_SOURCE.format(cad=cad.name),
        "2d_axisymmetric",
        ("Steel", "Foam"),
        k1=16,
        flux=100,
        degree=2,
    )
    report = run(write_model("pipe", model), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]

    a, b, c, height, q = 0.01, 0.02, 0.03, 0.01, 100.0
    expected = 300 + q * a * (math.log(b / a) / 16 + math.log(c / b) / 0.04)
    [field] = report.result.fields if report.result else []
    assert field.minimum == pytest.approx(300, rel=1e-12)
    assert field.maximum == pytest.approx(expected, abs=1e-7 * (expected - 300))  # 5e-9
    assert _flows(report)["cooled"] == pytest.approx(q * 2 * math.pi * a * height, rel=1e-9)
    regions = report.manifest["geometry"]["regions"]
    assert regions["Steel"]["selector"] == "Steel"  # default: the region's own name
    assert regions["Foam"]["area_m2"] == pytest.approx(1e-4, rel=1e-6)


def test_single_unnamed_face_is_the_single_region(
    step_file: Callable[[str, list[Rect]], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    cad = step_file("slab", [("", (0, 0), (4, 10))])
    source = f"""\
cad: {cad.name}
boundaries:
  heated: {{line: {{x: 0 m}}}}
  cooled: {{line: {{x: 4 mm}}}}
"""
    model = _model("slab", source, regions=("slab", "slab")).replace(
        "  foam: {regions: slab, properties: {thermal_conductivity: 0.04 W/(m*K)}}\n", ""
    )
    model = model.replace("regions: [slab, slab]", "regions: [slab]")
    report = run(write_model("slab", model), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    assert field.maximum == pytest.approx(300 + 1000 * 0.004 / 400, rel=1e-9)
    assert report.manifest["geometry"]["regions"]["slab"]["selector"] == "(all faces)"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("cooled: {line: {x: 3 mm}}", "cooled: {line: {x: 1 mm}}"), "between two faces"),
        (
            ("cooled: {line: {x: 3 mm}}", "cooled: {line: {x: 5 mm}}"),
            "boundary cooled: no CAD edge",
        ),
        (
            ("cooled: {line: {x: 3 mm}}", "cooled: {line: {x: 0 m}}"),
            "it selects the same place as heated",
        ),
        (("plate: Plate", "plate: [Plate, Insulation]"), "in both regions"),
        (("plate: Plate", "plate: Brick"), "regions.plate: nothing in wall.step is named Brick"),
    ],
)
def test_mapping_problems_are_reported(
    change: tuple[str, str],
    message: str,
    step_file: Callable[[str, list[Rect]], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    cad = step_file("wall", WALL)
    source = WALL_SOURCE.format(cad=cad.name).replace(*change)
    report = run(write_model("bad", _model("bad", source)), shared_dir / "out")
    assert not report.ok
    [problem] = report.problems
    assert problem.location[:2] == ("geometry", "source")
    assert problem.line is not None
    assert message in str(problem)


@pytest.mark.parametrize(
    ("shapes", "space", "message"),
    [
        (
            [("Plate", (0, 0, 0), (1, 10, 1)), ("Insulation", (1, 0, 0), (2, 10, 1))],
            "2d",
            "needs planar faces in the plane z = 0, but bad.step has solids",
        ),
        (
            [("Plate", (0, 0, 1), (1, 10)), ("Insulation", (1, 0, 1), (2, 10))],
            "2d",
            "in the plane z = 0, but they span z = 0.001 m",
        ),
        (WALL, "3d", "space 3d needs closed solids, but bad.step has faces only"),
        (
            [("Plate", (-1, 0), (2, 10)), ("Insulation", (1, 0), (2, 10))],
            "2d_axisymmetric",
            "must lie at r >= 0",
        ),
        (
            [("Plate", (0, 0), (2, 10)), ("Insulation", (1, 0), (2, 10))],
            "2d",
            "CAD faces Insulation and Plate overlap",
        ),
    ],
)
def test_file_must_fit_the_space(
    shapes: list[Rect],
    space: str,
    message: str,
    step_file: Callable[[str, list[Rect]], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    step_file("bad", shapes)
    kind, axis = ("plane", "x") if space == "3d" else ("line", "x" if space == "2d" else "r")
    source = f"""\
cad: bad.step
regions: {{plate: Plate, insulation: Insulation}}
boundaries:
  heated: {{{kind}: {{{axis}: 0 m}}}}
  cooled: {{{kind}: {{{axis}: 3 mm}}}}
"""
    report = run(write_model("bad", _model("bad", source, space)), shared_dir / "out")
    assert not report.ok
    [problem] = report.problems
    assert message in str(problem)


def test_face_without_region_is_reported(
    step_file: Callable[[str, list[Rect]], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    cad = step_file("three", [*WALL, ("Cover", (3, 0), (1, 10))])
    source = f"""\
cad: {cad.name}
regions: {{plate: Plate, insulation: Insulation}}
boundaries:
  heated: {{line: {{x: 0 m}}}}
  cooled: {{line: {{x: 4 mm}}}}
"""
    report = run(write_model("partial", _model("partial", source)), shared_dir / "out")
    [problem] = report.problems
    assert "CAD faces without a region: Cover" in str(problem)


def test_cad_entities_of_a_section(step_file: Callable[[str, list[Rect]], Path]) -> None:
    entities = cad_entities(step_file("inventory", WALL))
    assert not [e for e in entities if e.dim == 3]
    faces = [e for e in entities if e.dim == 2]
    assert [e.name for e in faces] == ["Plate", "Insulation"]
    assert sum(e.size for e in faces) == pytest.approx(3e-5, rel=1e-6)
    edges = [e for e in entities if e.dim == 1]
    assert len(edges) == 7  # the shared edge once
    assert sum(e.size for e in edges) == pytest.approx(2 * 0.003 + 3 * 0.01, rel=1e-6)
