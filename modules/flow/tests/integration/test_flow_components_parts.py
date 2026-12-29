"""Components of a solved velocity read in 3D, and by a physics on more regions (ADR 0063).

Developed flow between two plates 1 m apart, which quadratic elements hold exactly, and a heat that
crosses it with a conductivity that follows the flow, against the closed forms:

- in 3D, along z, between two slip planes: the conductivity follows ``velocity_z`` or its slope,
  and the region integrals read the component too;
- in 2D and in 3D, with the flow on part of the regions and the heat on all of them: two
  resistances in series, in one stationary step and in a transient step after the flow's.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import pytest

from omphys.interfaces.api import RunReport

pytestmark = pytest.mark.integration

Solve = Callable[[str, str], tuple[RunReport, dict[str, Any]]]

LENGTH, WIDTH = 0.5, 0.25  # m, along the flow and between the slip planes
THICKNESS, SOLID = 0.5, 2.0  # m and W/(m K), of the wall beside the fluid
PARABOLA = "4[1/(m*s)]*x*(1[m] - x)"

MODEL = """\
schema_version: 1
name: parts
geometry: GEOMETRY
mesh: {max_size: 0.125 m}
materials:
  liquid:
    regions: fluid
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: 1 Pa*s
      thermal_conductivity: {expression: "1[W/(m*K)]*(1 + READ)"}
      heat_capacity: 1 J/(kg*K)
SECOND
physics:
  flow:
    type: laminar_flow
    regions: [fluid]
    options: {inertia: false}
    boundary_conditions:
      - {type: inlet_velocity, boundaries: inlet, COMPONENT: {expression: "PARABOLA"}}
      - {type: outlet, boundaries: outlet}
      - {type: wall, boundaries: PLATES}
SLIDING
  heat:
    type: heat_transfer
    discretization: {degree: 2}
    initial: {temperature: 300 K}
    boundary_conditions:
      - {type: temperature, boundaries: low, temperature: 300 K}
      - {type: temperature, boundaries: high, temperature: 301 K}
studies:
  main: {steps: [STEPS]}
"""
WALL = """\
  steel:
    regions: wall
    properties:
      density: 1 kg/m^3
      thermal_conductivity: 2 W/(m*K)
      heat_capacity: 1 J/(kg*K)"""
SLIDING = "      - {type: slip, boundaries: [front, back]}"
TOGETHER = "{type: stationary}"
AFTER = (
    "{type: stationary, physics: [flow]}, "
    "{type: transient, physics: [heat], span: {end: 20 s, step: 2 s}}"
)
VALUE = "3[s/m]*COMPONENT"
SLOPE = "0.25[s]*norm(diff(COMPONENT, x))"
RESISTANCE = {  # K m^2/W, of the fluid: 1/(1 + READ) over x
    VALUE: math.atanh(math.sqrt(3 / 4)) / math.sqrt(12),
    SLOPE: math.log(2),
}


def _geometry(space: str, wall: bool) -> str:
    """The fluid from x = 0 to 1 m, and the wall beside it."""
    solid = space == "3d"
    kind = "box" if solid else "rectangle"
    size = f"{WIDTH} m, {LENGTH} m" if solid else f"{LENGTH} m"
    rest = "0 m, 0 m" if solid else "0 m"
    along = "z" if solid else "y"
    shapes = f"duct: {{primitive: {kind}, size: [1 m, {size}]}}"
    names = f"inlet: duct.{along}min, outlet: duct.{along}max, low: duct.xmin"
    regions, listed, facing = "fluid: duct", "fluid", "duct.xmax"
    interfaces = ""
    if wall:
        shapes += f", plate: {{primitive: {kind}, size: [{THICKNESS} m, {size}], "
        shapes += f"origin: [1 m, {rest}]}}"
        regions, listed, facing = "fluid: duct, wall: plate", "fluid, wall", "plate.xmax"
        interfaces = "interfaces: {wet: {between: [fluid, wall]}}, "
    sides = "inlet, outlet, low, high"
    if solid:
        names += ", front: duct.ymin, back: duct.ymax"
        sides += ", front, back"
    return (
        f"{{space: {space}, regions: [{listed}], boundaries: [{sides}], {interfaces}"
        f"source: {{shapes: {{{shapes}}}, regions: {{{regions}}}, "
        f"boundaries: {{{names}, high: {facing}}}}}}}"
    )


def _text(space: str, read: str, wall: bool, steps: str) -> str:
    return (
        MODEL.replace("GEOMETRY", _geometry(space, wall))
        .replace("READ", read)
        .replace("COMPONENT", "velocity_z" if space == "3d" else "velocity_y")
        .replace("PARABOLA", PARABOLA)
        .replace("PLATES", "[low, wet]" if wall else "[low, high]")
        .replace("SECOND\n", f"{WALL}\n" if wall else "")
        .replace("SLIDING\n", f"{SLIDING}\n" if space == "3d" else "")
        .replace("STEPS", steps)
    )


def _heat(report: RunReport) -> dict[str, float]:
    """The heat out of the two plates, in W for each m^2 of plate."""
    assert report.result is not None
    return {
        q.boundary: q.value for q in report.result.boundary_quantities if q.name == "heat_flow"
    }


@pytest.mark.parametrize("read", [VALUE, SLOPE], ids=["value", "slope"])
def test_a_conductivity_in_3d(read: str, solve: Solve) -> None:
    output = """\
output:
  formats: []
  region_integrals:
    rate: {expression: velocity_z, physics: heat}
    shear: {expression: "diff(velocity_z, x)^2", physics: heat}
    across: {expression: "velocity_x^2 + velocity_y^2", physics: heat, operation: max}
"""
    report, _ = solve("space", _text("3d", read, False, TOGETHER) + output)
    area = LENGTH * WIDTH
    expected = area / RESISTANCE[read]
    flows = _heat(report)
    print(f"3D, 1 + {read}: {flows} against {expected}")
    assert flows["low"] == pytest.approx(expected, rel=2e-3)
    assert flows["high"] == pytest.approx(-expected, rel=2e-3)
    assert report.result is not None
    found = {q.name: q.value for q in report.result.region_quantities if q.region is None}
    assert found["rate"] == pytest.approx(area * 2 / 3, rel=1e-8)
    assert found["shear"] == pytest.approx(area * 16 / 3, rel=1e-8)
    assert found["across"] < 1e-16


@pytest.mark.parametrize("steps", [TOGETHER, AFTER], ids=["stationary", "transient"])
@pytest.mark.parametrize("space", ["2d", "3d"])
def test_a_flow_on_part_of_the_regions(space: str, steps: str, solve: Solve) -> None:
    """The slowest mode of the transient step falls by exp(-20 s/tau), tau below 0.5 s."""
    report, _ = solve("parts", _text(space, VALUE, True, steps) + "output: {formats: []}\n")
    area = LENGTH * (WIDTH if space == "3d" else 1.0)
    expected = area / (RESISTANCE[VALUE] + THICKNESS / SOLID)
    flows = _heat(report)
    print(f"{space}, two regions: {flows} against {expected}")
    assert flows["low"] == pytest.approx(expected, rel=2e-3)
    assert flows["high"] == pytest.approx(-expected, rel=2e-3)
