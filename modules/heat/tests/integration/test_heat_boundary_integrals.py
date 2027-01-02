"""``output.boundary_integrals`` (ADR 0093) of fields that the elements hold exactly.

Serial and ``mpirun -n 2``.

- A box with a linear temperature: the mean, the integral, the largest and the smallest value on
  a face, and on two faces of different areas together; the points of ``points_degree``.
- Two layers in series: on the face between them the temperature is the same from both sides, and
  the gradient is that of the ``side``; ``side`` on an outer face takes only that region's part.
- The same face seen by a physics on one of the layers, which needs no ``side``.
- A cylinder (2d_axisymmetric): the whole circle counts, in the mean too; the axis has no area.
- A bar in 1D, where a face is a point, and a temperature that varies in time: the series.
- Curved cells: the area and the mean radius of a circle.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
Found = dict[tuple[str, str | None], float]

MODEL = """\
schema_version: 1
name: {name}
geometry:
{geometry}
mesh: {{{mesh}}}
materials:
{materials}
physics:
  heat:
    type: heat_transfer
{extra}    boundary_conditions:
{conditions}
studies:
  main: {{steps: [{{{step}}}]}}
output:
  formats: []
  boundary_integrals:
{integrals}
"""


def _run(
    write: Write,
    out: Path,
    name: str,
    geometry: str,
    conditions: list[str],
    integrals: dict[str, str],
    *,
    mesh: str = "max_size: 1 cm",
    materials: str = "  m: {regions: [part], properties: {thermal_conductivity: 20 W/(m*K)}}",
    extra: str = "",
    step: str = "type: stationary",
) -> Any:
    text = MODEL.format(
        name=name,
        geometry=geometry,
        mesh=mesh,
        materials=materials,
        extra=extra,
        step=step,
        conditions="\n".join(f"      - {{{c}}}" for c in conditions),
        integrals="\n".join(f"    {key}: {{{value}}}" for key, value in integrals.items()),
    )
    return run(write(name, text), out / name)


def _found(report: Any, integrals: dict[str, str]) -> tuple[Found, dict[str, str]]:
    """Return the values by name and boundary, and the units by name."""
    assert report.ok, [str(p) for p in report.problems]
    entries = [q for q in report.result.boundary_quantities if q.name in integrals]
    return {(q.name, q.boundary): q.value for q in entries}, {q.name: q.unit for q in entries}


BOX = """\
  space: 3d
  regions: [part]
  boundaries: [right, top, others]
  source:
    primitive: box
    size: [4 cm, 2 cm, 1 cm]
    sides: {right: xmax, top: zmax, others: [xmin, ymin, ymax, zmin]}"""
LINEAR = "300[K] + 1000[K/m]*x + 2000[K/m]*y + 500[K/m]*z"


@pytest.mark.parametrize("degree", [1, 2])
def test_a_linear_field_on_the_faces_of_a_box(
    write_model: Write, shared_dir: Path, degree: int
) -> None:
    both = "boundaries: [right, top]"
    integrals = {
        "mean_t": f"expression: temperature, {both}, operation: mean",
        "sum_t": f"expression: temperature, {both}",
        "max_t": f"expression: temperature, {both}, operation: max",
        "min_t": f"expression: temperature, {both}, operation: min",
        "slope": f'expression: "norm(grad(temperature))", {both}, operation: max',
        "far": "expression: y, boundaries: top, operation: max, points_degree: 1, physics: heat",
        "middle": "expression: y, boundaries: top, operation: max, points_degree: 0, "
        "physics: heat",
        "area": f'expression: "1", {both}, physics: heat',
    }
    report = _run(
        write_model,
        shared_dir,
        f"box{degree}",
        BOX,
        [
            "type: temperature, boundaries: [right, top, others], "
            f'temperature: {{expression: "{LINEAR}"}}'
        ],
        integrals,
        extra=f"    discretization: {{degree: {degree}}}\n",
    )
    values, units = _found(report, integrals)
    right, top = 2e-4, 8e-4  # m^2
    on_right, on_top = 300 + 40 + 20 + 2.5, 300 + 20 + 20 + 5  # at the middle of each
    expected = {
        ("mean_t", "right"): on_right,
        ("mean_t", "top"): on_top,
        ("mean_t", None): (on_right * right + on_top * top) / (right + top),
        ("sum_t", "right"): on_right * right,
        ("sum_t", "top"): on_top * top,
        ("sum_t", None): on_right * right + on_top * top,
        ("max_t", "right"): 385.0,
        ("max_t", "top"): 385.0,
        ("min_t", "right"): 340.0,
        ("min_t", "top"): 305.0,
        ("min_t", None): 305.0,
        ("slope", "right"): math.sqrt(1000**2 + 2000**2 + 500**2),
        ("far", "top"): 0.02,
        ("area", "right"): right,
        ("area", None): right + top,
    }
    for key, value in expected.items():
        assert values[key] == pytest.approx(value, rel=1e-9), key
    assert 0.013 < values["middle", "top"] < 0.0199
    assert units["mean_t"] == "K"
    assert units["sum_t"] == "K*m**2"
    assert units["slope"] == "K/m"
    assert units["area"] == "m^2"


LAYERS = """\
  space: 2d
  regions: [metal, glass]
  boundaries: [hot, cold, side_faces]
  interfaces: {joint: {between: [metal, glass]}}
  source:
    shapes:
      a: {primitive: rectangle, size: [2 cm, 4 cm]}
      b: {primitive: rectangle, size: [1 cm, 4 cm], origin: [2 cm, 0 cm]}
    regions: {metal: a, glass: b}
    boundaries: {hot: a.xmin, cold: b.xmax, side_faces: [a.ymin, a.ymax, b.ymin, b.ymax]}"""
TWO = """\
  m: {regions: metal, properties: {thermal_conductivity: 20 W/(m*K)}}
  g: {regions: glass, properties: {thermal_conductivity: 1 W/(m*K)}}"""
ENDS = [
    "type: temperature, boundaries: hot, temperature: 411 K",
    "type: temperature, boundaries: cold, temperature: 300 K",
]
FLUX = 111 / (0.02 / 20 + 0.01 / 1)  # W/m^2


def test_each_side_of_the_face_between_two_regions(write_model: Write, shared_dir: Path) -> None:
    slope = 'expression: "norm(grad(temperature))", boundaries: joint'
    integrals = {
        "slope_metal": f"{slope}, side: metal, operation: mean",
        "slope_glass": f"{slope}, side: glass, operation: mean",
        "steepest_metal": f"{slope}, side: metal, operation: max",
        "least_glass": f"{slope}, side: glass, operation: min",
        "t_metal": "expression: temperature, boundaries: joint, side: metal, operation: mean",
        "t_glass": "expression: temperature, boundaries: joint, side: glass, operation: mean",
        "crossed": 'expression: "-1[W/(m*K)]*diff(temperature, x)", boundaries: joint, '
        "side: glass",
        "glass_rim": 'expression: "1", boundaries: [side_faces, joint], side: glass, '
        "physics: heat",
        "rim": 'expression: "1", boundaries: side_faces, physics: heat',
    }
    report = _run(write_model, shared_dir, "sides", LAYERS, ENDS, integrals, materials=TWO)
    values, units = _found(report, integrals)
    between = 411 - FLUX * 0.02 / 20
    expected = {
        ("slope_metal", "joint"): FLUX / 20,
        ("slope_glass", "joint"): FLUX,
        ("steepest_metal", "joint"): FLUX / 20,
        ("least_glass", "joint"): FLUX,
        ("t_metal", "joint"): between,
        ("t_glass", "joint"): between,
        ("crossed", "joint"): FLUX * 0.04,
        ("glass_rim", "side_faces"): 0.02,
        ("glass_rim", "joint"): 0.04,
        ("glass_rim", None): 0.06,
        ("rim", "side_faces"): 0.06,
    }
    for key, value in expected.items():
        assert values[key] == pytest.approx(value, rel=1e-8), key
    assert units["crossed"] == "W/m"


def test_a_face_outer_for_a_physics_on_one_region(write_model: Write, shared_dir: Path) -> None:
    integrals = {
        "mean_t": "expression: temperature, boundaries: joint, operation: mean",
        "max_x": "expression: x, boundaries: joint, operation: max, physics: heat",
        "same": "expression: temperature, boundaries: joint, side: metal, operation: mean",
    }
    report = _run(
        write_model,
        shared_dir,
        "part",
        LAYERS,
        [
            "type: temperature, boundaries: hot, temperature: 400 K",
            "type: heat_flux, boundaries: joint, heat_flux: 1000 W/m^2",
        ],
        integrals,
        materials=TWO,
        extra="    regions: [metal]\n",
    )
    values, _ = _found(report, integrals)
    assert values["mean_t", "joint"] == pytest.approx(401, rel=1e-9)
    assert values["same", "joint"] == pytest.approx(401, rel=1e-9)
    assert values["max_x", "joint"] == pytest.approx(0.02, rel=1e-9)


CYLINDER = """\
  space: 2d_axisymmetric
  regions: [part]
  boundaries: [axis, wall, bottom, lid]
  source:
    primitive: rectangle
    size: [3 cm, 4 cm]
    sides: {axis: xmin, wall: xmax, bottom: ymin, lid: ymax}"""
UPWARDS = [
    "type: temperature, boundaries: bottom, temperature: 300 K",
    "type: temperature, boundaries: lid, temperature: 340 K",
]


def test_the_whole_circle_counts(write_model: Write, shared_dir: Path) -> None:
    integrals = {
        "mean_r": "expression: r, boundaries: lid, operation: mean, physics: heat",
        "sum_r": "expression: r, boundaries: lid, physics: heat",
        "mean_t": "expression: temperature, boundaries: [wall, lid], operation: mean",
        "hottest": "expression: temperature, boundaries: axis, operation: max",
    }
    report = _run(write_model, shared_dir, "cylinder", CYLINDER, UPWARDS, integrals)
    values, units = _found(report, integrals)
    radius, height = 0.03, 0.04
    wall, lid = 2 * math.pi * radius * height, math.pi * radius**2
    assert values["mean_r", "lid"] == pytest.approx(2 * radius / 3, rel=1e-9)
    assert values["sum_r", "lid"] == pytest.approx(2 * math.pi * radius**3 / 3, rel=1e-9)
    assert values["mean_t", "wall"] == pytest.approx(320, rel=1e-9)
    both = (320 * wall + 340 * lid) / (wall + lid)
    assert values["mean_t", None] == pytest.approx(both, rel=1e-9)
    assert values["hottest", "axis"] == pytest.approx(340, rel=1e-9)
    assert units["sum_r"] == "m^3"


def test_no_mean_on_the_axis(write_model: Write, shared_dir: Path) -> None:
    integrals = {"mean_t": "expression: temperature, boundaries: axis, operation: mean"}
    report = _run(write_model, shared_dir, "axis", CYLINDER, UPWARDS, integrals)
    assert not report.ok
    assert "axis has no area to take the mean over" in str(report.problems[0])


def test_a_side_that_the_boundary_does_not_touch(write_model: Write, shared_dir: Path) -> None:
    integrals = {"mean_t": "expression: temperature, boundaries: hot, side: glass"}
    report = _run(write_model, shared_dir, "elsewhere", LAYERS, ENDS, integrals, materials=TWO)
    assert not report.ok
    assert "boundary hot has no face on glass" in str(report.problems[0])


BAR = """\
  space: 1d
  regions: [part]
  boundaries: [left, right]
  source: {primitive: interval, size: [10 cm], sides: {left: xmin, right: xmax}}"""


def test_a_series_in_time(write_model: Write, shared_dir: Path) -> None:
    """Both ends and the start rise together, so the whole bar is at 300 K + 2 K/s t."""
    integrals = {
        "mean_t": "expression: temperature, boundaries: [left, right], operation: mean",
        "max_t": "expression: temperature, boundaries: right, operation: max",
        "ramp": 'expression: "temperature*t", boundaries: right',
    }
    properties = "{thermal_conductivity: 20 W/(m*K), density: 1000 kg/m^3, "
    properties += "heat_capacity: 500 J/(kg*K)}"
    extra = "    initial: {temperature: 300 K}\n    sources:\n"
    extra += "      - {type: heat_source, regions: [part], power_density: 1 MW/m^3}\n"
    report = _run(
        write_model,
        shared_dir,
        "ramp",
        BAR,
        [
            "type: temperature, boundaries: [left, right], "
            'temperature: {expression: "300[K] + 2[K/s]*t"}'
        ],
        integrals,
        materials=f"  m: {{regions: [part], properties: {properties}}}",
        extra=extra,
        step="type: transient, span: {end: 2 s, step: 0.5 s}, output_every: 2",
    )
    values, units = _found(report, integrals)
    assert values["mean_t", None] == pytest.approx(304, rel=1e-9)
    assert values["ramp", "right"] == pytest.approx(608, rel=1e-9)
    assert units["ramp"] == "K*s"
    assert {q.time for q in report.result.boundary_quantities if q.name == "max_t"} == {2.0}
    [file] = [f for f in report.result.files if f.name.endswith("_boundary_integrals.csv")]
    with file.open(encoding="utf-8", newline="") as stream:
        header, *rows = list(csv.reader(stream))
    assert header == ["time [s]", "quantity", "boundary", "unit", "value"]
    hottest = {float(t): float(v) for t, q, b, _, v in rows if q == "max_t" and b == "right"}
    assert hottest == pytest.approx({0.0: 300.0, 1.0: 302.0, 2.0: 304.0}, rel=1e-9)
    assert len(rows) == 3 * (3 + 2 + 2)  # instants, and each boundary with the total


DISK = """\
  space: 2d
  regions: [part]
  boundaries: [rim]
  source: {primitive: disk, radius: 1 cm, sides: {rim: outer}}"""


def test_curved_cells(write_model: Write, shared_dir: Path) -> None:
    integrals = {
        "length": 'expression: "1", boundaries: rim, physics: heat',
        "mean_r2": 'expression: "x^2 + y^2", boundaries: rim, operation: mean, physics: heat',
        "max_x": "expression: x, boundaries: rim, operation: max, physics: heat",
    }
    report = _run(
        write_model,
        shared_dir,
        "disk",
        DISK,
        ["type: temperature, boundaries: rim, temperature: 300 K"],
        integrals,
        mesh="max_size: 2 mm, geometric_order: 2",
        extra="    discretization: {degree: 2}\n",
    )
    values, _ = _found(report, integrals)
    assert values["length", "rim"] == pytest.approx(2 * math.pi * 0.01, rel=1e-4)
    assert values["mean_r2", "rim"] == pytest.approx(1e-4, rel=1e-4)
    assert values["max_x", "rim"] == pytest.approx(0.01, rel=1e-2)
