"""Components of a vector field in properties, rates, events and integrals (ADR 0063).

The developed flow of a channel, v = 4 (1 m/s) y (1 - y), which quadratic elements hold exactly:

- its region integrals: the flow rate, the shear and the largest value;
- the heat across it, with a conductivity that follows v or |dv/dy|, against the closed forms;
- what a rate of another physics collects of it, and the values that events take of it at a probe;
- the same names for something else of the model, which keeps them.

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

LENGTH = 0.5  # m; the channel is 1 m wide and the largest velocity 1 m/s
PARABOLA = "4[1/(m*s)]*y*(1[m] - y)"

CHANNEL = f"""\
schema_version: 1
name: channel
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [inlet, outlet, low, high]
  source:
    primitive: rectangle
    size: [{LENGTH} m, 1 m]
    sides: {{inlet: xmin, outlet: xmax, low: ymin, high: ymax}}
mesh: {{max_size: 0.125 m}}
materials:
  m:
    regions: fluid
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: 1 Pa*s
      thermal_conductivity: CONDUCTIVITY
      heat_capacity: 1 J/(kg*K)
      diffusivity: 1 m^2/s
physics:
  flow:
    type: laminar_flow
    options: {{inertia: false}}
    initial: {{velocity_x: {{expression: "{PARABOLA}"}}, velocity_y: 0 m/s}}
    boundary_conditions:
      - {{type: inlet_velocity, boundaries: inlet, velocity_x: {{expression: "{PARABOLA}"}},
         velocity_y: 0 m/s}}
      - {{type: outlet, boundaries: outlet}}
      - {{type: wall, boundaries: [low, high]}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    initial: {{temperature: 300 K}}
    boundary_conditions:
      - {{type: temperature, boundaries: low, temperature: 300 K}}
      - {{type: temperature, boundaries: high, temperature: 301 K}}
probes:
  middle: {{point: [0.2 m, 0.5 m]}}
  side: {{point: [0.2 m, 0.2 m]}}
"""
OUTPUT = """\
output:
  formats: []
  region_aggregates: all
  region_integrals:
    rate: {expression: velocity_x, physics: PHYSICS}
    shear: {expression: "diff(velocity_x, y)^2", physics: PHYSICS}
    fastest: {expression: velocity_x, physics: PHYSICS, operation: max}
"""
STATIONARY = """\
studies:
  main: {steps: [{type: stationary, physics: [flow]}, {type: stationary, physics: [heat]}]}
"""
COLLECTED = """\
state_variables:
  dose:
    physics: heat
    unit: "1"
    initial: 0
    degree: 2
    coupling: COUPLING
    rate: "1[1/m]*velocity_x + diff(velocity_x, y)^2*1[s] - 1[1/s]*dose"
global_variables:
  seen: {unit: m/s, initial: 0 m/s}
  slope: {unit: 1/s, initial: 0 1/s}
events:
  see: {physics: heat, at: {times: [0.5 s]}, set: seen, value: velocity_x, probe: middle}
  tilt: {physics: heat, at: {times: [0.5 s]}, set: slope, value: "diff(velocity_x, y)",
         probe: side}
"""
MARCHED = """\
studies:
  main:
    steps:
      - {type: stationary, physics: [flow]}
      - {type: transient, physics: [heat], span: {end: 1 s, step: 0.1 s}}
"""


def _quantities(report: RunReport) -> dict[str, float]:
    assert report.result is not None
    return {q.name: q.value for q in report.result.region_quantities if q.region is None}


def _seen(report: RunReport) -> dict[str, float]:
    """The last value that the events gave each global variable."""
    rows = report.manifest["engine"]["events"]
    return {row["variable"]: row["value"] for row in rows}


@pytest.mark.parametrize("physics", ["flow", "heat"])
def test_integrals_of_a_component(physics: str, solve: Solve) -> None:
    """Of the flow itself, and with a physics solved after it."""
    text = CHANNEL.replace("CONDUCTIVITY", "1 W/(m*K)") + STATIONARY
    report, _ = solve("integrals", text + OUTPUT.replace("PHYSICS", physics))
    found = _quantities(report)
    print(f"integrals with {physics}: {found}")
    assert found["rate"] == pytest.approx(LENGTH * 2 / 3, rel=1e-9)
    assert found["shear"] == pytest.approx(LENGTH * 16 / 3, rel=1e-9)
    assert found["fastest"] == pytest.approx(1.0, rel=1e-9)


@pytest.mark.parametrize(
    ("read", "resistance"),
    [
        # of 1/(1 + 3 (4 y (1 - y))) over y
        ("3[s/m]*velocity_x", math.atanh(math.sqrt(3 / 4)) / math.sqrt(3 * 4) * 1.0),
        # of 1/(1 + |4 - 8 y|/4) over y
        ("0.25[s]*norm(diff(velocity_x, y))", math.log(2)),
    ],
    ids=["value", "derivative"],
)
def test_a_conductivity_that_follows_a_component(
    read: str, resistance: float, solve: Solve
) -> None:
    """The error of the flow of heat is 0.08 and 0.03 %; 0.01 % with half the size of the cells."""
    text = CHANNEL.replace("CONDUCTIVITY", f'{{expression: "1[W/(m*K)]*(1 + {read})"}}')
    report, _ = solve("conductivity", text + STATIONARY + "output: {formats: []}\n")
    assert report.result is not None
    flows = {q.boundary: q.value for q in report.result.boundary_quantities}
    print(f"conductivity 1 + {read}: {flows} against {LENGTH / resistance}")
    assert flows["low"] == pytest.approx(LENGTH / resistance, rel=1e-3)
    assert flows["high"] == pytest.approx(-LENGTH / resistance, rel=1e-3)


@pytest.mark.parametrize("coupling", ["explicit", "implicit"])
def test_what_rates_and_events_read_of_a_component(coupling: str, solve: Solve) -> None:
    """``y' = v + (dv/dy)^2 - y`` at every point; and the events, at two probes."""
    text = CHANNEL.replace("CONDUCTIVITY", "1 W/(m*K)")
    text += (COLLECTED + MARCHED).replace("COUPLING", coupling)
    report, _ = solve("collected", text + "output: {formats: [], region_aggregates: all}\n")
    grown = 1 - math.exp(-1) if coupling == "explicit" else 1 - 1.1**-10
    found, seen = _quantities(report)["dose_mean"], _seen(report)
    print(f"collected, {coupling}: {found} against {6 * grown}; events {seen}")
    assert found == pytest.approx((2 / 3 + 16 / 3) * grown, rel=1e-6)
    assert seen == pytest.approx({"seen": 1.0, "slope": 2.4}, rel=1e-8)


TAKEN = {
    "a global variable": "global_variables: {velocity_x: {unit: m/s, initial: 7 m/s}, GLOBALS}\n",
    "a state variable": """\
state_variables:
  velocity_x: {physics: species, unit: m/s, initial: 7 m/s, rate: "0[1/s]*velocity_x", degree: 1}
  STATES
global_variables: {GLOBALS}
""",
    "a field": "global_variables: {GLOBALS}\n",
}


@pytest.mark.parametrize("what", TAKEN)
def test_a_name_that_is_something_else_of_the_model(what: str, solve: Solve) -> None:
    """In a property, a rate, an event and an integral, over the component of the flow."""
    unit = "mol/m^3" if what == "a field" else "m/s"
    field = "velocity_x" if what == "a field" else "c"
    text = CHANNEL.replace(
        "CONDUCTIVITY", f'{{expression: "1[W/(m*K)]*velocity_x/1[{unit}]"}}'
    ).replace(
        "probes:\n",
        f"""\
  species:
    type: species_transport
    field: {field}
    initial: {{{field}: 7 mol/m^3}}
probes:
""",
        1,
    )
    dose = f'dose: {{physics: heat, unit: "1", initial: 0, rate: "velocity_x/1[{unit}*s]"}}'
    names = TAKEN[what].replace("GLOBALS", "seen: {unit: '1', initial: 0}")
    if "STATES" in names:
        names = names.replace("STATES", dose)
    else:
        names += f"state_variables:\n  {dose}\n"
    text += (
        names
        + f"""\
events:
  see: {{physics: heat, at: {{times: [0.5 s]}}, set: seen, value: "velocity_x/1[{unit}]",
        probe: middle}}
studies:
  main:
    steps:
      - {{type: stationary, physics: [flow]}}
      - {{type: transient, physics: [species], span: {{end: 1 s, step: 0.5 s}}}}
      - {{type: transient, physics: [heat], span: {{end: 1 s, step: 0.5 s}}}}
output:
  formats: []
  region_aggregates: all
  region_integrals:
    mean: {{expression: "velocity_x/1[{unit}]", physics: heat, operation: mean}}
"""
    )
    report, _ = solve("taken", text)
    found, seen = _quantities(report), _seen(report)
    assert found["mean"] == pytest.approx(7, rel=1e-9)
    assert found["dose_mean"] == pytest.approx(7, rel=1e-9)
    assert seen["seen"] == pytest.approx(7, rel=1e-9)
    assert report.result is not None
    flows = {q.boundary: q.value for q in report.result.boundary_quantities}
    # a conductivity of 7 (the component is zero at the walls): nearly steady after 1 s
    assert flows["low"] == pytest.approx(7 * LENGTH, rel=0.05)
