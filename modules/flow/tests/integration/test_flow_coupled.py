"""A flow and what it carries, coupled both ways in a stationary step (ADR 0018, ADR 0033).

The flow reads the temperature (or a concentration) in its body force and its viscosity,
the others read its velocity: one group, segregated or monolithic.

- **Manufactured solution** with buoyancy, a viscosity that falls with the temperature,
  inertia and advection: L2 rates 2 (temperature P1) and 3 (P2), 2 (pressure P1) and, for
  the velocity (P2), that of the temperature, whose error it feels through the buoyancy.
- **Side-heated square cavity** against G. de Vahl Davis, "Natural convection of air in a
  square cavity: a bench mark numerical solution", Int. J. Numer. Meth. Fluids 3, 249-264,
  1983, https://doi.org/10.1002/fld.1650030305, table V, at Ra 1e3, 1e4 and 1e5. The model is
  ``examples/flow/heated_cavity``.
- **Couette flow with a viscosity exponential in the temperature** and **convection between
  two tall walls at different temperatures** (buoyancy of heat and of a species), against
  their closed forms.
- **A flow that does not feel the temperature**, solved as a member of a group, equals the one
  solved on its own; relaxation, Aitken's and Anderson's mixing give one answer.
- **A fluid at rest** under a stable stratification converges; a pipe (axisymmetric) driven by
  buoyancy; a cavity behind a solid wall (flow on one region, temperature on both).
- **Monolithic**: the same cases, the cavity also at Ra 1e6; the fields of the segregated group;
  the quadratic convergence of Newton's method, which only the exact Jacobian gives.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import RunReport

pytestmark = pytest.mark.integration

Solve = Callable[[str, str], tuple[RunReport, dict[str, Any]]]

EXAMPLE = Path(__file__).parents[4] / "examples" / "flow" / "heated_cavity" / "model.yaml"
CARRIED = "velocity_x: {expression: velocity_x}, velocity_y: {expression: velocity_y}"


def _quantities(report: RunReport) -> dict[tuple[str, str], float]:
    assert report.result is not None
    return {(q.name, q.boundary): q.value for q in report.result.boundary_quantities}


def _ranges(report: RunReport) -> dict[str, tuple[float, float]]:
    assert report.result is not None
    return {f.name: (f.minimum, f.maximum) for f in report.result.fields}


STRATEGIES = pytest.mark.parametrize("strategy", ["segregated", "monolithic"])


def _solved_as(text: str, strategy: str) -> str:
    """The model with that strategy; a monolithic group has no use for ``coupling``."""
    if strategy == "segregated":
        return text
    start = text.index("coupling: {")
    end = text.index("}", start) + 1
    settings = "coupling_strategy: monolithic, solver: {relative_tolerance: 1e-9}"
    return f"{text[:start]}{settings}{text[end:]}"


def _coupling(report: RunReport, strategy: str = "segregated") -> dict[str, Any]:
    """The report of the coupled group; it is the flow's and the others'."""
    [entry] = report.manifest["engine"]["coupling"]
    assert entry["strategy"] == strategy
    assert "flow" in entry["groups"][0]
    if strategy == "monolithic":
        assert entry["linear_solver"]["newton_iterations"] == entry["iterations"]
    return dict(entry)


def _l2(function: Any, exact: Any, dx: Any) -> float:
    """L2 norm of ``function - exact`` over all the processes."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    e = function - exact
    comm = function.function_space.mesh.comm
    return math.sqrt(
        comm.allreduce(fem.assemble_scalar(fem.form(ufl.inner(e, e) * dx)), op=MPI.SUM)
    )


# -- manufactured solution -------------------------------------------------------------------
# u = (Sx Cy + y^2, -Cx Sy + x), p = Cx Cy, T = 2 + Sx Cy, with S, C the sine and cosine of
# pi x or pi y; mu = MU exp(-FALL (T - 2)), buoyancy LIFT T along y.
RHO, MU, FALL, LIFT, K = 2.0, 0.5, 0.8, 30.0, 0.4
SX, CX, SY, CY = (f"{f}(pi*{c}/1[m])" for c in "xy" for f in ("sin", "cos"))
X, Y = "(x/1[m])", "(y/1[m])"
UX, UY, TEMPERATURE = f"({SX}*{CY} + {Y}^2)", f"({X} - {CX}*{SY})", f"(2 + {SX}*{CY})"
VISCOSITY = f"({MU}*exp(-{FALL}*({TEMPERATURE} - 2)))"
TX, TY = f"(pi*{CX}*{CY})", f"(-pi*{SX}*{SY})"
STRETCH, SHEAR = f"(pi*{CX}*{CY})", f"({Y} + 0.5)"  # eps_xx = -eps_yy, eps_xy
FORCE_X = (
    f"({RHO}*({UX}*pi*{CX}*{CY} + {UY}*(2*{Y} - pi*{SX}*{SY})) - pi*{SX}*{CY} "
    f"- {VISCOSITY}*(2 - 2*pi^2*{SX}*{CY}) "
    f"+ {2 * FALL}*{VISCOSITY}*({STRETCH}*{TX} + {SHEAR}*{TY}))"
)
FORCE_Y = (
    f"({RHO}*({UX}*(1 + pi*{SX}*{SY}) - {UY}*pi*{CX}*{CY}) - pi*{CX}*{SY} "
    f"- {VISCOSITY}*2*pi^2*{CX}*{SY} "
    f"+ {2 * FALL}*{VISCOSITY}*({SHEAR}*{TX} - {STRETCH}*{TY}) - {LIFT}*{TEMPERATURE})"
)
HEAT = f"({RHO}*({UX}*{TX} + {UY}*{TY}) + {2 * K}*pi^2*{SX}*{CY})"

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
      dynamic_viscosity: {{expression: "{MU}[Pa*s]*exp(-{FALL}*(temperature/1[K] - 2))"}}
      thermal_conductivity: {K} W/(m*K)
      heat_capacity: 1 J/(kg*K)
physics:
  flow:
    type: laminar_flow
    sources:
      - {{type: body_force, force_density_y: {{expression: "{LIFT}[N/m^3]*temperature/1[K]"}}}}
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
    discretization: {{degree: DEGREE}}
    initial: {{temperature: 2 K}}
    sources:
      - {{type: advection, {CARRIED}}}
      - {{type: heat_source, power_density: {{expression: "1[W/m^3]*{HEAT}"}}}}
    boundary_conditions:
      - type: temperature
        boundaries: all
        temperature: {{expression: "1[K]*{TEMPERATURE}"}}
studies:
  main:
    steps: [{{type: stationary, coupling: {{tolerance: 1e-9, max_iterations: 60}}}}]
"""


@pytest.mark.parametrize(
    ("degree", "sizes", "strategy"),
    [
        (1, (8, 16, 32), "segregated"),
        (2, (6, 12, 24), "segregated"),
        (2, (6, 12, 24), "monolithic"),
    ],
)
def test_manufactured_solution(
    degree: int, sizes: tuple[int, ...], strategy: str, solve: Solve
) -> None:
    import numpy as np
    import ufl

    errors = []
    for n in sizes:
        text = MANUFACTURED.replace("MAX_SIZE", repr(1 / n)).replace("DEGREE", str(degree))
        report, solved = solve(f"mms_{degree}_{n}", _solved_as(text, strategy))
        mesh = solved["velocity"].function_space.mesh
        x, y = ufl.SpatialCoordinate(mesh)
        wave = ufl.sin(ufl.pi * x) * ufl.cos(ufl.pi * y)
        turn = ufl.cos(ufl.pi * x) * ufl.sin(ufl.pi * y)
        exact = {
            "velocity": ufl.as_vector([wave + y**2, x - turn]),
            "pressure": ufl.cos(ufl.pi * x) * ufl.cos(ufl.pi * y),
            "temperature": 2 + wave,
        }
        dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 8})
        errors.append([_l2(solved[name], value, dx) for name, value in exact.items()])
        sweeps = _coupling(report, strategy)["iterations"]
    rates = np.polyfit(np.log(1 / np.array(sizes)), np.log(np.array(errors)), 1)[0]
    print(
        f"{strategy} MMS, temperature P{degree}: rates {rates}, errors {errors}, {sweeps} sweeps"
    )
    velocity, pressure, temperature = rates
    # the error of the temperature, through the buoyancy, is an error of the velocity
    assert velocity == pytest.approx(degree + 1, abs=0.25)
    assert 1.75 <= pressure <= 3  # may converge faster, as in the flow on its own
    assert temperature == pytest.approx(degree + 1, abs=0.25)


def test_a_monolithic_group_converges_quadratically_to_the_segregated_one(
    solve: Solve, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Buoyancy, mu(T), inertia and advection: an error in any block of the Jacobian shows."""
    from omphys.infrastructure.fenicsx.fields_block import _GroupTest

    text = MANUFACTURED.replace("MAX_SIZE", "0.125").replace("DEGREE", "2")
    text = text.replace("tolerance: 1e-9", "tolerance: 1e-10")
    first, _ = solve("sweeps", text)
    changes: list[float] = []
    tested = _GroupTest.__call__

    def noting(test: _GroupTest, *args: Any) -> int:
        reason = tested(test, *args)
        changes.append(max(test.changes.values(), default=math.inf))
        return reason

    monkeypatch.setattr(_GroupTest, "__call__", noting)
    second, _ = solve("newton", _solved_as(text, "monolithic"))
    entry = _coupling(second, "monolithic")
    print(f"Newton's changes {changes}; {_coupling(first)['iterations']} sweeps")
    assert len(changes) == entry["iterations"] + 1 <= 9
    # each change is at most of the size of the square of the last one, down to round-off
    assert min(changes) < 1e-7
    for last, new in pairwise(changes[1:]):
        assert new < max(2 * last**2, 1e-12)
    assert entry["linear_solver"]["type"] == "direct"
    for name, limits in _ranges(first).items():
        assert _ranges(second)[name] == pytest.approx(limits, abs=1e-7), name
    for key, value in _quantities(first).items():
        assert _quantities(second)[key] == pytest.approx(value, abs=1e-6), key


# -- side-heated cavity ----------------------------------------------------------------------

BENCHMARK = {  # Ra: u max on x = L/2, its y; v max on y = L/2, its x; mean Nusselt number
    1e3: (3.649, 0.813, 3.697, 0.178, 1.118),
    1e4: (16.178, 0.823, 19.617, 0.119, 2.243),
    1e5: (34.73, 0.855, 68.59, 0.066, 4.519),
    1e6: (64.63, 0.850, 219.36, 0.0379, 8.800),
}
"""Table V of de Vahl Davis (1983): velocities by alpha / L, lengths by L."""


QUADRATIC = "discretization: {degree: 2}"


@pytest.mark.parametrize(
    ("rayleigh", "strategy"),
    [
        *((rayleigh, "segregated") for rayleigh in (1e3, 1e4, 1e5)),
        *((rayleigh, "monolithic") for rayleigh in (1e3, 1e4, 1e5, 1e6)),
    ],
)
def test_heated_cavity(
    rayleigh: float,
    strategy: str,
    solve: Solve,
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    text = EXAMPLE.read_text(encoding="utf-8").replace("Ra: 1e4", f"Ra: {rayleigh!r}")
    if strategy == "monolithic":
        text = _solved_as(text, strategy).replace("monolithic, ", "monolithic\n        ")
    elif rayleigh > 1e4:
        text = text.replace(
            "coupling: {acceleration: aitken}", "coupling: {relaxation: 0.2, max_iterations: 200}"
        )
    if rayleigh > 1e5:  # its boundary layers are thin
        text = text.replace("max_size: $(L/40)", "max_size: $(L/60)")
        text = text.replace("type: heat_transfer", "type: heat_transfer\n    " + QUADRATIC)
    name = f"cavity_{rayleigh:.0f}"
    report, _ = solve(name, text)
    side, conductivity, rho_cp = 0.02, 0.0262, 1.177 * 1005
    viscosity = 0.71 * conductivity / 1005
    delta = (
        rayleigh * viscosity * conductivity * 300 / (1.177 * rho_cp * 9.81 * side**3)
    )  # K, with beta = 1 / 300 K
    scale = conductivity / rho_cp / side  # alpha / L
    rows = probe_rows(shared_dir / name / "main_flow_probes.csv")

    def largest(probe: str, component: str, along: str) -> tuple[float, float]:
        points = [
            (float(r[component]) / scale, float(r[along]) / side)
            for r in rows
            if r["probe"].startswith(probe)
        ]
        assert len(points) == 401
        return max(points)

    u, y = largest("vertical", "velocity[0] [m/s]", "y [m]")
    v, x = largest("horizontal", "velocity[1] [m/s]", "x [m]")
    flows = _quantities(report)
    nusselt = -flows["heat_flow", "warm"] / (conductivity * delta)
    found = (u, y, v, x, nusselt)
    expected = BENCHMARK[rayleigh]
    entry = _coupling(report, strategy)
    assert report.result is not None
    print(
        f"cavity Ra {rayleigh:.0e}, {strategy}: found {found}, benchmark {expected}; iterations "
        f"{entry['iterations']}, {report.result.info}"
    )
    # Table VII: errors of 0.1, 0.2, 0.3 and 1 %; at 1e5 the velocity of this mesh adds 0.6 %
    allowed = 0.003 if rayleigh < 1e5 else 0.008 if rayleigh < 1e6 else 0.01
    for value, reference in zip((u, v, nusselt), expected[::2], strict=True):
        assert value == pytest.approx(reference, rel=allowed)
    if strategy == "monolithic":
        assert entry["iterations"] <= 14
    assert y == pytest.approx(expected[1], abs=0.005)
    assert x == pytest.approx(expected[3], abs=0.005)
    assert flows["heat_flow", "cold"] == pytest.approx(-flows["heat_flow", "warm"], rel=1e-5)
    assert entry["residuals"]["flow"] <= 1e-6
    assert entry["changes"]["flow"] <= 1e-6


# -- closed forms ----------------------------------------------------------------------------

BETWEEN = """\
schema_version: 1
name: between
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [left, right, ends]
  source:
    primitive: rectangle
    size: [1 m, 2 m]
    sides: {left: xmin, right: xmax, ends: [ymin, ymax]}
mesh: {max_size: 0.25 m}
materials:
  m:
    regions: fluid
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: VISCOSITY
      thermal_conductivity: 1 W/(m*K)
      heat_capacity: 1 J/(kg*K)
      diffusivity: 1 m^2/s
physics:
  flow:
    type: laminar_flow
    discretization: {degree: 3}
    options: {inertia: "INERTIA"}
    sources: [SOURCE]
    boundary_conditions:
      - {type: wall, boundaries: left}
      - {type: wall, boundaries: right, wall_velocity_y: LID}
      - {ENDS, boundaries: ends}
  heat:
    type: heat_transfer
    initial: {temperature: 300 K}
    sources: [{type: advection, CARRIED}]
    boundary_conditions:
      - {type: temperature, boundaries: left, temperature: 299 K}
      - {type: temperature, boundaries: right, temperature: 301 K}
  species:
    type: species_transport
    initial: {concentration: 0 mol/m^3}
    sources: [{type: advection, CARRIED}]
    boundary_conditions:
      - {type: concentration, boundaries: left, concentration: 0 mol/m^3}
      - {type: concentration, boundaries: right, concentration: 2 mol/m^3}
      - {type: outflow, boundaries: ends}
studies:
  main: {steps: [{type: stationary, coupling: {tolerance: 1e-10, max_iterations: 60}}]}
"""


def _between(**values: str) -> str:
    text = BETWEEN.replace("CARRIED", CARRIED)
    defaults = {
        "VISCOSITY": "1 Pa*s",
        "INERTIA": "true",
        "SOURCE": "",
        "LID": "0 m/s",
        "ENDS": "type: outlet",
    }
    for key, value in {**defaults, **values}.items():
        text = text.replace(key, value)
    return text


def test_couette_flow_with_a_viscosity_that_falls_with_the_temperature(solve: Solve) -> None:
    """mu = exp(-(T - 300)): u = (exp(2 x) - 1) / (exp(2) - 1), shear stress 2 e / (e^2 - 1).

    The ends have that velocity: next to an ``outlet`` the L2 rate of P3 falls from 4 to 3.
    """
    import ufl

    text = _between(
        VISCOSITY='{expression: "1[Pa*s]*exp(-(temperature/1[K] - 300))"}',
        LID="1 m/s",
        ENDS="type: inlet_velocity, velocity_y: "
        "{expression: '1[m/s]*(exp(2*x/1[m]) - 1)/(exp(2) - 1)'}",
    )
    errors = []
    for size in (0.25, 0.125):
        name = f"couette_{size}"
        report, solved = solve(name, text.replace("0.25 m", f"{size} m"))
        mesh = solved["velocity"].function_space.mesh
        x = ufl.SpatialCoordinate(mesh)[0]
        exact = ufl.as_vector([0 * x, (ufl.exp(2 * x) - 1) / (math.e**2 - 1)])
        dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 10})
        errors.append(_l2(solved["velocity"], exact, dx) / math.sqrt(2))
        drag = _quantities(report)["force_y", "right"]
    shear = 2 * math.e / (math.e**2 - 1)
    print(f"Couette mu(T): errors {errors}, drag {drag}, exact {-2 * shear}")
    assert errors[1] < 5e-5
    assert math.log2(errors[0] / errors[1]) > 3.5
    assert drag == pytest.approx(-2 * shear, rel=1e-4)


@pytest.mark.parametrize(
    ("inertia", "strategy"),
    [("true", "segregated"), ("false", "segregated"), ("true", "monolithic")],
)
def test_convection_between_two_tall_walls(inertia: str, strategy: str, solve: Solve) -> None:
    """Buoyancy B (s - 1/2), s = x / H, half of it thermal: u = -(B H^2 / 6 mu)(z^3 - z / 4)."""
    import ufl

    lift = 60.0  # N/m^3 between the walls
    source = (
        "{type: body_force, force_density_y: {expression: "
        f'"{lift / 4}[N/m^3]*((temperature/1[K] - 300) + (concentration/1[mol/m^3] - 1))"}}}}'
    )
    text = _solved_as(_between(SOURCE=source, INERTIA=inertia), strategy)
    report, solved = solve(f"slot_{inertia}", text)
    mesh = solved["velocity"].function_space.mesh
    x = ufl.SpatialCoordinate(mesh)[0]
    z = x - 0.5
    exact = {
        "velocity": ufl.as_vector([0 * x, -lift / 6 * (z**3 - z / 4)]),
        "pressure": 0 * x,
        "temperature": 299 + 2 * x,
        "concentration": 2 * x,
    }
    dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 8})
    errors = {name: _l2(solved[name], value, dx) for name, value in exact.items()}
    entry = _coupling(report, strategy)
    print(f"slot, inertia {inertia}, {strategy}: {errors}, iterations {entry['iterations']}")
    assert sorted(entry["groups"][0]) == ["flow", "heat", "species"]
    assert errors["velocity"] < 1e-8
    assert errors["pressure"] < 1e-7
    assert errors["temperature"] < 1e-7
    assert errors["concentration"] < 1e-8


PIPE = """\
schema_version: 1
name: pipe
geometry:
  space: 2d_axisymmetric
  regions: [fluid]
  boundaries: [bottom, top, wall]
  source:
    primitive: rectangle
    size: [1 m, 3 m]
    sides: {bottom: ymin, top: ymax, wall: xmax}
mesh: {max_size: 0.25 m}
materials:
  m:
    regions: fluid
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: {table: {temperature: [300 K, 320 K], value: [3 Pa*s, 1 Pa*s]}}
      thermal_conductivity: 1 W/(m*K)
      heat_capacity: 1 J/(kg*K)
physics:
  flow:
    type: laminar_flow
    sources:
      - type: body_force
        force_density_z: {expression: "0.8[N/m^3]*(temperature/1[K] - 300)"}
    boundary_conditions:
      - {type: outlet, boundaries: [bottom, top]}
      - {type: wall, boundaries: wall}
  heat:
    type: heat_transfer
    initial: {temperature: 310 K}
    sources:
      - type: advection
        velocity_r: {expression: velocity_r}
        velocity_z: {expression: velocity_z}
    boundary_conditions:
      - {type: temperature, boundaries: bottom, temperature: 310 K}
studies:
  main: {steps: [{type: stationary, coupling: {tolerance: 1e-9}}]}
"""


@STRATEGIES
def test_a_pipe_driven_by_its_buoyancy(strategy: str, solve: Solve) -> None:
    """Uniform 310 K: 8 N/m^3 and 2 Pa s, so u_max = B R^2 / 4 mu = 1 m/s, Q = pi / 2."""
    report, _ = solve("pipe", _solved_as(PIPE, strategy))
    ranges, flows = _ranges(report), _quantities(report)
    assert ranges["velocity"][1] == pytest.approx(1.0, rel=1e-7)
    assert flows["volumetric_flow", "top"] == pytest.approx(math.pi / 2, rel=1e-7)
    assert flows["force_z", "wall"] == pytest.approx(8 * math.pi * 3, rel=1e-7)
    assert ranges["temperature"] == pytest.approx((310.0, 310.0), rel=1e-9)
    assert report.result is not None
    assert not report.result.warnings


def test_a_viscosity_table_left_by_the_temperature_is_warned_about_once(solve: Solve) -> None:
    report, _ = solve("range", PIPE.replace("[300 K, 320 K]", "[300 K, 305 K]"))
    assert report.result is not None
    [warning] = report.result.warnings
    assert (warning.physics, warning.field) == ("flow", "temperature")
    assert warning.property == "dynamic_viscosity"
    assert warning.limits == (300.0, 305.0)


# -- the group against the flow on its own ---------------------------------------------------

BOX = """\
schema_version: 1
name: box
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [hot, cold, others]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {hot: xmin, cold: xmax, others: [ymin, ymax]}
mesh: {max_size: 0.125 m}
materials:
  m:
    regions: [fluid]
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: 0.71 Pa*s
      thermal_conductivity: 1 W/(m*K)
      heat_capacity: 1 J/(kg*K)
physics:
  flow:
    type: laminar_flow
    regions: [fluid]
    sources: [SOURCE]
    boundary_conditions: [{type: wall, boundaries: WALLS}]
  heat:
    type: heat_transfer
    sources: [{type: advection, regions: [fluid], CARRIED}]
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 1 K}
      - {type: temperature, boundaries: cold, temperature: 0 K}
studies:
  main: {steps: [{type: stationary, coupling: {COUPLING}}]}
""".replace("CARRIED", CARRIED)
LIFTED = "710[N/m^3]*(temperature/1[K] - 0.5)"
BUOYANT = f'{{type: body_force, force_density_y: {{expression: "{LIFTED}"}}}}'


def _box(source: str = BUOYANT, coupling: str = "tolerance: 1e-9, max_iterations: 60") -> str:
    text = BOX.replace("SOURCE", source).replace("COUPLING", coupling)
    return text.replace("WALLS", "[hot, cold, others]")


def test_a_member_that_reads_nothing_equals_the_flow_on_its_own(solve: Solve) -> None:
    force = "500[N/m^3]*x/1[m]"
    alone = _box(f'{{type: body_force, force_density_y: {{expression: "{force}"}}}}')
    reading = _box(
        "{type: body_force, force_density_y: {expression: "
        f'"{force} + 1e-30[N/m^3]*temperature/1[K]"}}}}'
    )
    first, _ = solve("alone", alone)
    assert not first.manifest["engine"].get("coupling")
    second, _ = solve("member", reading)
    _coupling(second)
    for name, limits in _ranges(first).items():
        scale = max(map(abs, limits))
        assert _ranges(second)[name] == pytest.approx(limits, abs=1e-8 * scale), name
    expected = _quantities(first)
    found = _quantities(second)
    assert found.keys() == expected.keys()
    for key, value in expected.items():
        size = max(abs(v) for (name, _), v in expected.items() if name[:5] == key[0][:5])
        assert found[key] == pytest.approx(value, abs=1e-7 * size + 1e-12), key


def test_every_acceleration_gives_the_same_answer(solve: Solve) -> None:
    found = {}
    for name, more in {
        "plain": "",
        "relaxed": ", relaxation: 0.7",
        "aitken": ", acceleration: aitken",
        "anderson": ", acceleration: anderson",
    }.items():
        report, _ = solve(name, _box(coupling=f"tolerance: 1e-8, max_iterations: 60{more}"))
        found[name] = -_quantities(report)["heat_flow", "hot"], _ranges(report)["velocity"][1]
        print(name, found[name], _coupling(report)["iterations"])
    for value in found.values():
        assert value == pytest.approx(found["plain"], rel=1e-6)


@STRATEGIES
def test_a_fluid_at_rest_converges(strategy: str, solve: Solve) -> None:
    """Warm above, cold below: conduction, and a velocity that is only round-off."""
    text = _box().replace("hot: xmin, cold: xmax, others: [ymin, ymax]", "SIDES")
    text = text.replace("SIDES", "hot: ymax, cold: ymin, others: [xmin, xmax]")
    text = text.replace(
        "type: laminar_flow", "type: laminar_flow\n    discretization: {degree: 3}"
    )
    report, _ = solve("rest", _solved_as(text, strategy))
    ranges = _ranges(report)
    print("rest", ranges, _coupling(report, strategy))
    assert max(map(abs, ranges["velocity"])) < 1e-9
    assert ranges["pressure"][1] - ranges["pressure"][0] == pytest.approx(710 / 8, rel=1e-6)
    assert _quantities(report)["heat_flow", "hot"] == pytest.approx(-1.0, rel=1e-8)


@STRATEGIES
def test_a_cavity_behind_a_solid_wall(strategy: str, solve: Solve) -> None:
    """Flow on one region, temperature on both: a wall that conducts well changes nothing."""
    bare, _ = solve("bare", _solved_as(_box(), strategy))
    text = _box()
    for old, new in (
        (
            """  regions: [fluid]
  boundaries: [hot, cold, others]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {hot: xmin, cold: xmax, others: [ymin, ymax]}
""",
            """  regions: [fluid, slab]
  boundaries: [hot, cold, others]
  interfaces: {wet: {between: [fluid, slab]}}
  source:
    shapes:
      box: {primitive: rectangle, size: [1 m, 1 m]}
      plate: {primitive: rectangle, size: [0.25 m, 1 m], origin: [-0.25 m, 0 m]}
    regions: {fluid: box, slab: plate}
    boundaries: {hot: plate.xmin, cold: box.xmax, others: [box.ymin, box.ymax]}
""",
        ),
        (
            "physics:\n",
            """  metal:
    regions: slab
    properties:
      density: 1 kg/m^3
      thermal_conductivity: 1e6 W/(m*K)
      heat_capacity: 1 J/(kg*K)
physics:
""",
        ),
        ("boundaries: [hot, cold, others]}]", "boundaries: [wet, cold, others]}]"),
    ):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    walled, _ = solve("walled", _solved_as(text, strategy))
    expected, found = _quantities(bare), _quantities(walled)
    heat = -expected["heat_flow", "hot"]
    print("walled", _ranges(walled), found, "bare", heat)
    assert heat > 1.1
    assert -found["heat_flow", "hot"] == pytest.approx(heat, rel=2e-3)
    assert found["heat_flow", "cold"] == pytest.approx(-found["heat_flow", "hot"], rel=1e-6)
    assert _ranges(walled)["velocity"][1] == pytest.approx(_ranges(bare)["velocity"][1], rel=2e-2)
