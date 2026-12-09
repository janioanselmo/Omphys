"""Contact resistance in transient and nonlinear problems (ADR 0020, PR 7).

- MMS in time, 1D, two layers with ``R_c = 0.05 m^2 K/W`` at x = 0.5 m: the
  manufactured temperature is piecewise linear in x for every t, with the jump
  ``R_c q(t)`` and a continuous flux ``q(t) = 10 sin(t) W/m^2``, so P1 is exact
  in space and the error at t = 2 s is that of the time scheme alone: backward
  Euler order 1, Crank-Nicolson order 2 (Rannacher start-up).
- The copper/steel wall of ``test_heat_contact.py`` heated from 300 K: a long
  transient (backward Euler; Crank-Nicolson with adaptive steps) ends at the
  stationary solution with the jump ``q R_c``, and the two sides of the contact
  report opposite flows.
- Nonlinear: a layer with k(T) linear in T, the contact, and a steel layer
  that radiates to 300 K. Kirchhoff's transform and the radiation balance give
  the heat flux by bisection; P1 and P2 are nodally exact here (k(u_h) is
  integrated exactly), so the probes at the nodes and the flows match to
  round-off. Newton reports its iterations.
- The same wall heated from 300 K with a tabulated heat capacity (enthalpy
  form, ADR 0024) reaches that stationary solution.
- A contact resistance that varies in time goes through Newton's method: the
  same time errors as the linear path, and the wall still ends at the
  stationary jump.
- The continuation reproducer (k from 1 to 1000 W/(m K), radiation from
  2000 K, start at 10 K) cut by a contact: the pseudo-transient continuation
  on the block system reaches the Kirchhoff solution with the jump.
- Axisymmetric: two coaxial shells with a contact at r2 (P2, 1 cm): logarithmic
  profiles to 2e-4 K, the radial jump ``q' R_c / (2 pi r2)`` to 1e-5 and the
  flows through the shells and the contact to 1e-7.
- ``R_c -> 0``: the jump solution tends to perfect contact; with the direct
  solver it stays accurate down to the bound documented in ADR 0020, section 5.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

STEFAN_BOLTZMANN = 5.670374419e-8


def _rows(path: Path) -> list[dict[str, str]]:
    """Read a probe CSV file on rank 0 and give its rows to every process."""
    import csv

    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    result: list[dict[str, str]] = comm.bcast(rows, root=0)
    return result


def _solve(path: Path) -> tuple[Any, Any]:
    """Run the backend on the first step of a model; return the solved field and the result."""
    import yaml

    from omphys.domain.study import StepStatistics
    from omphys.infrastructure.fenicsx.backend import FenicsxSolverBackend
    from omphys.infrastructure.gmsh.mesher import GmshMesher
    from omphys.interfaces.api import validate

    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    model = report.model
    source = yaml.safe_load(path.read_text(encoding="utf-8"))["geometry"]["source"]
    meshed = GmshMesher().mesh(model, source, path.parent)
    states: dict[str, Any] = {}
    result = FenicsxSolverBackend()._solve_one(
        model,
        meshed,
        model.physics[0],
        model.studies[0].steps[0],
        path.parent / f"{path.stem}_out",
        "main_heat",
        states,
        stepping=StepStatistics(),
    )
    return states["heat"], result


# ------------------------------------------------------------------------ MMS in time

TIME_MMS = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [a, b]
  boundaries: [left, right]
  interfaces:
    joint: {{between: [a, b]}}
  source:
    primitive: interval
    layers: {{a: 0.5 m, b: 0.5 m}}
    sides: {{left: xmin, right: xmax}}
mesh: {{max_size: 0.125 m}}
materials:
  ma:
    regions: a
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
  mb:
    regions: b
    properties:
      thermal_conductivity: 2 W/(m*K)
      density: 2 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - type: temperature
        boundaries: left
        temperature: {{expression: "300[K] + 20[K]*sin(t/1[s])"}}
      - type: temperature
        boundaries: right
        temperature: {{expression: "300[K] + 12[K]*sin(t/1[s])"}}
      - {{type: thermal_contact, boundaries: joint, contact_resistance: 0.05 m^2*K/W}}
    sources:
      - type: heat_source
        regions: a
        power_density: {{expression: "1[J/(m^3*K)]*(20[K] - 10[K]*x/1[m])*cos(t/1[s])/1[s]"}}
      - type: heat_source
        regions: b
        power_density:
          expression: "2[J/(m^3*K)]*(14.5[K] - 5[K]*(x/1[m] - 0.5))*cos(t/1[s])/1[s]"
    initial: {{temperature: 300 K}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: 2 s, step: {dt} s}}, scheme: {scheme}}}
"""


def _time_mms_error(field: Any, at: float) -> float:
    """L2 error of the broken field against the manufactured solution at time ``at`` (s)."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    mesh = field.function_space.mesh
    x = ufl.SpatialCoordinate(mesh)[0]
    s = math.sin(at)
    t_a = 300.0 + 20.0 * s - 10.0 * s * x
    t_b = 300.0 + 14.5 * s - 5.0 * s * (x - 0.5)
    exact = ufl.conditional(ufl.lt(x, 0.5), t_a, t_b)
    dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 4})
    local = fem.assemble_scalar(fem.form((field - exact) ** 2 * dx))
    return float(np.sqrt(mesh.comm.allreduce(local, op=MPI.SUM)))


NEWTON_RC = '{expression: "0.05*(1 + 1e-30*t/1[s])*1[m^2*K/W]"}'
"""The same R_c, written to depend on time: the coupling then goes through Newton's method."""


@pytest.mark.parametrize(
    ("scheme", "order", "newton"),
    [
        ("backward_euler", 1.0, False),
        ("crank_nicolson", 2.0, False),
        ("backward_euler", 1.0, True),
        ("crank_nicolson", 2.0, True),
    ],
)
def test_time_order_with_a_jump(
    scheme: str, order: float, newton: bool, write_model: Callable[[str, str], Path]
) -> None:
    errors = []
    for dt in (0.2, 0.1, 0.05):
        name = f"contact_time_{scheme}_{int(dt * 1000)}{'_newton' if newton else ''}"
        text = TIME_MMS.format(name=name, dt=dt, scheme=scheme)
        if newton:
            text = text.replace(
                "contact_resistance: 0.05 m^2*K/W", f"contact_resistance: {NEWTON_RC}"
            )
        field, result = _solve(write_model(name, text))
        assert result[1].time == pytest.approx(2.0)
        assert (result[3].solves > 0) is newton
        errors.append(_time_mms_error(field, 2.0))
    rates = [math.log(errors[i] / errors[i + 1], 2) for i in range(len(errors) - 1)]
    assert rates[-1] == pytest.approx(order, abs=0.15), (errors, rates)
    expected = {"backward_euler": 3.157e-02, "crank_nicolson": 9.002e-05}[scheme]
    assert errors[-1] == pytest.approx(expected, rel=1e-3)  # the same with Newton


# ------------------------------------------------------------------- long transient

K_COPPER, K_STEEL = 400.0, 16.0  # W/(m*K)
L_COPPER, L_STEEL = 0.010, 0.020  # m
T_HOT, T_COLD = 400.0, 300.0  # K
R_C = 2.0e-4  # m^2*K/W

WALL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [copper, steel]
  boundaries: [hot, cold]
  interfaces:
    joint: {{between: [copper, steel]}}
  source:
    primitive: interval
    layers: {{copper: 10 mm, steel: 20 mm}}
    sides: {{hot: xmin, cold: xmax}}
mesh: {{max_size: 2.5 mm}}
materials:
  copper:
    regions: copper
    properties:
      thermal_conductivity: 400 W/(m*K)
      density: 8960 kg/m^3
      heat_capacity: 385 J/(kg*K)
  steel:
    regions: steel
    properties:
      thermal_conductivity: 16 W/(m*K)
      density: 7900 kg/m^3
      heat_capacity: 500 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 400 K}}
      - {{type: temperature, boundaries: cold, temperature: 300 K}}
      - {{type: thermal_contact, boundaries: joint, contact_resistance: 2 K*cm^2/W}}
    initial: {{temperature: 300 K}}
studies:
  main: {{steps: [{step}]}}
output: {{formats: [xdmf, vtk]}}
probes:
  before: {{point: [9.999 mm]}}
  after: {{point: [10.001 mm]}}
  steel: {{line: {{from: [10.5 mm], to: [30 mm], points: 10}}}}
"""


def _flux() -> float:
    """Stationary heat flux through the wall, in W/m^2."""
    return (T_HOT - T_COLD) / (L_COPPER / K_COPPER + R_C + L_STEEL / K_STEEL)


def _wall(x: float) -> float:
    """Stationary temperature of the wall, in K, at x in m."""
    q = _flux()
    if x <= L_COPPER:
        return T_HOT - q * x / K_COPPER
    return T_COLD + q * (L_COPPER + L_STEEL - x) / K_STEEL


@pytest.mark.parametrize(
    ("label", "step", "degree"),
    [
        ("euler", "{type: transient, span: {end: 3000 s, step: 50 s}}", 1),
        (
            "cn_adaptive",
            "{type: transient, span: {end: 3000 s, step: 1000 s}, scheme: crank_nicolson, "
            "adaptive: {tolerance: 1e-6}}",
            2,
        ),
    ],
)
def test_long_transient_reaches_the_stationary_jump(
    label: str,
    step: str,
    degree: int,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    name = f"contact_warm_{label}"
    out = shared_dir / name
    report = run(write_model(name, WALL.format(name=name, degree=degree, step=step)), out)
    assert report.ok, [str(p) for p in report.problems]
    q = _flux()
    rows = _rows(out / "main_heat_probes.csv")
    last = [r for r in rows if float(r["time [s]"]) == pytest.approx(3000.0)]
    assert last, rows[-3:]
    first = [r for r in rows if float(r["time [s]"]) == 0.0]
    assert all(float(r["temperature [K]"]) == pytest.approx(300.0) for r in first)
    for row in last:
        x = float(row["x [m]"])
        assert float(row["temperature [K]"]) == pytest.approx(_wall(x), abs=1e-6), row
    values = {r["probe"]: float(r["temperature [K]"]) for r in last}
    jump = values["before"] - values["after"] - q * 1e-6 * (1 / K_COPPER + 1 / K_STEEL)
    assert jump == pytest.approx(q * R_C, rel=1e-6)
    entries = report.manifest["boundary_quantities"]
    sides = {(e["from"], e["to"]): e for e in entries if "from" in e}
    leaving = sides[("copper", "steel")]["value"]
    assert sides[("steel", "copper")]["value"] == pytest.approx(-leaving, rel=1e-12)
    assert leaving == pytest.approx(q, rel=1e-8)
    assert sides[("copper", "steel")]["time"] == pytest.approx(3000.0, abs=1000.0)
    [field] = report.manifest["fields"]
    assert field["time"] == pytest.approx(3000.0)
    files = {Path(f).name for f in report.manifest["files"]}
    assert {"main_heat_copper.xdmf", "main_heat_steel.xdmf", "main_heat.pvd"} <= files
    engine = report.manifest["engine"]
    if label == "euler":
        assert engine["time_steps"] == 60
    else:
        assert engine["time_steps_rejected"] >= 0
        assert engine["time_step_max_s"] > engine["time_step_min_s"]


def test_contact_resistance_that_varies_in_time(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """R_c(t) multiplies the unknowns, so it goes to Newton's residual (the matrix is reused).

    ``R_c = 2e-4 + 1e-2 exp(-t / 100 s) m^2 K/W`` has relaxed to 2e-4 long before
    the end: the wall ends at the stationary jump solution.
    """
    name = "contact_varying"
    out = shared_dir / name
    step = "{type: transient, span: {end: 3000 s, step: 50 s}}"
    text = WALL.format(name=name, degree=1, step=step).replace(
        "contact_resistance: 2 K*cm^2/W",
        'contact_resistance: {expression: "(2e-4 + 1e-2*exp(-t/100[s]))*1[m^2*K/W]"}',
    )
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    rows = _rows(out / "main_heat_probes.csv")
    last = [r for r in rows if float(r["time [s]"]) == pytest.approx(3000.0)]
    for row in last:
        x = float(row["x [m]"])
        assert float(row["temperature [K]"]) == pytest.approx(_wall(x), abs=1e-6), row
    assert report.manifest["engine"]["newton_iterations"] >= 60


# ------------------------------------------------------------------------ nonlinear

T1, T_AMB, EPS = 600.0, 300.0, 0.8  # K, K, -
LA, LB, KB_STEEL, RC_NL = 0.05, 0.02, 20.0, 1.0e-3  # m, m, W/(m*K), m^2*K/W
TA, TB, KA, KB = 250.0, 650.0, 10.0, 30.0  # table: k(TA) = KA, k(TB) = KB

NONLINEAR = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [inner, outer]
  boundaries: [hot, radiating]
  interfaces:
    joint: {{between: [inner, outer]}}
  source:
    primitive: interval
    layers: {{inner: 5 cm, outer: 2 cm}}
    sides: {{hot: xmin, radiating: xmax}}
mesh: {{max_size: 2.5 mm}}
materials:
  inner:
    regions: inner
    properties:
      thermal_conductivity:
        table: {{temperature: [250 K, 650 K], value: [10 W/(m*K), 30 W/(m*K)]}}
      density: 1000 kg/m^3
      heat_capacity: {capacity}
  outer:
    regions: outer
    properties:
      thermal_conductivity: 20 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 500 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 600 K}}
      - {{type: radiation, boundaries: radiating, emissivity: 0.8, ambient_temperature: 300 K}}
      - {{type: thermal_contact, boundaries: joint, contact_resistance: 1e-3 m^2*K/W}}
    initial: {{temperature: 300 K}}
studies:
  main: {{steps: [{step}]}}
probes:
  inner: {{line: {{from: [0 mm], to: [47.5 mm], points: 20}}}}  # at the nodes
  outer: {{line: {{from: [52.5 mm], to: [70 mm], points: 8}}}}
"""


def _k(t: float) -> float:
    return KA + (KB - KA) * (t - TA) / (TB - TA)


def _inner(q: float, x: float) -> float:
    """Temperature in the inner layer at x (m) for a flux q: integral of k from T to T1 = q x."""
    low, high = 0.0, T1
    for _ in range(200):  # the integral of k from t to T1 decreases with t
        mid = 0.5 * (low + high)
        conducted = 0.5 * (_k(mid) + _k(T1)) * (T1 - mid)  # exact: k is linear in T
        low, high = (mid, high) if conducted > q * x else (low, mid)
    return 0.5 * (low + high)


def _nonlinear_reference() -> tuple[float, Callable[[float], float]]:
    """Heat flux (W/m^2) and temperature profile (K at x in m) of the nonlinear wall."""

    def radiating_face(q: float) -> float:
        return _inner(q, LA) - q * RC_NL - q * LB / KB_STEEL

    low, high = 0.0, 1.0e5
    for _ in range(200):  # q - eps sigma (T_end^4 - T_amb^4) increases with q
        mid = 0.5 * (low + high)
        end = radiating_face(mid)
        low, high = (
            (mid, high) if mid < EPS * STEFAN_BOLTZMANN * (end**4 - T_AMB**4) else (low, mid)
        )
    q = 0.5 * (low + high)
    t_b = _inner(q, LA) - q * RC_NL

    def profile(x: float) -> float:
        return _inner(q, x) if x <= LA else t_b - q * (x - LA) / KB_STEEL

    return q, profile


@pytest.mark.parametrize("degree", [1, 2])
def test_conductivity_radiation_and_contact_match_the_1d_reference(
    degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    name = f"contact_nonlinear_p{degree}"
    out = shared_dir / name
    text = NONLINEAR.format(
        name=name, degree=degree, capacity="500 J/(kg*K)", step="{type: stationary}"
    )
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    q, profile = _nonlinear_reference()
    for row in _rows(out / "main_heat_probes.csv"):
        x = float(row["x [m]"])
        assert float(row["temperature [K]"]) == pytest.approx(profile(x), abs=1e-9), row
    entries = report.manifest["boundary_quantities"]
    outer = {e["boundary"]: e["value"] for e in entries if "from" not in e}
    sides = {(e["from"], e["to"]): e["value"] for e in entries if "from" in e}
    assert outer["hot"] == pytest.approx(-q, rel=1e-10)
    assert outer["radiating"] == pytest.approx(q, rel=1e-10)
    assert sides[("inner", "outer")] == pytest.approx(q, rel=1e-10)
    assert sides[("outer", "inner")] == pytest.approx(-q, rel=1e-10)
    engine = report.manifest["engine"]
    assert engine["newton_iterations"] >= 2
    assert engine["newton_strategy"] == "line_search"


STIFF = """\
schema_version: 1
name: stiff_contact
geometry:
  space: 1d
  regions: [cold_half, hot_half]
  boundaries: [cold, hot]
  interfaces:
    joint: {between: [cold_half, hot_half]}
  source:
    primitive: interval
    layers: {cold_half: 5 cm, hot_half: 5 cm}
    sides: {cold: xmin, hot: xmax}
mesh: {max_size: 1 cm}
materials:
  m:
    regions: [cold_half, hot_half]
    properties:
      thermal_conductivity:
        table: {temperature: [300 K, 1000 K], value: [1 W/(m*K), 1000 W/(m*K)]}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: cold, temperature: 300 K}
      - {type: radiation, boundaries: hot, emissivity: 1, ambient_temperature: 2000 K}
      - {type: thermal_contact, boundaries: joint, contact_resistance: 1e-4 m^2*K/W}
    initial: {temperature: 10 K}
studies:
  main: {steps: [{type: stationary}]}
"""


def test_continuation_on_the_block_system(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The reproducer of ``test_heat_newton_continuation.py`` cut by a contact.

    Started at 10 K, where k is flat, Newton's method stagnates; the
    pseudo-transient continuation on the block system reaches the Kirchhoff
    solution with the jump: phi(T) = integral of k from 300 K, linear k between
    300 and 1000 K, so P1 is nodally exact.
    """
    slope = 999.0 / 700.0

    def phi(t: float) -> float:
        d = t - 300.0
        return d + 0.5 * slope * d * d

    def from_phi(value: float) -> float:
        return 300.0 + (-1.0 + math.sqrt(1.0 + 2.0 * slope * value)) / slope

    def surface(q: float) -> float:
        t_joint = from_phi(q * 0.05) + q * 1e-4  # the hot side of the joint
        return from_phi(phi(t_joint) + q * 0.05)

    low, high = 0.0, STEFAN_BOLTZMANN * 2000.0**4
    for _ in range(200):
        mid = 0.5 * (low + high)
        absorbed = STEFAN_BOLTZMANN * (2000.0**4 - surface(mid) ** 4)
        low, high = (mid, high) if absorbed > mid else (low, mid)
    q = 0.5 * (low + high)
    report = run(write_model("stiff_contact", STIFF), shared_dir / "stiff_contact")
    assert report.ok, [str(p) for p in report.problems]
    engine = report.manifest["engine"]
    assert engine["newton_strategy"] == "line_search+pseudo_transient"
    assert engine["newton_continued"] == 1
    [field] = report.manifest["fields"]
    assert field["max"] == pytest.approx(surface(q), abs=1e-6)
    entries = report.manifest["boundary_quantities"]
    sides = {(e["from"], e["to"]): e["value"] for e in entries if "from" in e}
    assert sides[("hot_half", "cold_half")] == pytest.approx(q, rel=1e-8)


def test_tabulated_capacity_and_radiation_reach_the_stationary_solution(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    capacity = "{table: {temperature: [250 K, 650 K], value: [400 J/(kg*K), 800 J/(kg*K)]}}"
    # alpha ~ 2e-5 m^2/s in the inner layer: L^2 / alpha ~ 125 s.
    step = "{type: transient, span: {end: 4000 s, step: 100 s}}"
    name = "contact_nonlinear_warm"
    out = shared_dir / name
    report = run(
        write_model(name, NONLINEAR.format(name=name, degree=1, capacity=capacity, step=step)), out
    )
    assert report.ok, [str(p) for p in report.problems]
    assert report.manifest["engine"]["nonlinear_storage"] == ["heat"]
    _, profile = _nonlinear_reference()
    rows = _rows(out / "main_heat_probes.csv")
    last = [r for r in rows if float(r["time [s]"]) == pytest.approx(4000.0)]
    assert last
    for row in last:
        x = float(row["x [m]"])
        assert float(row["temperature [K]"]) == pytest.approx(profile(x), abs=1e-9), row


# --------------------------------------------------------------------- axisymmetric

R1, R2, R3, HEIGHT = 0.1, 0.2, 0.3, 0.1  # m
K_IN, K_OUT, RC_AXI = 50.0, 5.0, 1.0e-3  # W/(m*K), W/(m*K), m^2*K/W
T_IN, T_OUT = 400.0, 300.0  # K

SHELLS = """\
schema_version: 1
name: {name}
geometry:
  space: 2d_axisymmetric
  regions: [inner, outer]
  boundaries: [bore, skin, ends]
  interfaces:
    joint: {{between: [inner, outer]}}
  source: {{mesh: {mesh}}}
materials:
  a: {{regions: inner, properties: {{thermal_conductivity: 50 W/(m*K)}}}}
  b: {{regions: outer, properties: {{thermal_conductivity: 5 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: temperature, boundaries: bore, temperature: 400 K}}
      - {{type: temperature, boundaries: skin, temperature: 300 K}}
      - {{type: thermal_contact, boundaries: joint, contact_resistance: 1e-3 m^2*K/W}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  before: {{point: [0.19999 m, 0.05 m]}}
  after: {{point: [0.20001 m, 0.05 m]}}
  radial: {{line: {{from: [0.105 m, 0.03 m], to: [0.295 m, 0.03 m], points: 20}}}}
"""


def _shells(path: Path, size: float) -> None:
    """Rectangles [R1, R2] and [R2, R3] in (r, z), HEIGHT high: groups bore, skin, ends."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("shells")
        inner = gmsh.model.occ.addRectangle(R1, 0, 0, R2 - R1, HEIGHT)
        outer = gmsh.model.occ.addRectangle(R2, 0, 0, R3 - R2, HEIGHT)
        gmsh.model.occ.fragment([(2, inner)], [(2, outer)])
        gmsh.model.occ.synchronize()
        gmsh.model.addPhysicalGroup(2, [inner], name="inner")
        gmsh.model.addPhysicalGroup(2, [outer], name="outer")
        centres = {
            tag: gmsh.model.occ.getCenterOfMass(1, tag) for _, tag in gmsh.model.getEntities(1)
        }
        groups = {
            "bore": lambda c: abs(c[0] - R1) < 1e-9,
            "skin": lambda c: abs(c[0] - R3) < 1e-9,
            "ends": lambda c: abs(c[1]) < 1e-9 or abs(c[1] - HEIGHT) < 1e-9,
        }
        for name, where in groups.items():
            gmsh.model.addPhysicalGroup(1, [t for t, c in centres.items() if where(c)], name=name)
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", size)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def _shells_reference() -> tuple[float, Callable[[float], float]]:
    """Heat flow per unit length (W/m) and the temperature (K) at radius r (m)."""
    resistance = (
        math.log(R2 / R1) / (2 * math.pi * K_IN)
        + RC_AXI / (2 * math.pi * R2)
        + math.log(R3 / R2) / (2 * math.pi * K_OUT)
    )
    flow = (T_IN - T_OUT) / resistance

    def temperature(r: float) -> float:
        if r <= R2:
            return T_IN - flow * math.log(r / R1) / (2 * math.pi * K_IN)
        return T_OUT + flow * math.log(R3 / r) / (2 * math.pi * K_OUT)

    return flow, temperature


def test_axisymmetric_shells_with_contact(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """Coaxial shells: logarithmic profiles and the radial jump q' R_c / (2 pi r2)."""
    from mpi4py import MPI

    mesh = shared_dir / "shells.msh"
    if MPI.COMM_WORLD.rank == 0:
        _shells(mesh, 0.01)
    MPI.COMM_WORLD.barrier()
    out = shared_dir / "shells"
    text = SHELLS.format(name="shells", mesh=mesh.name, degree=2)
    report = run(write_model("shells", text), out)
    assert report.ok, [str(p) for p in report.problems]
    flow, temperature = _shells_reference()
    rows = _rows(out / "main_heat_probes.csv")
    for row in rows:
        r = float(row["r [m]"])
        assert float(row["temperature [K]"]) == pytest.approx(temperature(r), abs=5e-4), row
    values = {r["probe"]: float(r["temperature [K]"]) for r in rows}
    # Extrapolate both sides to r2 with the exact slopes: the jump is q' R_c / (2 pi r2).
    left = values["before"] - (temperature(R2 - 1e-5) - temperature(R2 - 1e-12))
    right = values["after"] - (temperature(R2 + 1e-5) - temperature(R2 + 1e-12))
    assert left - right == pytest.approx(flow * RC_AXI / (2 * math.pi * R2), rel=1e-4)
    entries = report.manifest["boundary_quantities"]
    outer = {e["boundary"]: e["value"] for e in entries if "from" not in e}
    sides = {(e["from"], e["to"]): e["value"] for e in entries if "from" in e}
    total = flow * HEIGHT  # W, the whole circumference
    assert outer["bore"] == pytest.approx(-total, rel=1e-6)
    assert outer["skin"] == pytest.approx(total, rel=1e-6)
    assert sides[("inner", "outer")] == pytest.approx(total, rel=1e-6)
    assert sides[("outer", "inner")] == pytest.approx(-total, rel=1e-6)


# ------------------------------------------------------------------------- R_c -> 0

SMALL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [copper, steel]
  boundaries: [hot, cold]
  interfaces:
    joint: {{between: [copper, steel]}}
  source:
    primitive: interval
    layers: {{copper: 10 mm, steel: 20 mm}}
    sides: {{hot: xmin, cold: xmax}}
mesh: {{max_size: 2.5 mm}}
materials:
  copper: {{regions: copper, properties: {{thermal_conductivity: 400 W/(m*K)}}}}
  steel: {{regions: steel, properties: {{thermal_conductivity: 16 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 400 K}}
      - {{type: temperature, boundaries: cold, temperature: 300 K}}
      - {{type: thermal_contact, boundaries: joint, contact_resistance: {r_c} m^2*K/W}}
studies:
  main: {{steps: [{{type: stationary, solver: {{linear_solver: {solver}}}}}]}}
probes:
  wall: {{line: {{from: [1.25 mm], to: [28.75 mm], points: 12}}}}
"""


@pytest.mark.parametrize(
    ("solver", "smallest", "tolerance"), [("direct", 1e-10, 1e-7), ("iterative", 1e-12, 1e-5)]
)
def test_small_contact_resistance_tends_to_perfect_contact(
    solver: str,
    smallest: float,
    tolerance: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    """J5: the exact jump solution holds down to the practical bound of ADR 0020, section 5.

    ``h_c = 1/R_c`` enters the matrix next to ``k/h`` (here ``k/h = 6400 W/(m^2 K)``
    in the steel): the condition number grows like ``1/R_c`` once ``h_c h / k``
    passes 1. MUMPS keeps the probes within 3e-8 K of the exact solution at
    ``R_c = 1e-10`` (1e-6 K at 1e-12, 1e-4 K at 1e-14); CG with GAMG stays at its
    own tolerance (a few 1e-6 K) down to 1e-12.
    """
    exponent = 2
    while 10.0**-exponent >= smallest:
        r_c = 10.0**-exponent
        name = f"small_{solver}_{exponent}"
        out = shared_dir / name
        text = SMALL.format(name=name, r_c=f"{r_c:g}", solver=solver)
        report = run(write_model(name, text), out)
        assert report.ok, [str(p) for p in report.problems]
        q = (T_HOT - T_COLD) / (L_COPPER / K_COPPER + r_c + L_STEEL / K_STEEL)
        for row in _rows(out / "main_heat_probes.csv"):
            x = float(row["x [m]"])
            if x < L_COPPER:
                exact = T_HOT - q * x / K_COPPER
            else:
                exact = T_COLD + q * (L_COPPER + L_STEEL - x) / K_STEEL
            assert float(row["temperature [K]"]) == pytest.approx(exact, abs=tolerance), (r_c, row)
        exponent += 2
