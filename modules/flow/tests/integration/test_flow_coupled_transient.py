"""A flow and what it carries, solved together in a transient step (ADR 0018, ADR 0033).

- **Manufactured solutions** with buoyancy, a viscosity that depends on the temperature,
  inertia and advection. One lies in the discrete spaces, so its error is that of time alone:
  order 1 for backward Euler and 2 for BDF2, for the velocity, the pressure and the
  temperature. The other is linear in time, which both schemes integrate exactly, so its error
  is that of space alone: the rates of the stationary group.
- **Convection started by a temperature that decays** between two tall walls, with a species
  that decays too: both fields and the velocity they drive are products of a sine and of
  exponentials, by separation of variables.
- **The steady limit** of a heated box is its stationary solution, and a step that starts from
  it stays there, its pressure included.
- **A group of one direction** (the heat reads the flow, not the reverse) equals the flow on its
  own, and the heat on its own with the velocity given as an expression.
- **A thermal contact** between the fluid and a plate: the same, over a flow between two walls.
- **Quasi-static member**: a conductor heated by its current, whose fluid stays at rest.
- **Adaptive steps** (backward Euler) keep the error asked for.
- **Monolithic** groups give the same orders, the same steady limit and the same fields.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from omphys.interfaces.api import RunReport

pytestmark = pytest.mark.integration

Solve = Callable[[str, str], tuple[RunReport, dict[str, Any]]]
Rows = Callable[[Path], list[dict[str, str]]]

CARRIED = "velocity_x: {expression: velocity_x}, velocity_y: {expression: velocity_y}"


def _l2(function: Any, exact: Any) -> float:
    """L2 norm of ``function - exact`` over all the processes."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    mesh = function.function_space.mesh
    e = function - exact
    form = fem.form(ufl.inner(e, e) * ufl.dx(domain=mesh, metadata={"quadrature_degree": 8}))
    return math.sqrt(mesh.comm.allreduce(fem.assemble_scalar(form), op=MPI.SUM))


def _monolithic(text: str) -> str:
    """The model solved by the monolithic strategy, which has no use for ``coupling``."""
    settings = "coupling_strategy: monolithic, solver: {relative_tolerance: 1e-10}"
    return re.sub(
        r"^( *)coupling: \{.*\}$|coupling: \{[^}]*\}",
        lambda m: settings if m[1] is None else m[1] + settings.replace(", ", "\n" + m[1]),
        text,
        flags=re.MULTILINE,
    )


def _group(report: RunReport) -> dict[str, Any]:
    [entry] = report.manifest["engine"]["coupling"]
    return dict(entry)


def _ranges(report: RunReport) -> dict[str, tuple[float, float]]:
    assert report.result is not None
    return {f.name: (f.minimum, f.maximum) for f in report.result.fields}


def _quantities(report: RunReport) -> dict[tuple[str, str], float]:
    assert report.result is not None
    return {(q.name, q.boundary): q.value for q in report.result.boundary_quantities}


# -- manufactured solutions ------------------------------------------------------------------
RHO, MU, SLOPE, LIFT, K = 2.0, 0.5, 0.4, 3.0, 0.4
X, Y, T = "(x/1[m])", "(y/1[m])", "(t/1[s])"

MODEL = f"""\
schema_version: 1
name: manufactured
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [all]
  source: {{primitive: rectangle, size: [1 m, 1 m], sides: {{all: [xmin, xmax, ymin, ymax]}}}}
mesh: {{max_size: SIZE m}}
materials:
  m:
    regions: fluid
    properties:
      density: {RHO} kg/m^3
      dynamic_viscosity: {{expression: "VISCOSITY"}}
      thermal_conductivity: {K} W/(m*K)
      heat_capacity: 1 J/(kg*K)
physics:
  flow:
    type: laminar_flow
    initial: {{velocity_x: {{expression: "START_X"}}, velocity_y: {{expression: "START_Y"}}}}
    sources:
      - {{type: body_force, force_density_y: {{expression: "BUOYANCY"}}}}
      - type: body_force
        force_density_x: {{expression: "1[N/m^3]*FORCE_X"}}
        force_density_y: {{expression: "1[N/m^3]*FORCE_Y"}}
    boundary_conditions:
      - type: wall
        boundaries: all
        wall_velocity_x: {{expression: "1[m/s]*FLOW_X"}}
        wall_velocity_y: {{expression: "1[m/s]*FLOW_Y"}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    initial: {{temperature: {{expression: "START_T"}}}}
    sources:
      - {{type: advection, ADVECTION}}
      - {{type: heat_source, power_density: {{expression: "1[W/m^3]*HEAT"}}}}
    boundary_conditions:
      - {{type: temperature, boundaries: all, temperature: {{expression: "1[K]*TEMPERATURE"}}}}
studies:
  main:
    steps:
      - type: transient
        scheme: SCHEME
        span: {{end: END s, step: STEP s}}
        coupling: {{tolerance: 1e-10, max_iterations: 60}}
"""


def _filled(values: dict[str, str]) -> str:
    text = MODEL
    for key in sorted(values, key=len, reverse=True):  # FORCE_X before X-like shorter names
        text = text.replace(key, values[key])
    return text


# In the spaces (P2, P1, P2): u = G (y^2, x^2), p = G (x + y - 1), T = 2 + H x y, with
# G = 1 + sin(2 t) / 2 and H = cos(2 t); mu = MU (1 + SLOPE (T - 2)), buoyancy LIFT T along y.
G, H = f"(1 + sin(2*{T})/2)", f"cos(2*{T})"
MU_T = f"({MU}*(1 + {SLOPE}*{H}*{X}*{Y}))"


def _turn(along: str) -> str:
    """Divergence of the stress along the axis of a row, whose coordinate is ``along``."""
    return f"(2*{MU_T}*{G} + 2*{MU * SLOPE}*{G}*({X} + {Y})*{H}*{along})"


IN_TIME = {
    "VISCOSITY": f"{MU}[Pa*s]*(1 + {SLOPE}*(temperature/1[K] - 2))",
    "BUOYANCY": f"{LIFT}[N/m^3]*temperature/1[K]",
    "START_X": f"1[m/s]*{Y}^2",
    "START_Y": f"1[m/s]*{X}^2",
    "START_T": f"1[K]*(2 + {X}*{Y})",
    "FLOW_X": f"{G}*{Y}^2",
    "FLOW_Y": f"{G}*{X}^2",
    "TEMPERATURE": f"(2 + {H}*{X}*{Y})",
    "FORCE_X": f"({RHO}*(cos(2*{T})*{Y}^2 + 2*{G}^2*{X}^2*{Y}) + {G} - {_turn(X)})",
    "FORCE_Y": (
        f"({RHO}*(cos(2*{T})*{X}^2 + 2*{G}^2*{Y}^2*{X}) + {G} - {_turn(Y)} "
        f"- {LIFT}*(2 + {H}*{X}*{Y}))"
    ),
    "HEAT": f"({RHO}*(-2*sin(2*{T})*{X}*{Y} + {G}*{H}*({X}^3 + {Y}^3)))",
    "ADVECTION": CARRIED,
}


@pytest.mark.parametrize(
    ("scheme", "order", "strategy"),
    [
        ("backward_euler", 1, "segregated"),
        ("bdf2", 2, "segregated"),
        ("backward_euler", 1, "monolithic"),
        ("bdf2", 2, "monolithic"),
    ],
)
def test_order_in_time(scheme: str, order: int, strategy: str, solve: Solve) -> None:
    import ufl

    end, errors, counts = 0.8, [], (16, 32)
    g, h = 1 + math.sin(2 * end) / 2, math.cos(2 * end)
    for count in counts:
        text = _filled(
            {**IN_TIME, "SCHEME": scheme, "SIZE": "0.5", "END": str(end), "STEP": f"{end / count}"}
        )
        if strategy == "monolithic":
            text = _monolithic(text)
        report, solved = solve(f"time_{scheme}_{count}", text)
        x, y = ufl.SpatialCoordinate(solved["velocity"].function_space.mesh)
        exact = {
            "velocity": g * ufl.as_vector([y**2, x**2]),
            "pressure": g * (x + y - 1),
            "temperature": 2 + h * x * y,
        }
        errors.append([_l2(solved[name], value) for name, value in exact.items()])
        entry = _group(report)
    rates = np.log2(np.array(errors[:-1]) / np.array(errors[1:]))
    assert entry["strategy"] == strategy
    each = entry["iterations"] / entry["solves"]
    print(f"{scheme}, {strategy}: rates {rates}, errors {errors}, {each:.1f} iterations")
    assert rates[-1] == pytest.approx([order] * 3, abs=0.2)
    assert max(errors[-1]) < (0.03 if order == 1 else 2e-3)


# Linear in time, A = 1 + t: u = A (Sx Cy + y^2, x - Cx Sy), p = A Cx Cy, T = 2 + A Sx Cy, with
# S, C the sine and cosine of pi x or pi y; mu = MU exp(-FALL (T - 2)).
FALL = 0.8
SX, CX, SY, CY = (f"{f}(pi*{c}/1[m])" for c in "xy" for f in ("sin", "cos"))
A, WAVE = f"(1 + {T})", f"{SX}*{CY}"
UX, UY = f"({WAVE} + {Y}^2)", f"({X} - {CX}*{SY})"
TX, TY = f"(pi*{CX}*{CY})", f"(-pi*{SX}*{SY})"
MU_X = f"({MU}*exp(-{FALL}*{A}*{WAVE}))"
SHEAR = f"({Y} + 0.5)"  # eps_xy / A; eps_xx = -eps_yy = A TX
IN_SPACE = {
    "VISCOSITY": f"{MU}[Pa*s]*exp(-{FALL}*(temperature/1[K] - 2))",
    "BUOYANCY": f"{LIFT}[N/m^3]*temperature/1[K]",
    "START_X": f"1[m/s]*{UX}",
    "START_Y": f"1[m/s]*{UY}",
    "START_T": f"1[K]*(2 + {WAVE})",
    "FLOW_X": f"{A}*{UX}",
    "FLOW_Y": f"{A}*{UY}",
    "TEMPERATURE": f"(2 + {A}*{WAVE})",
    "FORCE_X": (
        f"({RHO}*({UX} + {A}^2*({UX}*{TX} + {UY}*(2*{Y} - pi*{SX}*{SY}))) - {A}*pi*{SX}*{CY} "
        f"- {MU_X}*{A}*(2 - 2*pi^2*{WAVE}) "
        f"+ {2 * FALL}*{MU_X}*{A}^2*({TX}*{TX} + {SHEAR}*{TY}))"
    ),
    "FORCE_Y": (
        f"({RHO}*({UY} + {A}^2*({UX}*(1 + pi*{SX}*{SY}) - {UY}*{TX})) - {A}*pi*{CX}*{SY} "
        f"- {MU_X}*{A}*2*pi^2*{CX}*{SY} "
        f"+ {2 * FALL}*{MU_X}*{A}^2*({SHEAR}*{TX} - {TX}*{TY}) - {LIFT}*(2 + {A}*{WAVE}))"
    ),
    "HEAT": f"({RHO}*({WAVE} + {A}^2*({UX}*{TX} + {UY}*{TY})) + {2 * K}*pi^2*{A}*{WAVE})",
    "ADVECTION": CARRIED,
}


def test_order_in_space(solve: Solve) -> None:
    """Rates 3 (velocity and temperature, P2) and 2 or more (pressure, P1), as when stationary."""
    import ufl

    errors, sizes = [], (8, 16)
    for n in sizes:
        times = {"SCHEME": "bdf2", "SIZE": repr(1 / n), "END": "0.2", "STEP": "0.1"}
        _, solved = solve(f"space_{n}", _filled({**IN_SPACE, **times}))
        x, y = ufl.SpatialCoordinate(solved["velocity"].function_space.mesh)
        wave = ufl.sin(ufl.pi * x) * ufl.cos(ufl.pi * y)
        turn = ufl.cos(ufl.pi * x) * ufl.sin(ufl.pi * y)
        exact = {
            "velocity": 1.2 * ufl.as_vector([wave + y**2, x - turn]),
            "pressure": 1.2 * ufl.cos(ufl.pi * x) * ufl.cos(ufl.pi * y),
            "temperature": 2 + 1.2 * wave,
        }
        errors.append([_l2(solved[name], value) for name, value in exact.items()])
    rates = np.polyfit(np.log(1 / np.array(sizes)), np.log(np.array(errors)), 1)[0]
    print(f"space: rates {rates}, errors {errors}")
    assert rates[0] == pytest.approx(3, abs=0.25)
    assert 1.75 <= rates[1] <= 3
    assert rates[2] == pytest.approx(3, abs=0.25)


# -- a group of one direction ----------------------------------------------------------------


@pytest.mark.parametrize("scheme", ["backward_euler", "bdf2"])
def test_a_flow_that_reads_nothing_equals_each_physics_on_its_own(
    scheme: str, solve: Solve
) -> None:
    """The flow is exact in the discrete spaces and, linear in time, in both schemes."""
    a = f"(1 + {T})"  # u = A (y^2, x^2), p = 0 but for a constant, mu = MU
    values = {
        **IN_TIME,
        "VISCOSITY": f"{MU}[Pa*s]",
        "BUOYANCY": "0[N/m^3]",
        "FLOW_X": f"{a}*{Y}^2",
        "FLOW_Y": f"{a}*{X}^2",
        "FORCE_X": f"({RHO}*({Y}^2 + 2*{a}^2*{X}^2*{Y}) - {2 * MU}*{a})",
        "FORCE_Y": f"({RHO}*({X}^2 + 2*{a}^2*{Y}^2*{X}) - {2 * MU}*{a})",
        "HEAT": "5",
        "TEMPERATURE": f"(2 + {X})",
        "ADVECTION": f"streamline_stabilization: 0, {CARRIED}",
        "SCHEME": scheme,
        "SIZE": "0.25",
        "END": "0.5",
        "STEP": "0.1",
    }
    text = _filled(values)
    report, solved = solve(f"one_way_{scheme}", text)
    entry = _group(report)
    assert [list(g) for g in entry["groups"]] == [["flow"], ["heat"]]
    assert entry["iterations"] == 0  # no sweeps: one solve of each an instant
    flow = solved["velocity"]
    exact = _ranges(report)
    alone, _ = solve(
        f"flow_{scheme}",
        text.replace("- type: transient", "- physics: [flow]\n" + 8 * " " + "type: transient"),
    )
    for name in ("velocity", "pressure"):
        assert _ranges(alone)[name] == pytest.approx(exact[name], abs=1e-8), name
    for key, value in _quantities(alone).items():
        assert _quantities(report)[key] == pytest.approx(value, abs=1e-8), key
    import ufl

    x, y = ufl.SpatialCoordinate(flow.function_space.mesh)
    assert _l2(flow, 1.5 * ufl.as_vector([y**2, x**2])) < 1e-9
    if scheme == "bdf2":  # the heat on its own has no BDF2
        return
    given = CARRIED
    for axis in ("X", "Y"):
        given = given.replace(
            f"{{expression: velocity_{axis.lower()}}}",
            f'{{expression: "1[m/s]*{values[f"FLOW_{axis}"]}"}}',
        )
    start, end = text.index("  flow:\n"), text.index("  heat:\n")
    text = text[:start] + text[end:].replace(CARRIED, given)
    heat, _ = solve("heat", text)
    assert "coupling" not in heat.manifest["engine"]
    assert _ranges(heat)["temperature"] == pytest.approx(exact["temperature"], abs=1e-8)
    flows = _quantities(heat)
    assert flows
    for key, value in flows.items():
        assert _quantities(report)[key] == pytest.approx(value, abs=1e-7), key


TOUCHING = f"""\
schema_version: 1
name: touching
geometry:
  space: 2d
  regions: [fluid, slab]
  boundaries: [floor, inlet, outlet, top]
  interfaces: {{wet: {{between: [fluid, slab]}}}}
  source:
    shapes:
      duct: {{primitive: rectangle, size: [2 m, 1 m]}}
      plate: {{primitive: rectangle, size: [2 m, 1 m], origin: [0 m, 1 m]}}
    regions: {{fluid: duct, slab: plate}}
    boundaries: {{floor: duct.ymin, inlet: duct.xmin, outlet: duct.xmax, top: plate.ymax}}
mesh: {{max_size: 0.5 m}}
materials:
  m:
    regions: [fluid, slab]
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: 1 Pa*s
      thermal_conductivity: 1 W/(m*K)
      heat_capacity: 1 J/(kg*K)
physics:
  flow:
    type: laminar_flow
    regions: [fluid]
    initial: {{velocity_x: {{expression: "y/1[s]"}}}}
    boundary_conditions:
      - {{type: outlet, boundaries: [inlet, outlet]}}
      - {{type: wall, boundaries: floor}}
      - {{type: wall, boundaries: wet, wall_velocity_x: 1 m/s}}
  heat:
    type: heat_transfer
    initial: {{temperature: 300 K}}
    sources: [{{type: advection, regions: [fluid], {CARRIED}}}]
    boundary_conditions:
      - {{type: temperature, boundaries: inlet, temperature: 300 K}}
      - {{type: heat_flux, boundaries: top, heat_flux: 100 W/m^2}}
      - {{type: thermal_contact, boundaries: wet, contact_resistance: 0.5 m^2*K/W}}
studies:
  main: {{steps: [{{type: transient, span: {{end: 0.6 s, step: 0.2 s}}}}]}}
"""


def test_a_thermal_contact_beside_the_flow(solve: Solve) -> None:
    """Couette flow, exact in the discrete space, against its velocity as an expression."""
    report, _ = solve("touching", TOUCHING)
    start, end = TOUCHING.index("  flow:\n"), TOUCHING.index("  heat:\n")
    given = 'velocity_x: {expression: "y/1[s]"}, velocity_y: 0 m/s'
    alone, _ = solve("given", (TOUCHING[:start] + TOUCHING[end:]).replace(CARRIED, given))
    print(_ranges(report), _ranges(alone))
    expected = _ranges(alone)["temperature"]
    assert expected[1] > 310
    assert _ranges(report)["temperature"] == pytest.approx(expected, abs=1e-8)
    for key, value in _quantities(alone).items():
        assert _quantities(report)[key] == pytest.approx(value, abs=1e-7), key


# -- closed form -----------------------------------------------------------------------------
# Walls at x = 0 and 1 m; theta = exp(-K_T pi^2 t) sin(pi x), c = exp(-K_C pi^2 t) sin(pi x),
# rho = 1: w_t = NU w_xx + B (theta + c), from rest.
NU, K_T, K_C, LIFTS = 0.1, 0.05, 0.02, 1.0

DECAY = f"""\
schema_version: 1
name: decay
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
      thermal_conductivity: {K_T} W/(m*K)
      heat_capacity: 1 J/(kg*K)
      diffusivity: {K_C} m^2/s
physics:
  flow:
    type: laminar_flow
    initial: {{velocity: 0 m/s}}
    sources:
      - type: body_force
        force_density_y:
          expression: "{LIFTS}[N/m^3]*((temperature/1[K] - 300) + concentration/1[mol/m^3])"
    boundary_conditions:
      - {{type: wall, boundaries: walls}}
      - {{type: outlet, boundaries: ends}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    initial: {{temperature: {{expression: "300[K] + 1[K]*sin(pi*x/1[m])"}}}}
    sources: [{{type: advection, {CARRIED}}}]
    boundary_conditions: [{{type: temperature, boundaries: walls, temperature: 300 K}}]
  species:
    type: species_transport
    discretization: {{degree: 2}}
    initial: {{concentration: {{expression: "1[mol/m^3]*sin(pi*x/1[m])"}}}}
    sources: [{{type: advection, {CARRIED}}}]
    boundary_conditions:
      - {{type: concentration, boundaries: walls, concentration: 0 mol/m^3}}
      - {{type: outflow, boundaries: ends}}
studies:
  main:
    steps:
      - type: transient
        scheme: SCHEME
        span: {{end: 1 s, step: STEP s}}MORE
        coupling: {{tolerance: 1e-9}}
"""


def _decayed(time: float) -> tuple[float, float, float]:
    """Amplitudes of the velocity, the temperature and the concentration at ``time`` (s)."""
    viscous = math.exp(-NU * math.pi**2 * time)
    fields = [math.exp(-k * math.pi**2 * time) for k in (K_T, K_C)]
    driven = (LIFTS * (f - viscous) for f, k in zip(fields, (K_T, K_C), strict=True))
    velocity = sum(d / (math.pi**2 * (NU - k)) for d, k in zip(driven, (K_T, K_C), strict=True))
    return velocity, fields[0], fields[1]


@pytest.mark.parametrize(
    ("scheme", "step", "more", "tolerance"),
    [
        ("bdf2", 0.05, "", 2e-3),
        ("backward_euler", 0.1, "\n        adaptive: {tolerance: 1e-3}", 1e-2),
    ],
    ids=["bdf2", "adaptive"],
)
def test_convection_started_by_fields_that_decay(
    scheme: str, step: float, more: str, tolerance: float, solve: Solve
) -> None:
    import ufl

    text = DECAY.replace("SCHEME", scheme).replace("STEP", repr(step)).replace("MORE", more)
    report, solved = solve(f"decay_{scheme}", text)
    entry = _group(report)
    assert sorted(entry["groups"][0]) == ["flow", "heat", "species"]
    x = ufl.SpatialCoordinate(solved["velocity"].function_space.mesh)[0]
    mode = ufl.sin(ufl.pi * x)
    velocity, temperature, concentration = _decayed(1.0)
    size = math.sqrt(0.25 / 2)  # L2 norm of the mode
    errors = {
        "velocity": _l2(solved["velocity"], velocity * ufl.as_vector([0 * x, mode])) / velocity,
        "temperature": _l2(solved["temperature"], 300 + temperature * mode) / temperature,
        "concentration": _l2(solved["concentration"], concentration * mode) / concentration,
    }
    steps = entry.get("adaptive", {}).get("accepted", 1 / step)
    print(
        f"decay, {scheme}: {errors}, {steps} steps, "
        f"{entry['iterations'] / entry['solves']:.1f} sweeps a solve"
    )
    assert max(errors.values()) / size < tolerance


# -- the steady limit ------------------------------------------------------------------------

LIFTED = "710[N/m^3]*(temperature/1[K] - 0.5)"
BOX = f"""\
schema_version: 1
name: box
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [hot, cold, others]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{hot: xmin, cold: xmax, others: [ymin, ymax]}}
mesh: {{max_size: 0.125 m}}
materials:
  m:
    regions: fluid
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: 0.71 Pa*s
      thermal_conductivity: 1 W/(m*K)
      heat_capacity: 1 J/(kg*K)
physics:
  flow:
    type: laminar_flow
    initial: {{velocity: 0 m/s}}
    sources:
      - {{type: body_force, force_density_y: {{expression: "{LIFTED}"}}}}
    boundary_conditions: [{{type: wall, boundaries: [hot, cold, others]}}]
  heat:
    type: heat_transfer
    initial: {{temperature: 0.5 K}}
    sources: [{{type: advection, {CARRIED}}}]
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 1 K}}
      - {{type: temperature, boundaries: cold, temperature: 0 K}}
studies:
  main: {{steps: [STEPS]}}
probes:
  middle: {{point: [0.3 m, 0.6 m]}}
"""
TIGHT = "coupling: {tolerance: 1e-9, max_iterations: 60}"
STATIONARY = f"{{type: stationary, {TIGHT}}}"


def test_the_steady_limit_is_the_stationary_solution(
    solve: Solve, shared_dir: Path, probe_rows: Rows
) -> None:
    """Ra 1e3, Pr 0.71 (convection and conduction of the same size)."""
    late, first, second = (
        f"{{type: transient, scheme: {scheme}, span: {{end: {end} s, step: 0.1 s}}, {TIGHT}}}"
        for scheme, end in (("bdf2", 3), ("backward_euler", 0.2), ("bdf2", 0.2))
    )
    steady, _ = solve("steady", BOX.replace("STEPS", STATIONARY))
    marched, _ = solve("late", BOX.replace("STEPS", late))
    entry = _group(marched)
    print(f"{entry['iterations'] / entry['solves']:.1f} sweeps a solve", _ranges(marched))
    expected, flows = _ranges(steady), _quantities(steady)
    scale = max(map(abs, expected["velocity"]))
    for name, size in {"velocity": scale, "temperature": 1.0, "pressure": 710.0}.items():
        assert _ranges(marched)[name] == pytest.approx(expected[name], abs=1e-6 * size), name
    assert _quantities(marched)["heat_flow", "hot"] == pytest.approx(
        flows["heat_flow", "hot"], rel=1e-6
    )
    # from the stationary solution nothing moves, not even the pressure of the first instant;
    # the last step starts from the transient one before it
    solve("kept", BOX.replace("STEPS", f"{STATIONARY}, {first}, {second}"))
    folder = shared_dir / "kept"
    for stem, column, size in (
        ("main_step{}_flow_pressure", "pressure [Pa]", 710.0),
        ("main_step{}_flow", "velocity[1] [m/s]", scale),
        ("main_step{}_heat", "temperature [K]", 1.0),
    ):
        values = [
            float(row[column])
            for n in (1, 2, 3)
            for row in probe_rows(folder / f"{stem.format(n)}_probes.csv")
        ]
        assert len(values) == 1 + 3 + 3
        assert values == pytest.approx([values[0]] * 7, abs=1e-6 * size), stem


def test_a_monolithic_step_equals_the_segregated_one(solve: Solve) -> None:
    """At rest from the first instant, then moving, with fixed and with adaptive steps."""
    for name, more in (
        ("bdf2", "scheme: bdf2, span: {end: 0.3 s, step: 0.05 s}"),
        ("adaptive", "adaptive: {tolerance: 0.1}, span: {end: 0.02 s, step: 0.01 s}"),
    ):
        text = BOX.replace("STEPS", f"{{type: transient, {more}, {TIGHT}}}")
        text = text.replace("0.125 m", "0.25 m")
        sweeps, _ = solve(name, text)
        newton, _ = solve(f"{name}_monolithic", _monolithic(text))
        first, second = _group(sweeps), _group(newton)
        print(name, first["iterations"], "sweeps", second["iterations"], "iterations")
        assert second["strategy"] == "monolithic"
        assert second["iterations"] < first["iterations"]
        for field, limits in _ranges(sweeps).items():
            size = max(map(abs, limits))
            assert _ranges(newton)[field] == pytest.approx(limits, abs=1e-6 * size), field


# -- a quasi-static member -------------------------------------------------------------------

HEATED = f"""\
schema_version: 1
name: heated
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [low, high, sides]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{low: ymin, high: ymax, sides: [xmin, xmax]}}
mesh: {{max_size: 0.5 m}}
materials:
  m:
    regions: fluid
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: 1 Pa*s
      thermal_conductivity: 1 W/(m*K)
      heat_capacity: 1 J/(kg*K)
      electrical_conductivity: {{expression: "2[S/m]*(1 + 0.5*(temperature/1[K] - 300))"}}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {{type: electric_potential, boundaries: high, electric_potential: 1 V}}
      - {{type: ground, boundaries: low}}
  flow:
    type: laminar_flow
    initial: {{velocity: 0 m/s}}
    sources:
      - {{type: body_force, force_density_y: {{expression: "5[N/m^3]*(temperature/1[K] - 299)"}}}}
    boundary_conditions: [{{type: wall, boundaries: [low, high, sides]}}]
  heat:
    type: heat_transfer
    initial: {{temperature: 300 K}}
    sources: [{{type: advection, {CARRIED}}}]
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
state_variables:
  dose: {{physics: heat, unit: "1", rate: "(temperature/1[K] - 299)/1[s]", initial: 0}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: 0.4 s, step: 0.1 s}}
        coupling: {{tolerance: 1e-10, max_iterations: 60}}
probes:
  middle: {{point: [0.3 m, 0.6 m]}}
output: {{boundary_series: true}}
"""


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_a_conductor_heated_by_its_current(
    strategy: str, solve: Solve, shared_dir: Path, probe_rows: Rows
) -> None:
    """Uniform: T' = 2 (1 + (T - 300) / 2) K/s, so 1 + s = 1 / (1 - dt) at each step.

    The fluid stays at rest under the pressure ``5 (T - 299) (y - 1/2)``; the state variable
    is integrated after each step, in the first order of the scheme.
    """
    text = HEATED if strategy == "segregated" else _monolithic(HEATED)
    report, _ = solve("heated", text)
    assert _group(report)["strategy"] == strategy
    ranges = _ranges(report)
    rise = 2 * ((1 / 0.9) ** 4 - 1)
    assert ranges["temperature"] == pytest.approx((300 + rise,) * 2, abs=1e-8)
    assert ranges["pressure"] == pytest.approx((-2.5 * (1 + rise), 2.5 * (1 + rise)), rel=1e-7)
    assert max(map(abs, ranges["velocity"])) < 1e-9
    assert ranges["electric_potential"] == pytest.approx((0, 1), abs=1e-9)
    rows = probe_rows(shared_dir / "heated" / "main_heat_dose_probes.csv")
    sizes = [1 + 2 * ((1 / 0.9) ** n - 1) for n in range(5)]
    dose = float(rows[-1]["dose [1]"])
    print(ranges, _group(report), dose, sizes)
    assert 0.1 * sum(sizes[:4]) <= dose <= 0.1 * sum(sizes[1:]) * (1 + 1e-9)


def test_a_heat_capacity_that_depends_on_the_temperature(solve: Solve) -> None:
    """The heat stored, ``s + s^2 / 2`` with ``s = T - 300``, grows linearly, to 4 J/m^3."""
    text = HEATED
    for old, new in (
        (HEATED[HEATED.index("couplings:") : HEATED.index("studies:")], ""),
        (HEATED[HEATED.index("  electric:") : HEATED.index("  flow:")], ""),
        (f"advection, {CARRIED}", "heat_source, power_density: 10 W/m^3"),
        (
            "heat_capacity: 1 J/(kg*K)",
            "heat_capacity: {table: {temperature: [300 K, 304 K], "
            "value: [1 J/(kg*K), 5 J/(kg*K)]}}",
        ),
        ("- type: transient", "- type: transient\n        scheme: bdf2"),
    ):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    report, _ = solve("stored", text)
    ranges = _ranges(report)
    print(ranges)
    assert ranges["temperature"] == pytest.approx((302, 302), abs=1e-8)
    assert ranges["pressure"] == pytest.approx((-7.5, 7.5), rel=1e-7)
