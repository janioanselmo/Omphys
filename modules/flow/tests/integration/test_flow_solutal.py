"""Buoyancy of a dissolved species, alone and with that of heat (ADR 0063).

The flow reads the concentration in its body force, the species reads the velocity.

- **Manufactured solution** of the flow, the temperature and the concentration, with two
  buoyancies of opposite signs and different diffusivities (Lewis number 2): L2 rates 3 (P2)
  and 2 (pressure P1).
- **Square cavity** with the sides at two temperatures and two concentrations. With a Lewis
  number of 1 and the same conditions, the temperature and the concentration are one field, and the
  flow is that of heat alone at the sum of the two Rayleigh numbers: G. de Vahl Davis, Int. J.
  Numer. Meth. Fluids 3, 249-264, 1983, https://doi.org/10.1002/fld.1650030305, table V. The
  model is ``examples/flow/thermosolutal_cavity``; also with the species alone, and marched.
- **Another Lewis number**: the species drives the flow, the heat is carried and does not act,
  with a Lewis number of 2: C. Beghein, F. Haghighat and F. Allard, Int. J. Heat Mass Transfer
  35, 833-846, 1992, https://doi.org/10.1016/0017-9310(92)90251-M, table 5.
- **Opposite and equal buoyancies**: the fluid is at rest, with straight profiles of both, for any
  Lewis number.
- **A species that sites hold** (``immobile_exchange``), carried by the solved flow.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import RunReport

pytestmark = pytest.mark.integration

Solve = Callable[[str, str], tuple[RunReport, dict[str, Any]]]
Rows = Callable[[Path], list[dict[str, str]]]

EXAMPLE = Path(__file__).parents[4] / "examples" / "flow" / "thermosolutal_cavity" / "model.yaml"
CARRIED = "velocity_x: {expression: velocity_x}, velocity_y: {expression: velocity_y}"
STRATEGIES = pytest.mark.parametrize("strategy", ["segregated", "monolithic"])


def _quantities(report: RunReport) -> dict[tuple[str, str], float]:
    assert report.result is not None
    return {(q.name, q.boundary): q.value for q in report.result.boundary_quantities}


def _ranges(report: RunReport) -> dict[str, tuple[float, float]]:
    assert report.result is not None
    return {f.name: (f.minimum, f.maximum) for f in report.result.fields}


def _coupling(report: RunReport, strategy: str, *labels: str) -> dict[str, Any]:
    """The report of the coupled group, which has all of ``labels``."""
    [entry] = report.manifest["engine"]["coupling"]
    assert entry["strategy"] == strategy
    assert sorted(entry["groups"][0]) == sorted(labels)
    return dict(entry)


# -- manufactured solution -------------------------------------------------------------------
# u = (Sx Cy + y^2, -Cx Sy + x), p = Cx Cy, T = 2 + Sx Cy, c = 3 + Cx Sy
RHO, MU, WARM, HEAVY, K, D = 2.0, 0.5, 30.0, -18.0, 0.4, 0.1
SX, CX, SY, CY = (f"{f}(pi*{c}/1[m])" for c in "xy" for f in ("sin", "cos"))
X, Y = "(x/1[m])", "(y/1[m])"
UX, UY = f"({SX}*{CY} + {Y}^2)", f"({X} - {CX}*{SY})"
TEMPERATURE, CONCENTRATION = f"(2 + {SX}*{CY})", f"(3 + {CX}*{SY})"
FORCE_X = (
    f"({RHO}*({UX}*pi*{CX}*{CY} + {UY}*(2*{Y} - pi*{SX}*{SY})) - pi*{SX}*{CY} "
    f"- {MU}*(2 - 2*pi^2*{SX}*{CY}))"
)
FORCE_Y = (
    f"({RHO}*({UX}*(1 + pi*{SX}*{SY}) - {UY}*pi*{CX}*{CY}) - pi*{CX}*{SY} "
    f"- {MU}*2*pi^2*{CX}*{SY} - {WARM}*{TEMPERATURE} - ({HEAVY})*{CONCENTRATION})"
)
HEAT = f"({RHO}*pi*({UX}*{CX}*{CY} - {UY}*{SX}*{SY}) + {2 * K}*pi^2*{SX}*{CY})"
GAIN = f"(pi*({UY}*{CX}*{CY} - {UX}*{SX}*{SY}) + {2 * D}*pi^2*{CX}*{SY})"

MANUFACTURED = f"""\
schema_version: 1
name: manufactured
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [all]
  source: {{primitive: rectangle, size: [1 m, 1 m], sides: {{all: [xmin, xmax, ymin, ymax]}}}}
mesh: {{max_size: MAX_SIZE m}}
materials:
  m:
    regions: fluid
    properties:
      density: {RHO} kg/m^3
      dynamic_viscosity: {MU} Pa*s
      thermal_conductivity: {K} W/(m*K)
      heat_capacity: 1 J/(kg*K)
      diffusivity: {D} m^2/s
physics:
  flow:
    type: laminar_flow
    sources:
      - {{type: body_force, force_density_y: {{expression: "{WARM}[N/m^3]*temperature/1[K]"}}}}
      - type: body_force
        force_density_y: {{expression: "{HEAVY}[N/m^3]*concentration/1[mol/m^3]"}}
      - type: body_force
        force_density_x: {{expression: "1[N/m^3]*{FORCE_X}"}}
        force_density_y: {{expression: "1[N/m^3]*{FORCE_Y}"}}
    boundary_conditions:
      - type: wall
        boundaries: all
        wall_velocity_x: {{expression: "1[m/s]*{UX}"}}
        wall_velocity_y: {{expression: "1[m/s]*{UY}"}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    initial: {{temperature: 2 K}}
    sources:
      - {{type: advection, {CARRIED}}}
      - {{type: heat_source, power_density: {{expression: "1[W/m^3]*{HEAT}"}}}}
    boundary_conditions:
      - type: temperature
        boundaries: all
        temperature: {{expression: "1[K]*{TEMPERATURE}"}}
  species:
    type: species_transport
    discretization: {{degree: 2}}
    initial: {{concentration: 3 mol/m^3}}
    sources:
      - {{type: advection, {CARRIED}}}
      - {{type: species_source, production_rate: {{expression: "1[mol/(m^3*s)]*{GAIN}"}}}}
    boundary_conditions:
      - type: concentration
        boundaries: all
        concentration: {{expression: "1[mol/m^3]*{CONCENTRATION}"}}
studies:
  main:
    steps: [{{type: stationary, STRATEGY}}]
"""
SETTINGS = {
    "segregated": "coupling: {tolerance: 1e-9, max_iterations: 60}",
    "monolithic": "coupling_strategy: monolithic, solver: {relative_tolerance: 1e-9}",
}


@STRATEGIES
def test_manufactured_solution(strategy: str, solve: Solve) -> None:
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    sizes = (6, 12, 24)
    errors = []
    for n in sizes:
        text = MANUFACTURED.replace("MAX_SIZE", repr(1 / n))
        report, solved = solve(f"mms_{n}", text.replace("STRATEGY", SETTINGS[strategy]))
        mesh = solved["velocity"].function_space.mesh
        x, y = ufl.SpatialCoordinate(mesh)
        wave = ufl.sin(ufl.pi * x) * ufl.cos(ufl.pi * y)
        turn = ufl.cos(ufl.pi * x) * ufl.sin(ufl.pi * y)
        exact = {
            "velocity": ufl.as_vector([wave + y**2, x - turn]),
            "pressure": ufl.cos(ufl.pi * x) * ufl.cos(ufl.pi * y),
            "temperature": 2 + wave,
            "concentration": 3 + turn,
        }
        dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 8})
        found = []
        for name, value in exact.items():
            e = solved[name] - value
            square = fem.assemble_scalar(fem.form(ufl.inner(e, e) * dx))
            found.append(math.sqrt(mesh.comm.allreduce(square, op=MPI.SUM)))
        errors.append(found)
        entry = _coupling(report, strategy, "flow", "heat", "species")
    rates = np.polyfit(np.log(1 / np.array(sizes)), np.log(np.array(errors)), 1)[0]
    print(f"{strategy} MMS: rates {rates}, errors {errors}, {entry['iterations']} iterations")
    velocity, pressure, temperature, concentration = rates
    assert velocity == pytest.approx(3, abs=0.25)
    assert 1.75 <= pressure <= 3  # may converge faster, as in the flow on its own
    assert temperature == pytest.approx(3, abs=0.25)
    assert concentration == pytest.approx(3, abs=0.3)


# -- cavity with two gradients ---------------------------------------------------------------

BENCHMARK = {  # Ra: u max on x = L/2, v max on y = L/2, mean Nusselt number
    1e3: (3.649, 3.697, 1.118),
    1e4: (16.178, 19.617, 2.243),
    1e5: (34.73, 68.59, 4.519),
}
"""Table V of de Vahl Davis (1983), velocities by alpha / L."""

SIDE, CONDUCTIVITY, RHO_CP = 0.02, 0.0262, 1.177 * 1005
DIFFUSIVITY = CONDUCTIVITY / RHO_CP
THERMAL = (
    "      - {type: body_force, "
    'force_density_y: {expression: "rho*g*beta_T*(temperature - T0)"}}\n'
)


def _cavity(strategy: str = "monolithic", **parameters: float) -> str:
    text = EXAMPLE.read_text(encoding="utf-8")
    for name, value in parameters.items():
        old = next(line for line in text.splitlines() if line.startswith(f"  {name}: "))
        text = text.replace(old, f"  {name}: {value!r}", 1)
    if strategy == "segregated":
        text = _replaced(text, "coupling_strategy: monolithic", "coupling: {acceleration: aitken}")
    return text


def _replaced(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, old
    return text.replace(old, new)


def _differences(ra: float, n: float, le: float = 1.0) -> tuple[float, float]:
    """Differences of temperature (K) and of concentration (mol/m^3) between the sides."""
    viscosity = 0.71 * CONDUCTIVITY / 1005
    warm = ra * viscosity * CONDUCTIVITY * 300 / (1.177 * RHO_CP * 9.81 * SIDE**3)
    return warm, n * warm / 300 / 0.0093


def _largest(rows: list[dict[str, str]]) -> tuple[float, float]:
    """The largest velocities on the two centre lines, by alpha / L."""
    found = [
        max(float(r[f"velocity[{i}] [m/s]"]) for r in rows if r["probe"].startswith(probe))
        for i, probe in enumerate(("vertical", "horizontal"))
    ]
    return found[0] * SIDE / DIFFUSIVITY, found[1] * SIDE / DIFFUSIVITY


@pytest.mark.parametrize(
    ("ra", "n", "strategy"),
    [
        (8e3, 0.25, "monolithic"),  # the example
        (8e3, 0.25, "segregated"),
        (2e5, -0.5, "monolithic"),  # against each other: 1e5 is left
        (5e2, 1.0, "segregated"),
    ],
)
def test_two_buoyancies_with_a_lewis_number_of_one(
    ra: float, n: float, strategy: str, solve: Solve, shared_dir: Path, probe_rows: Rows
) -> None:
    report, _ = solve("both", _cavity(strategy, Ra=ra, N=n))
    entry = _coupling(report, strategy, "flow", "heat", "vapour")
    u, v = _largest(probe_rows(shared_dir / "both" / "main_flow_probes.csv"))
    warm, rich = _differences(ra, n)
    flows = _quantities(report)
    nusselt = -flows["heat_flow", "warm"] / (CONDUCTIVITY * warm)
    sherwood = -flows["molar_flow", "warm"] / (DIFFUSIVITY * rich)
    expected = BENCHMARK[ra * (1 + n)]
    print(
        f"cavity Ra {ra:.0e}, N {n}, {strategy}: {u, v, nusselt, sherwood}, benchmark {expected}, "
        f"iterations {entry['iterations']}"
    )
    allowed = 0.003 if ra * (1 + n) < 1e5 else 0.008  # as in the cavity heated only
    for value, reference in zip((u, v, nusselt), expected, strict=True):
        assert value == pytest.approx(reference, rel=allowed)
    assert sherwood == pytest.approx(nusselt, rel=1e-3)
    assert flows["molar_flow", "cold"] == pytest.approx(-flows["molar_flow", "warm"], rel=1e-5)


def _species_only(text: str) -> str:
    """The example without the heat: the flow and the vapour, both ways."""
    text = _replaced(text, THERMAL, "")
    start, end = text.index("  heat:\n"), text.index("  vapour:\n")
    return text[:start] + text[end:]


@STRATEGIES
def test_a_species_alone(strategy: str, solve: Solve, shared_dir: Path, probe_rows: Rows) -> None:
    """The buoyancy of the concentration by itself is that of heat by itself."""
    report, _ = solve("alone", _species_only(_cavity(strategy, Ra=1e4, N=1.0)))
    _coupling(report, strategy, "flow", "vapour")
    u, v = _largest(probe_rows(shared_dir / "alone" / "main_flow_probes.csv"))
    _, rich = _differences(1e4, 1.0)
    sherwood = -_quantities(report)["molar_flow", "warm"] / (DIFFUSIVITY * rich)
    print(f"species alone, {strategy}: {u, v, sherwood}")
    for value, reference in zip((u, v, sherwood), BENCHMARK[1e4], strict=True):
        assert value == pytest.approx(reference, rel=0.003)


def test_a_species_drives_the_flow_that_carries_heat(solve: Solve) -> None:
    """Solutal Rayleigh number (by D) 1e7, Lewis number 2: a mean Nusselt number of 11.7.

    The paper gives three figures, from a grid of 45 x 45 at most. By hand, on 60 to 80 cells: 5.53
    against 5.7 at a Lewis number of 5, 6.79 against 7.0 at 4, 8.68 against 8.8 at 3, and 11.65
    against 11.7 here, the same on 60 cells as on 80 to 3e-4.
    """
    lewis, ra = 2.0, 1e4  # Ra only sets the temperatures: its buoyancy is taken out
    text = _replaced(_cavity(Ra=ra, N=1e7 / lewis / ra, Le=lewis), THERMAL, "")
    for kind in ("heat_transfer", "species_transport"):
        old = f"    type: {kind}\n"
        text = _replaced(text, old, f"{old}    discretization: {{degree: 2}}\n")
    report, _ = solve("driven", text)
    _coupling(report, "monolithic", "flow", "vapour")  # the heat follows, on its own
    warm, _ = _differences(ra, 0.0)
    nusselt = -_quantities(report)["heat_flow", "warm"] / (CONDUCTIVITY * warm)
    print(f"driven by the species, Le 2: Nu {nusselt}, published 11.7")
    assert nusselt == pytest.approx(11.7, rel=0.01)


@STRATEGIES
def test_marched_to_the_steady_state(strategy: str, solve: Solve) -> None:
    """A transient step from rest ends at the stationary solution, with a Lewis number of 2."""
    text = _replaced(_cavity(strategy, Ra=8e3, N=0.25, Le=2.0), "$(L/40)", "$(L/16)")
    steady, _ = solve("steady", text)
    marched = _replaced(
        text,
        "- type: stationary",
        "- type: transient\n        scheme: bdf2\n        span: {end: 60 s, step: 1 s}",
    )
    marched = _replaced(
        marched, "type: laminar_flow", "type: laminar_flow\n    initial: {velocity: 0 m/s}"
    )
    last, _ = solve("marched", marched)
    expected, found = _quantities(steady), _quantities(last)
    print(f"marched, {strategy}: {found}, stationary {expected}")
    for name in ("heat_flow", "molar_flow"):
        assert found[name, "warm"] == pytest.approx(expected[name, "warm"], rel=1e-4)
    assert _ranges(last)["velocity"][1] == pytest.approx(_ranges(steady)["velocity"][1], rel=1e-4)


@STRATEGIES
@pytest.mark.parametrize("lewis", [1.0, 5.0])
def test_opposite_and_equal_buoyancies_leave_the_fluid_at_rest(
    lewis: float, strategy: str, solve: Solve
) -> None:
    """N = -1: straight profiles, no flow; the start, uniform fields, is not the solution."""
    text = _replaced(_cavity(strategy, Ra=1e3, N=-1.0, Le=lewis), "$(L/40)", "$(L/16)")
    report, _ = solve("rest", text)
    entry = _coupling(report, strategy, "flow", "heat", "vapour")
    warm, poor = _differences(1e3, -1.0)
    fastest = _ranges(report)["velocity"][1] * SIDE / DIFFUSIVITY
    flows = _quantities(report)
    print(f"at rest, Le {lewis}, {strategy}: {fastest}, {entry['iterations']} iterations")
    assert entry["iterations"] <= 6
    assert fastest < 1e-6  # 3.7 with either buoyancy alone
    assert -flows["heat_flow", "warm"] == pytest.approx(CONDUCTIVITY * warm, rel=1e-8)
    assert -flows["molar_flow", "warm"] == pytest.approx(DIFFUSIVITY / lewis * poor, rel=1e-8)


# -- a species that sites hold ---------------------------------------------------------------

COLUMN = """\
schema_version: 1
name: column
geometry:
  space: 2d
  regions: [bed]
  boundaries: [inlet, outlet, walls]
  source:
    primitive: rectangle
    size: [2 m, 1 m]
    sides: {inlet: xmin, outlet: xmax, walls: [ymin, ymax]}
mesh: {max_size: 0.2 m}
materials:
  m:
    regions: bed
    properties: {density: 1 kg/m^3, dynamic_viscosity: 0.1 Pa*s, diffusivity: 0.02 m^2/s}
physics:
  flow:
    type: laminar_flow
    boundary_conditions:
      - {type: inlet_velocity, boundaries: inlet, normal_velocity: INLET}
      - {type: outlet, boundaries: outlet}
      - {type: wall, boundaries: walls}
  species:
    type: species_transport
    field: c
    initial: {c: 0 mol/m^3}
    sources:
      - {type: advection, VELOCITY}
      - {type: immobile_exchange, capacity: 2 mol/m^3, capture_constant: 5 m^3/(mol*s),
         release_constant: 1 1/s}
    boundary_conditions:
      - {type: concentration, boundaries: inlet, concentration: 1 mol/m^3}
      - {type: outflow, boundaries: outlet}
studies:
  main:
    steps:
      - {type: stationary, physics: [flow]}
      - {type: transient, physics: [species], span: {start: 0 s, end: END, step: STEP}}
output: {formats: [], region_aggregates: all}
"""
PARABOLA = '{expression: "0.6[m/s]*(y/1[m])*(1 - y/1[m])"}'


def _column(
    solve: Solve, name: str, velocity: str, inlet: str, end: str, step: str
) -> tuple[dict[str, float], dict[str, float]]:
    text = COLUMN.replace("VELOCITY", velocity).replace("INLET", inlet)
    report, _ = solve(name, text.replace("END", end).replace("STEP", step))
    assert report.result is not None
    held = {
        q.name: q.value
        for q in report.result.region_quantities
        if q.region is None and q.physics == "species"
    }
    flows = {
        q.boundary: q.value for q in report.result.boundary_quantities if q.name == "molar_flow"
    }
    return held, flows


def test_sites_fed_by_the_flow_as_by_the_same_velocity_given(solve: Solve) -> None:
    """Poiseuille flow is in the discrete space: the same uptake with the parabola written."""
    given = f"velocity_x: {PARABOLA}, velocity_y: 0 m/s"
    first = _column(solve, "computed", CARRIED, PARABOLA, "4 s", "0.5 s")
    second = _column(solve, "given", given, PARABOLA, "4 s", "0.5 s")
    print("sites", first, second)
    assert first[0]["c_immobile_amount"] > first[0]["c_amount"] > 0.1
    for found, expected in zip(first, second, strict=True):
        for key, value in expected.items():
            assert found[key] == pytest.approx(value, rel=1e-8, abs=1e-10), key


def test_sites_gain_what_the_flow_brings(solve: Solve) -> None:
    """An entrance flow, not in the discrete space: one step of backward Euler, SUPG on."""
    held, flows = _column(solve, "gain", CARRIED, "0.1 m/s", "0.5 s", "0.5 s")
    gap = abs(1 + 0.5 * sum(flows.values()) / held["c_total_amount"])
    print(f"sites: |1 - inflow / gain| {gap}, {held}, {flows}")
    assert held["c_immobile_amount"] > 0.5 * held["c_amount"]
    assert gap < 1e-9


def test_sites_reach_the_equilibrium_with_what_enters(solve: Solve) -> None:
    """Long after: c = 1 mol/m^3 everywhere, the sites hold k c n / (k c + p) = 5/3."""
    held, flows = _column(solve, "full", CARRIED, "0.1 m/s", "2000 s", "20 s")
    print("sites full", held, flows)
    assert held["c_amount"] == pytest.approx(2.0, rel=1e-6)
    assert held["c_immobile_amount"] == pytest.approx(10 / 3, rel=1e-6)
    assert sum(flows.values()) == pytest.approx(0.0, abs=1e-7)
