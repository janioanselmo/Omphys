"""Implicitly coupled state variables in a transient group with a flow (ADR 0033, ADR 0042).

- **Every reader and every carrier at once.** Between two tall walls: a species that sites hold
  (``immobile_exchange``, ADR 0061), a heat physics with a variable of its own whose rate reads the
  temperature and the velocity, and a flow driven by the species, by the sites and by that
  variable. The sines across the gap stay sines, so backward Euler steps their amplitudes by one
  matrix of five rows, which is the exact answer in time.
- **A closed box where the flow turns**, with sites that fill and a rate that is not affine in its
  variable: nothing is lost, also over adaptive steps of which some are rejected.
- **A stationary step**, where the sites are at their equilibrium.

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

CARRIED = "velocity_x: {expression: velocity_x}, velocity_y: {expression: velocity_y}"
STRATEGIES = pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
SETTINGS = {
    "segregated": "coupling: {tolerance: 1e-9, max_iterations: 60}",
    "monolithic": "coupling_strategy: monolithic",
}


def _group(report: RunReport, strategy: str, *labels: str) -> dict[str, Any]:
    """The report of the coupled group of the physics ``labels``."""
    [entry] = report.manifest["engine"]["coupling"]
    assert entry["strategy"] == strategy
    assert sorted(entry["groups"][0]) == sorted(labels)
    return dict(entry)


def _means(report: RunReport) -> dict[str, float]:
    assert report.result is not None
    return {q.name: q.value for q in report.result.region_quantities if q.region is None}


# -- between two walls -----------------------------------------------------------------------
# Walls at x = 0 and 1 m, unit density and heat capacity. Amplitudes of sin(pi x): v of the upward
# velocity, c, h of what the sites hold (few taken), e of T - 300 K, y of the variable "dose":
#   v' = -NU pi^2 v + LIFT (c + HOLD h) - DRAG y    c' = -(D pi^2 + K) c + P h    h' = K c - P h
#   e' = -ALPHA pi^2 e + HEAT y                     y' = BY_SPEED v + BY_HEAT e - LOSS y
NU, D, ALPHA = 0.1, 0.05, 0.08
K, P, SITES = 1.5, 0.5, 1e6
LIFT, HOLD, DRAG, HEAT = 2.0, 0.7, 1.0, 1.5
BY_SPEED, BY_HEAT, LOSS = 3.0, 2.0, 1.0
SPEED = 0.5  # m/s at the start; it does not change sign, so norm(velocity) is a sine too

COLUMN = f"""\
schema_version: 1
name: column
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [walls, ends]
  source:
    primitive: rectangle
    size: [1 m, 0.25 m]
    sides: {{walls: [xmin, xmax], ends: [ymin, ymax]}}
mesh: {{max_size: 0.125 m}}
materials:
  m:
    regions: fluid
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: {NU} Pa*s
      diffusivity: {D} m^2/s
      thermal_conductivity: {ALPHA} W/(m*K)
      heat_capacity: 1 J/(kg*K)
physics:
  flow:
    type: laminar_flow
    initial: {{velocity_x: 0 m/s, velocity_y: {{expression: "{SPEED}[m/s]*sin(pi*x/1[m])"}}}}
    sources:
      - type: body_force
        force_density_y:
          expression: >-
            {LIFT}[N/m^3]*(c + {HOLD}*c_immobile)/1[mol/m^3] - {DRAG}[N/m^3]*dose
    boundary_conditions:
      - {{type: wall, boundaries: walls}}
      - {{type: outlet, boundaries: ends}}
  species:
    type: species_transport
    field: c
    discretization: {{degree: 2}}
    initial: {{c: {{expression: "1[mol/m^3]*sin(pi*x/1[m])"}}}}
    sources:
      - {{type: advection, {CARRIED}}}
      - {{type: immobile_exchange, capacity: {SITES} mol/m^3, release_constant: {P} 1/s,
         capture_constant: {K / SITES} m^3/(mol*s)}}
    boundary_conditions:
      - {{type: concentration, boundaries: walls, concentration: 0 mol/m^3}}
      - {{type: outflow, boundaries: ends}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    initial: {{temperature: 300 K}}
    sources:
      - {{type: advection, {CARRIED}}}
      - {{type: heat_source, power_density: {{expression: "{HEAT}[W/m^3]*dose"}}}}
    boundary_conditions: [{{type: temperature, boundaries: walls, temperature: 300 K}}]
state_variables:
  dose:
    physics: heat
    unit: "1"
    initial: 0
    coupling: implicit
    rate: >-
      {BY_SPEED}[1/m]*norm(velocity) + {BY_HEAT}[1/s]*(temperature - 300[K])/1[K]
      - {LOSS}[1/s]*dose
studies:
  main:
    steps: [{{type: transient, span: {{end: 1 s, step: 0.1 s}}, STRATEGY}}]
output: {{formats: [], region_aggregates: all}}
"""


def _stepped(steps: int, dt: float) -> list[float]:
    """Amplitudes of v, c, h, e and y after backward Euler steps."""
    import numpy as np

    pi2 = math.pi**2
    rates = np.array(
        [
            [-NU * pi2, LIFT, LIFT * HOLD, 0, -DRAG],
            [0, -D * pi2 - K, P, 0, 0],
            [0, K, -P, 0, 0],
            [0, 0, 0, -ALPHA * pi2, HEAT],
            [BY_SPEED, 0, 0, BY_HEAT, -LOSS],
        ]
    )
    found = np.array([SPEED, 1.0, 0.0, 0.0, 0.0])
    for _ in range(steps):
        found = np.linalg.solve(np.eye(5) - dt * rates, found)
    return found.tolist()


def _tied(text: str) -> str:
    """The column with periodic ends instead of open ones, for every physics."""
    text = text.replace("ends: [ymin, ymax]", "low: ymin, high: ymax")
    text = text.replace("boundaries: [walls, ends]", "boundaries: [walls, low, high]")
    text = text.replace("      - {type: outlet, boundaries: ends}\n", "")
    text = text.replace("      - {type: outflow, boundaries: ends}\n", "")
    ends = "{type: periodic, source: low, target: high, translation: [0 m, 0.25 m]}"
    return text.replace("state_variables:\n", f"constraints: {{ends: {ends}}}\nstate_variables:\n")


@pytest.mark.parametrize(
    ("strategy", "periodic", "speed_read"),
    [
        ("segregated", False, "norm(velocity)"),
        ("monolithic", False, "norm(velocity)"),
        ("segregated", True, "norm(velocity)"),
        ("segregated", False, "velocity_y"),  # by component (ADR 0063)
        ("monolithic", False, "velocity_y"),
    ],
)
def test_every_equation_reads_the_end_of_the_step(
    strategy: str, periodic: bool, speed_read: str, solve: Solve
) -> None:
    """The flow, the species and the heat, each with the variables of the others."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    text = COLUMN.replace("STRATEGY", SETTINGS[strategy]).replace("norm(velocity)", speed_read)
    report, solved = solve("column", _tied(text) if periodic else text)
    _group(report, strategy, "flow", "heat", "species")
    speed, mobile, held, warm, dose = _stepped(10, 0.1)
    mesh = solved["velocity"].function_space.mesh
    mode = ufl.sin(ufl.pi * ufl.SpatialCoordinate(mesh)[0])
    apart = solved["velocity"] - speed * ufl.as_vector([0 * mode, mode])
    square = fem.assemble_scalar(fem.form(ufl.inner(apart, apart) * ufl.dx))
    error = math.sqrt(mesh.comm.allreduce(square, op=MPI.SUM) / 0.125) / speed
    found = _means(report)
    mean = 2 / math.pi  # of the sine
    got = {
        "c": found["c_mean"] / mean,
        "held": found["c_immobile_mean"] / mean,
        "warm": (found["temperature_mean"] - 300) / mean,
        "dose": found["dose_mean"] / mean,
    }
    exact = {"c": mobile, "held": held, "warm": warm, "dose": dose}
    print(
        f"column, {strategy}, periodic {periodic}, {speed_read}: velocity error {error}, "
        f"{got} against {exact}"
    )
    assert error < 1e-3
    for name, value in exact.items():
        assert got[name] == pytest.approx(value, rel=1e-3), name


# -- in a box ---------------------------------------------------------------------------------
# The fluid rises where the species is and turns: a Rayleigh number, by D, of 1e4. The sites fill;
# the rate of "stored" is quadratic in it, so its end value is found by iterations.
UPTAKE = "(20*(temperature - 300[K])/1[K]*(2 - stored) - 5*stored^2)"
BOX = f"""\
schema_version: 1
name: box
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [fed, closed]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{fed: xmin, closed: [xmax, ymin, ymax]}}
mesh: {{max_size: 0.1 m}}
materials:
  m:
    regions: fluid
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: 1 Pa*s
      diffusivity: 1 m^2/s
      thermal_conductivity: 1 W/(m*K)
      heat_capacity: 1 J/(kg*K)
physics:
  flow:
    type: laminar_flow
    initial: {{velocity: 0 m/s}}
    sources:
      - type: body_force
        force_density_y: {{expression: "1e4[N/m^3]*c/1[mol/m^3] + 5e3[N/m^3]*stored"}}
    boundary_conditions: [{{type: wall, boundaries: [fed, closed]}}]
  species:
    type: species_transport
    field: c
    initial: {{c: {{expression: "1[mol/m^3]*(1 - tanh((x - 0.3[m])/0.1[m]))"}}}}
    sources:
      - {{type: advection, {CARRIED}}}
      - {{type: immobile_exchange, capacity: 2 mol/m^3, release_constant: 5 1/s,
         capture_constant: 20 m^3/(mol*s)}}
  heat:
    type: heat_transfer
    initial: {{temperature: {{expression: "300[K] + 1[K]*(1 - tanh((x - 0.3[m])/0.1[m]))"}}}}
    sources:
      - {{type: advection, {CARRIED}}}
      - {{type: heat_source, power_density: {{expression: "-1[W/m^3]*{UPTAKE}"}}}}
state_variables:
  stored:
    physics: heat
    unit: "1"
    initial: 0
    coupling: implicit
    rate: "{UPTAKE}/1[s]"
studies:
  main:
    steps: [{{type: transient, span: {{end: END s, step: STEP s}}, STRATEGY}}]
output: {{formats: [], region_aggregates: all}}
"""


def _boxed(end: str, step: str, strategy: str, more: str = "") -> str:
    text = BOX.replace("END", end).replace("STEP", step)
    return text.replace("STRATEGY", more + SETTINGS[strategy])


def _totals(report: RunReport) -> tuple[float, float]:
    """What the box holds, free and held: of the species (mol/m), and of the heat (J/m)."""
    found = _means(report)
    return found["c_total_amount"], found["temperature_mean"] - 300 + found["stored_mean"]


def test_a_box_that_turns_loses_nothing(solve: Solve) -> None:
    """The totals stay from one instant to the next; both strategies give the same fields."""
    found = {}
    for strategy in SETTINGS:
        report, _ = solve(f"box_{strategy}", _boxed("0.04", "0.02", strategy))
        _group(report, strategy, "flow", "heat", "species")
        first, _ = solve(f"first_{strategy}", _boxed("0.02", "0.02", strategy))
        assert report.result is not None
        fastest = next(f.maximum for f in report.result.fields if f.name == "velocity")
        kept = [a / b - 1 for a, b in zip(_totals(report), _totals(first), strict=True)]
        found[strategy] = {**_means(report), "fastest": fastest}
        print(f"box, {strategy}: change of the totals {kept}, {found[strategy]}")
        assert fastest > 5  # carries more than the diffusion does: a Peclet number above 5
        assert found[strategy]["stored_mean"] > 0.1
        assert max(map(abs, kept)) < 1e-8
    for name, value in found["monolithic"].items():
        assert found["segregated"][name] == pytest.approx(value, rel=1e-6, abs=1e-6), name


@STRATEGIES
def test_a_rejected_step_gives_the_variables_back(strategy: str, solve: Solve) -> None:
    """The variables go back to the start of a step that is taken again."""
    adaptive = "adaptive: {tolerance: 2e-2}, "
    report, _ = solve("adaptive", _boxed("0.02", "0.02", strategy, adaptive))
    first, _ = solve("start", _boxed("1e-6", "1e-6", strategy))
    steps = {k: v for k, v in report.manifest["engine"].items() if k.startswith("time_steps")}
    kept = [a / b - 1 for a, b in zip(_totals(report), _totals(first), strict=True)]
    print(f"adaptive, {strategy}: change of the totals {kept}, {steps}")
    assert steps["time_steps_rejected"] > 0
    assert max(map(abs, kept)) < 1e-8


# The same box in a steady state: held at 1 and 0.2 mol/m^3 on two sides, without the heat.
STEADY = f"""\
schema_version: 1
name: steady
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [rich, poor, others]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{rich: xmin, poor: xmax, others: [ymin, ymax]}}
mesh: {{max_size: 0.125 m}}
materials:
  m:
    regions: fluid
    properties: {{density: 1 kg/m^3, dynamic_viscosity: 1 Pa*s, diffusivity: 1 m^2/s}}
physics:
  flow:
    type: laminar_flow
    sources:
      - {{type: body_force, force_density_y: {{expression: "2e3[N/m^3]*c/1[mol/m^3]"}}}}
    boundary_conditions: [{{type: wall, boundaries: [rich, poor, others]}}]
  species:
    type: species_transport
    field: c
    sources:
      - {{type: advection, {CARRIED}}}
      - {{type: immobile_exchange, capacity: 2 mol/m^3, release_constant: 5 1/s,
         capture_constant: 20 m^3/(mol*s)}}
    boundary_conditions:
      - {{type: concentration, boundaries: rich, concentration: 1 mol/m^3}}
      - {{type: concentration, boundaries: poor, concentration: 0.2 mol/m^3}}
studies:
  main: {{steps: [{{type: stationary, STRATEGY}}]}}
output: {{formats: [], region_aggregates: all}}
"""


@STRATEGIES
def test_a_steady_state_holds_the_equilibrium(strategy: str, solve: Solve) -> None:
    """The sites take nothing any more: the fields without them, and k c n / (k c + p) held."""
    text = STEADY.replace("STRATEGY", SETTINGS[strategy])
    before, rest = text.split("      - {type: immobile_exchange")
    after = rest[rest.index("    boundary_conditions") :]
    report, _ = solve("steady", text)
    _group(report, strategy, "flow", "species")
    without, _ = solve("without", before + after)
    found, plain = _means(report), _means(without)
    print(f"steady, {strategy}: {found} against {plain}")
    assert found["c_mean"] == pytest.approx(plain["c_mean"], rel=1e-9)
    assert found["c_immobile_max"] == pytest.approx(20 * 1 * 2 / (20 * 1 + 5), rel=1e-9)
    assert found["c_immobile_min"] == pytest.approx(20 * 0.2 * 2 / (20 * 0.2 + 5), rel=1e-3)
