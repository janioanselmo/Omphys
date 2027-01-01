"""Joule heat in a moving medium: the order of the elements with streamline stabilisation.

SUPG tests the whole residual, so the heat of a coupling has to be in it: left out, the error is
of order 2 with any degree (and was). The manufactured fields, with X = x / 1 m and Y = y / 1 m,
are ``V = X^2 / 2 + Y`` and ``T = 300 + 10 sin(pi X) cos(pi Y) g(t)``, with sigma linear in T;
the medium moves at ``(1, 0.5) m/s`` with a cell Péclet number of 1.4 to 11. ``g = 1`` in a
stationary step; in a transient one it is linear in time, where backward Euler adds no error.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

S = "sin(pi*x/1[m])*cos(pi*y/1[m])"
S_X = "pi*cos(pi*x/1[m])*cos(pi*y/1[m])"
S_Y = "(-pi)*sin(pi*x/1[m])*sin(pi*y/1[m])"
K = 0.005  # W/(m K)

MODEL = f"""\
schema_version: 1
name: moving
geometry:
  space: 2d
  regions: [moving, still]
  boundaries: [walls]
  interfaces: {{joint: {{between: [moving, still]}}}}
  source:
    shapes:
      a: {{primitive: rectangle, size: [0.5 m, 1 m]}}
      b: {{primitive: rectangle, size: [0.5 m, 1 m], origin: [0.5 m, 0 m]}}
    regions: {{moving: a, still: b}}
    boundaries: {{walls: [a.xmin, a.ymin, a.ymax, b.xmax, b.ymin, b.ymax]}}
mesh: {{max_size: SIZE m}}
materials:
  m:
    regions: [moving, still]
    properties:
      thermal_conductivity: {K} W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
      electrical_conductivity:
        table: {{temperature: [250 K, 350 K], value: [0.5 S/m, 1.5 S/m]}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: DEGREE}}
    boundary_conditions:
      - type: electric_potential
        boundaries: walls
        electric_potential: {{expression: "1[V]*((x/1[m])^2/2 + y/1[m])"}}
    sources:
      - type: current_source
        current_source: {{expression: "CURRENT"}}
  heat:
    type: heat_transfer
    discretization: {{degree: DEGREE}}
    initial: {{temperature: {{expression: "300[K] + 10[K]*{S}"}}}}
    boundary_conditions:
      - type: temperature
        boundaries: walls
        temperature: {{expression: "300[K] + 10[K]*{S}*TIME"}}
    sources:
      - type: advection
        regions: MOVING
        velocity_x: 1 m/s
        velocity_y: 0.5 m/s
HEAT
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main:
    steps:
      - {{STEP, coupling_strategy: STRATEGY, solver: {{relative_tolerance: 1e-11}}COUPLING}}
output:
  formats: []
  region_integrals:
    error:
      expression: "((temperature - 300[K])/10[K] - {S}*TIME)^2"
      physics: heat
"""

RISING = "(1 + t/1[s])"


def _text(size: float, degree: int, strategy: str, moving: str, rising: bool) -> str:
    time = RISING if rising else "1"
    sigma = f"(1 + 0.1*{S}*{time})"
    gradient = f"({S_X}*x/1[m] + {S_Y})"  # grad s . grad V, with grad V = (X, 1)
    still = (
        f"{'10*' + S if rising else '0'} + {K * 20 * math.pi**2!r}*{S}*{time}"
        f" - {sigma}*((x/1[m])^2 + 1)"
    )
    carried = f"{still} + 10*({S_X} + 0.5*({S_Y}))*{time}"
    powers = {"moving": carried, "still": carried if "still" in moving else still}
    heat = "\n".join(
        f"      - type: heat_source\n        regions: {region}\n"
        f'        power_density: {{expression: "({power})*1[W/m^3]"}}'
        for region, power in powers.items()
    )
    return (
        MODEL.replace("HEAT\n", heat + "\n")
        .replace("CURRENT", f"-({sigma} + 0.1*{gradient}*{time})*1[A/m^3]")
        .replace(
            "{STEP",
            "{type: transient, scheme: backward_euler, span: {end: 1 s, step: 0.5 s}"
            if rising
            else "{type: stationary",
        )
        .replace(
            "COUPLING",
            ", coupling: {tolerance: 1e-11, max_iterations: 100}"
            if strategy == "segregated"
            else "",
        )
        .replace("TIME", time)
        .replace("SIZE", repr(size))
        .replace("DEGREE", str(degree))
        .replace("STRATEGY", strategy)
        .replace("MOVING", moving)
    )


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
@pytest.mark.parametrize(
    ("moving", "rising"),
    [("[moving, still]", False), ("[moving, still]", True), ("moving", False)],
    ids=["stationary", "transient", "one_region"],
)
@pytest.mark.parametrize("degree", [1, 2])
def test_the_order_of_the_elements(
    strategy: str,
    moving: str,
    rising: bool,
    degree: int,
    write_model: Callable[[str, str], Path],
) -> None:
    sizes, errors = (1 / 9, 1 / 18, 1 / 36), []
    for size in sizes:
        name = f"n{round(1 / size)}"
        path = write_model(name, _text(size, degree, strategy, moving, rising))
        report = run(path, path.parent / name)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        last = [q for q in report.result.region_quantities if q.region is None]
        [error] = [q.value for q in last if q.name == "error"]
        errors.append(math.sqrt(error))
    rates = [math.log2(a / b) for a, b in pairwise(errors)]
    print(f"{strategy} {moving} rising={rising} P{degree}: rates {rates}, errors {errors}")
    assert rates[-1] > degree + 0.8


SLIDING = """\
schema_version: 1
name: sliding
geometry:
  space: 2d
  regions: [hot, cold]
  boundaries: [inlet, outlet]
  interfaces: {joint: {between: [hot, cold]}}
  source:
    shapes:
      a: {primitive: rectangle, size: [0.5 m, 1 m]}
      b: {primitive: rectangle, size: [0.5 m, 1 m], origin: [0.5 m, 0 m]}
    regions: {hot: a, cold: b}
    boundaries: {inlet: [a.ymin, b.ymin], outlet: [a.ymax, b.ymax]}
mesh: {max_size: 0.15 m}
materials:
  a: {regions: hot, properties: &given {thermal_conductivity: 0.01 W/(m*K), density: 1 kg/m^3,
      heat_capacity: 1 J/(kg*K), electrical_conductivity: 3 S/m}}
  b: {regions: cold, properties: {<<: *given, electrical_conductivity: 1 S/m}}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: ground, boundaries: inlet}
      - {type: electric_potential, boundaries: outlet, electric_potential: 2 V}
  heat:
    type: heat_transfer
    discretization: {degree: 2}
    boundary_conditions:
      - {type: temperature, boundaries: inlet, temperature: 300 K}
      - {type: thermal_contact, boundaries: joint, contact_resistance: 10 m^2*K/W}
    sources:
      - {type: advection, velocity_y: 1 m/s}
HEAT
studies: {main: {steps: [{type: stationary}]}}
probes:
  a: {point: [0.2 m, 0.33 m]}
  b: {point: [0.45 m, 0.8 m]}
  c: {point: [0.55 m, 0.8 m]}
  d: {point: [0.8 m, 0.52 m]}
"""


def test_a_temperature_that_jumps(write_model: Callable[[str, str], Path]) -> None:
    """On each side of a contact the heat is taken as the same heat given as a source."""
    coupling = (
        "couplings: {joule: {type: joule_heating, physics: {electric: electric, heat: heat}}}"
    )
    given = "\n".join(
        f"      - {{type: heat_source, regions: {region}, power_density: {power} W/m^3}}"
        for region, power in (("hot", 12), ("cold", 4))
    )
    found = {}
    for name, text in (("coupled", coupling), ("given", given)):
        path = write_model(name, SLIDING.replace("HEAT", text))
        report = run(path, path.parent / name)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        found[name] = [p.minimum - 300 for p in report.result.probes if p.field == "temperature"]
    print(found)
    assert found["coupled"] == pytest.approx(found["given"], rel=1e-8)
    assert found["coupled"][0] == pytest.approx(12 * 0.33, rel=1e-3)  # Q y / (rho c_p u)
