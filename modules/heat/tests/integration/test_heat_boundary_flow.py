"""Heat flow through each named boundary (``heat_flow``, positive outwards).

The flow is the consistent (residual-based) one: the residual of the weak form
tested with the shape functions of the boundary. Checks, also run under
``mpirun -n 2``:

- Wall between two fixed temperatures (1D, 2D and 3D): each face carries
  k (T_1 - T_2) / L times its area (per unit depth in 2D, per unit area in 1D),
  with opposite signs.
- Wall with fixed temperature and convection (2D): both faces carry
  q = (T_0 - T_inf) / (L / k + 1 / h).
- Wall with a uniform source between two faces at the same temperature: each
  face carries Q V / 2 out and the sum is the power Q V, exactly with P2 and
  also with coarse P1 in 1D, 2D and 3D (the flow from the gradient is 8 % to
  10 % low there).
- A plate with two fixed faces meeting at a corner, a convection face and a
  heated face: the flow through the convection face is the integral of
  h (T - T_inf), the heated face gives back the prescribed flux, and the sum
  is the source power, all to round-off (P1 and P2).
- Pipe wall (2d_axisymmetric) between two fixed temperatures:
  Q = 2 pi k (T_1 - T_2) H / ln(r_2 / r_1); converges faster than the flow
  from the gradient: order 2p for Pp elements (superconvergence) instead of p.
- Wall with k(T) linear in T (Kirchhoff): q = h (T_s - T_inf) on both faces.
- Transient: at every time step (Crank-Nicolson start-up half-steps included)
  the stored heat plus the flows out equal the source, to round-off, for
  backward Euler and Crank-Nicolson, linear and with radiation (Newton).
- A long transient reaches the steady flow; the time of the value is the final
  time with backward Euler and the middle of the last step with Crank-Nicolson.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import BoundaryQuantity
from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx import BoundaryIntegrand, FenicsxContext
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation
from omphys_heat.infrastructure.fenicsx.formulation import HEAT_FLOW_UNITS

pytestmark = pytest.mark.integration

K = 14.9  # W/(m*K)
L = 0.1  # m
T_HOT, T_COLD = 473.15, 293.15  # K

WALL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [wall]
  boundaries: [hot_face, cooled_face]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{hot_face: xmin, cooled_face: xmax}}
mesh: {{max_size: {max_size}}}
materials:
  steel:
    regions: wall
    properties:
      thermal_conductivity: {k} W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
{conditions}
{extra}
studies:
  main: {{steps: [{step}]}}
"""

GEOMETRIES = {  # primitive, size, max_size, area of a face (1 in 1D, depth 1 m in 2D)
    "1d": ("interval", "[10 cm]", "1 cm", 1.0),
    "2d": ("rectangle", "[10 cm, 4 cm]", "1 cm", 0.04),
    "3d": ("box", "[10 cm, 4 cm, 4 cm]", "2 cm", 0.04 * 0.04),
}
UNITS = {"1d": "W/m^2", "2d": "W/m", "3d": "W"}

FIXED = [
    f"{{type: temperature, boundaries: hot_face, temperature: {T_HOT} K}}",
    f"{{type: temperature, boundaries: cooled_face, temperature: {T_COLD} K}}",
]


def _wall(
    name: str,
    space: str,
    conditions: list[str],
    extra: str = "",
    step: str = "{type: stationary}",
) -> str:
    primitive, size, max_size, _ = GEOMETRIES[space]
    return WALL.format(
        name=name,
        space=space,
        primitive=primitive,
        size=size,
        max_size=max_size,
        k=K,
        conditions="\n".join(f"      - {c}" for c in conditions),
        extra=extra,
        step=step,
    )


def _quantities(path: Path, out: Path) -> dict[str, dict[str, BoundaryQuantity]]:
    """Run a model; return its boundary quantities by name, then by boundary."""
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    entries = report.manifest["boundary_quantities"]
    assert [(e["name"], e["boundary"], e["value"]) for e in entries] == [
        (q.name, q.boundary, q.value) for q in report.result.boundary_quantities
    ]
    found: dict[str, dict[str, BoundaryQuantity]] = {}
    for q in report.result.boundary_quantities:
        assert q.physics == "heat"
        found.setdefault(q.name, {})[q.boundary] = q
    return found


def _flows(path: Path, out: Path) -> dict[str, BoundaryQuantity]:
    found = _quantities(path, out)
    assert set(found) == {"heat_flow"}
    return found["heat_flow"]


class _WithGradient(HeatFenicsxFormulation):
    """Heat that also reports the flow from the gradient, as ``gradient_flow``."""

    def boundary_quantities(self, context: Any, setup: Any, u: Any) -> list[Any]:
        extra = self.gradient_heat_flow(context, u, "gradient_flow")
        return [*super().boundary_quantities(context, setup, u), extra]


@pytest.fixture
def degree(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> int:
    """Make the backend use the heat formulation of the parametrized degree."""
    import omphys.infrastructure.fenicsx.backend as backend

    value: int = request.param
    monkeypatch.setattr(backend, "load_formulation", lambda *_: HeatFenicsxFormulation(value))
    return value


@pytest.fixture
def compared(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> int:
    """Like ``degree``, and the flow from the gradient is reported too (``gradient_flow``)."""
    import omphys.infrastructure.fenicsx.backend as backend

    value: int = request.param
    monkeypatch.setattr(backend, "load_formulation", lambda *_: _WithGradient(value))
    return value


@pytest.mark.parametrize("space", ["1d", "2d", "3d"])
def test_wall_between_fixed_temperatures(
    space: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    flows = _flows(
        write_model(f"fixed_{space}", _wall(f"fixed_{space}", space, FIXED)), shared_dir
    )
    expected = K * (T_HOT - T_COLD) / L * GEOMETRIES[space][3]
    assert flows["hot_face"].value == pytest.approx(-expected, rel=1e-9)
    assert flows["cooled_face"].value == pytest.approx(expected, rel=1e-9)
    assert flows["hot_face"].unit == UNITS[space]
    assert flows["hot_face"].time is None
    assert (flows["hot_face"].study, flows["hot_face"].step) == ("main", 1)


def test_wall_with_convection(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    h, t_inf = 50.0, 293.15
    conditions = [
        f"{{type: temperature, boundaries: hot_face, temperature: {T_HOT} K}}",
        "{type: convection, boundaries: cooled_face, heat_transfer_coefficient: "
        f"{h} W/(m^2*K), external_temperature: {t_inf} K}}",
    ]
    flows = _flows(write_model("convection", _wall("convection", "2d", conditions)), shared_dir)
    q = (T_HOT - t_inf) / (L / K + 1 / h) * GEOMETRIES["2d"][3]
    assert flows["hot_face"].value == pytest.approx(-q, rel=1e-9)
    assert flows["cooled_face"].value == pytest.approx(q, rel=1e-9)


SOURCE = "    sources: [{type: heat_source, regions: wall, power_density: 1e5 W/m^3}]"
POWER = 1.0e5  # W/m^3
BOTH_COLD = [
    f"{{type: temperature, boundaries: hot_face, temperature: {T_COLD} K}}",
    f"{{type: temperature, boundaries: cooled_face, temperature: {T_COLD} K}}",
]


@pytest.mark.parametrize("degree", [2], indirect=True)
@pytest.mark.parametrize("space", ["1d", "3d"])
def test_source_power_leaves_through_the_faces_exactly_with_p2(
    degree: int, space: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    name = f"source_{space}"
    flows = _flows(write_model(name, _wall(name, space, BOTH_COLD, SOURCE)), shared_dir)
    power = POWER * L * GEOMETRIES[space][3]  # Q V
    assert flows["hot_face"].value == pytest.approx(power / 2, rel=1e-9)
    assert flows["cooled_face"].value == pytest.approx(power / 2, rel=1e-9)
    total = flows["hot_face"].value + flows["cooled_face"].value
    assert total == pytest.approx(power, rel=1e-9)


@pytest.mark.parametrize("compared", [1], indirect=True)
@pytest.mark.parametrize("space", ["1d", "2d", "3d"])
def test_coarse_p1_source_wall_closes_the_energy_balance(
    compared: int, space: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """Each face carries Q V / 2 exactly, on any mesh; the flow from the gradient is low.

    The function w = (L - x) / L is in the P1 space, 1 on the hot face and 0 on
    the cooled one, so the hot-face flow is -R(T_h; w) = Q V / 2 - int k grad T_h .
    grad w dx, and the integral vanishes because T_h is equal on both faces.
    """
    name = f"source_p1_{space}"
    found = _quantities(write_model(name, _wall(name, space, BOTH_COLD, SOURCE)), shared_dir)
    flows = {b: q.value for b, q in found["heat_flow"].items()}
    gradient = {b: q.value for b, q in found["gradient_flow"].items()}
    power = POWER * L * GEOMETRIES[space][3]  # Q V
    print(
        f"coarse P1 source wall {space}: Q V / 2 = {power / 2!r}, consistent {flows}, "
        f"gradient {gradient}"
    )
    assert sum(flows.values()) == pytest.approx(power, rel=1e-12)
    for face in ("hot_face", "cooled_face"):
        assert flows[face] == pytest.approx(power / 2, rel=1e-9)
        assert abs(gradient[face] - power / 2) > 0.05 * power / 2  # 8 % to 10 % low
    if space == "1d":  # the gradient takes the secant slope of the last cell: Q (L - h) / 2
        assert gradient["hot_face"] == pytest.approx(POWER * (L - 0.01) / 2, rel=1e-9)


PLATE = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [plate]
  boundaries: [left, bottom, right, top]
  source:
    primitive: rectangle
    size: [10 cm, 5 cm]
    sides: {{left: xmin, bottom: ymin, right: xmax, top: ymax}}
mesh: {{max_size: 1 cm}}
materials:
  m: {{regions: plate, properties: {{thermal_conductivity: 15 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: left, temperature: 400 K}}
      - {{type: temperature, boundaries: bottom, temperature: 300 K}}
      - type: convection
        boundaries: right
        heat_transfer_coefficient: {h} W/(m^2*K)
        external_temperature: {t_inf} K
      - {{type: heat_flux, boundaries: top, heat_flux: {q} W/m^2}}
    sources: [{{type: heat_source, regions: plate, power_density: {power} W/m^3}}]
studies:
  main: {{steps: [{{type: stationary}}]}}
"""
PLATE_H, PLATE_T_INF, PLATE_Q, PLATE_POWER = 25.0, 290.0, 2000.0, 1.0e5


class _WithConvection(HeatFenicsxFormulation):
    """Heat that also reports the integral of h (T - T_inf), as ``convection``."""

    def boundary_quantities(self, context: Any, setup: Any, u: Any) -> list[Any]:
        unit = HEAT_FLOW_UNITS[context.boundary_measure_unit]
        extra = BoundaryIntegrand("convection", unit, PLATE_H * (u - PLATE_T_INF))
        return [*super().boundary_quantities(context, setup, u), extra]


@pytest.mark.parametrize("order", [1, 2])
def test_plate_flows_match_the_prescribed_ones_and_close_the_balance(
    order: int,
    monkeypatch: pytest.MonkeyPatch,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    """Two fixed faces share a corner; the convection face meets a fixed one."""
    import omphys.infrastructure.fenicsx.backend as backend

    monkeypatch.setattr(backend, "load_formulation", lambda *_: _WithConvection(order))
    name = f"plate{order}"
    model = PLATE.format(name=name, h=PLATE_H, t_inf=PLATE_T_INF, q=PLATE_Q, power=PLATE_POWER)
    found = _quantities(write_model(name, model), shared_dir)
    flows = {b: q.value for b, q in found["heat_flow"].items()}
    convection = found["convection"]["right"].value
    power = PLATE_POWER * 0.1 * 0.05  # W/m
    print(f"plate P{order}: flows {flows}, convection {convection!r}, power {power!r}")
    scale = max(abs(v) for v in flows.values())
    assert flows["right"] == pytest.approx(convection, abs=1e-12 * scale)
    assert flows["top"] == pytest.approx(-PLATE_Q * 0.1, abs=1e-12 * scale)
    assert sum(flows.values()) == pytest.approx(power, abs=1e-12 * scale)


PIPE = """\
schema_version: 1
name: {name}
geometry:
  space: 2d_axisymmetric
  regions: [pipe]
  boundaries: [inner, outer]
  source:
    primitive: rectangle
    origin: [{r1} m, 0 m]
    size: [{width} m, {height} m]
    sides: {{inner: xmin, outer: xmax}}
mesh: {{max_size: {max_size} m}}
materials:
  m: {{regions: pipe, properties: {{thermal_conductivity: {k} W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: inner, temperature: {t1} K}}
      - {{type: temperature, boundaries: outer, temperature: {t2} K}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

# Rates of the face flows with the mesh size: consistent (measured 2p: P1 2.00, P2 4.00)
# and from the gradient (p), and a bound on the consistent flow's relative error at
# 0.5 mm (measured P1 4.0e-6, P2 1.2e-11; gradient P1 4.2e-3, P2 1.2e-5).
PIPE_EXPECTED = {1: (2.0, 1.0, 1e-5), 2: (4.0, 2.0, 1e-10)}


@pytest.mark.parametrize("compared", [1, 2], indirect=True)
def test_pipe_wall_flow_converges_faster_than_the_gradient(
    compared: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    import numpy as np

    r1, r2, height, k, t1, t2 = 0.05, 0.08, 0.01, 0.5, 450.0, 290.0
    expected = 2 * math.pi * k * (t1 - t2) * height / math.log(r2 / r1)
    sizes = (0.002, 0.001, 0.0005)
    errors: dict[tuple[str, str], list[float]] = {}
    for size in sizes:
        name = f"pipe_flow{compared}_{int(size * 1e4)}"
        model = PIPE.format(
            name=name, r1=r1, width=r2 - r1, height=height, max_size=size, k=k, t1=t1, t2=t2
        )
        found = _quantities(write_model(name, model), shared_dir / name)
        assert found["heat_flow"]["inner"].unit == "W"
        for kind, flows in found.items():
            inner, outer = flows["inner"].value, flows["outer"].value
            errors.setdefault((kind, "inner"), []).append(abs(inner + expected) / expected)
            errors.setdefault((kind, "outer"), []).append(abs(outer - expected) / expected)
    consistent_rate, gradient_rate, smallest = PIPE_EXPECTED[compared]
    for (kind, face), values in errors.items():
        rate = float(np.polyfit(np.log(sizes), np.log(values), 1)[0])
        print(f"pipe P{compared} {kind} {face}: errors {values}, rate {rate:.2f}")
        if kind == "heat_flow":
            assert rate == pytest.approx(consistent_rate, abs=0.25), (face, rate, values)
            assert values[-1] < smallest, (face, values)
            assert values[-1] < errors[("gradient_flow", face)][-1] / 10, face
        else:
            assert rate == pytest.approx(gradient_rate, abs=0.25), (face, rate, values)


KIRCHHOFF = """\
schema_version: 1
name: kirchhoff_flow
geometry:
  space: 1d
  regions: [wall]
  boundaries: [hot, cooled]
  source: {primitive: interval, size: [5 cm], sides: {hot: xmin, cooled: xmax}}
mesh: {max_size: 5 mm}
materials:
  m:
    regions: wall
    properties:
      thermal_conductivity:
        table: {temperature: [250 K, 600 K], value: [10 W/(m*K), 30 W/(m*K)]}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 500 K}
      - type: convection
        boundaries: cooled
        heat_transfer_coefficient: 200 W/(m^2*K)
        external_temperature: 300 K
studies:
  main: {steps: [{type: stationary, solver: {relative_tolerance: 1e-12}}]}
"""


@pytest.mark.parametrize("degree", [1, 2], indirect=True)
def test_tabulated_conductivity_wall_matches_kirchhoff(
    degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """With k linear in T, the 1D Galerkin solution is nodally exact, and so is the flow."""
    t1, t_inf, h, length = 500.0, 300.0, 200.0, 0.05

    def k(t: float) -> float:
        return 10.0 + 20.0 * (t - 250.0) / 350.0

    def imbalance(ts: float) -> float:  # conduction (exact for k linear in T) - convection
        return 0.5 * (k(ts) + k(t1)) * (t1 - ts) / length - h * (ts - t_inf)

    low, high = t_inf, t1
    for _ in range(200):
        mid = 0.5 * (low + high)
        low, high = (mid, high) if imbalance(mid) > 0 else (low, mid)
    q = h * (0.5 * (low + high) - t_inf)
    flows = _flows(write_model(f"kirchhoff_flow{degree}", KIRCHHOFF), shared_dir)
    print(
        f"Kirchhoff wall P{degree}: {flows['hot'].value!r}, {flows['cooled'].value!r}, exact {q!r}"
    )
    assert flows["hot"].value == pytest.approx(-q, rel=1e-9)
    assert flows["cooled"].value == pytest.approx(q, rel=1e-9)


@pytest.mark.parametrize(
    ("scheme", "offset"), [("backward_euler", 0.0), ("crank_nicolson", 250.0)]
)
def test_long_transient_reaches_the_steady_flow(
    scheme: str, offset: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    # alpha = k / (rho c_p) ~ 1.5e-5 m^2/s: L^2 / alpha ~ 670 s; 20000 s is steady.
    step = f"{{type: transient, span: {{end: 20000 s, step: 500 s}}, scheme: {scheme}}}"
    extra = f"    initial: {{temperature: {T_COLD} K}}"
    model = _wall(f"transient_{scheme}", "1d", FIXED, extra, step)
    flows = _flows(write_model(f"transient_{scheme}", model), shared_dir)
    expected = K * (T_HOT - T_COLD) / L
    # The flow of the last step refers to t_n + theta dt: its middle with Crank-Nicolson.
    assert flows["hot_face"].time == pytest.approx(20000.0 - offset)
    assert flows["hot_face"].value == pytest.approx(-expected, rel=1e-6)
    assert flows["cooled_face"].value == pytest.approx(expected, rel=1e-6)


BALANCE = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [plate]
  boundaries: [left, right, top]
  source:
    primitive: rectangle
    size: [10 cm, 5 cm]
    sides: {{left: xmin, right: xmax, top: ymax}}
mesh: {{max_size: 1 cm}}
materials:
  m:
    regions: plate
    properties:
      thermal_conductivity: 15 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 100 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: left, temperature: 400 K}}
      - {{type: convection, boundaries: right, heat_transfer_coefficient: 50 W/(m^2*K),
          external_temperature: 290 K}}
{radiation}
    sources: [{{type: heat_source, regions: plate, power_density: 1e5 W/m^3}}]
    initial: {{temperature: 300 K}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: 60 s, step: 5 s}}
        scheme: {scheme}
        solver: {{relative_tolerance: 1e-12, absolute_tolerance: 1e-12}}
"""
RADIATION = (
    "      - {type: radiation, boundaries: top, emissivity: 0.8, ambient_temperature: 300 K}"
)


def _step_balances(path: Path) -> list[tuple[float, float, float]]:
    """Advance the model step by step; per step: source, stored heat rate and sum of flows."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.nonlinear import newton_options
    from omphys.infrastructure.fenicsx.reaction import boundary_reactions
    from omphys.infrastructure.fenicsx.transient import (
        STARTUP_STEPS,
        THETA,
        NewtonThetaStepper,
        ThetaStepper,
    )

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    assert isinstance(step, Transient)
    context = FenicsxContext(model, mesh, setup, step)
    formulation = HeatFenicsxFormulation(1)
    forms = formulation.stationary(context, setup)
    mass = formulation.mass(context, setup, forms.space)
    unknown = fem.Function(forms.space)
    terms = formulation.nonlinear(context, setup, unknown)
    state = fem.Function(forms.space)
    state.x.array[:] = 300.0
    theta = THETA[step.scheme]
    options = {"ksp_type": "preonly", "pc_type": "lu"}
    prefix = f"balance_{path.stem}_"
    stepper: Any
    if terms is None:
        stepper = ThetaStepper(forms, mass, context.time, state, theta, options, prefix)
    else:
        solver = newton_options(step.solver, options)
        stepper = NewtonThetaStepper(
            forms, mass, context.time, state, unknown, terms.form, theta, solver, prefix
        )
    one = fem.Function(forms.space)
    one.x.array[:] = 1.0
    stored = fem.form(
        ufl.action(ufl.action(mass, state) - ufl.action(mass, stepper.previous), one)
    )
    comm = context.mesh.comm
    power = 1e5 * 0.1 * 0.05  # W/m
    balances = []
    times = step.span.times
    startup = STARTUP_STEPS if theta != 1 else 0
    for number in range(1, len(times)):
        old, new = times[number - 1], times[number]
        if number <= startup:
            substeps = [(old + (new - old) / 2, (new - old) / 2, 1.0), (new, (new - old) / 2, 1.0)]
        else:
            substeps = [(new, new - old, None)]
        for at, dt, weight in substeps:
            stepper.advance(at, dt, theta=weight)
            rate = comm.allreduce(fem.assemble_scalar(stored), op=MPI.SUM) / dt
            flows = boundary_reactions(context, stepper.residual, forms.bcs)
            balances.append((power, rate, sum(v for _, v in flows)))
    if hasattr(stepper, "close"):
        stepper.close()
    return balances


@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
@pytest.mark.parametrize("radiating", [False, True])
def test_energy_balance_closes_at_every_time_step(
    scheme: str, radiating: bool, write_model: Callable[[str, str], Path]
) -> None:
    name = f"balance_{scheme}_{int(radiating)}"
    model = BALANCE.format(name=name, scheme=scheme, radiation=RADIATION if radiating else "")
    balances = _step_balances(write_model(name, model))
    worst = max(abs(rate + flow - power) / power for power, rate, flow in balances)
    print(
        f"balance {scheme} radiation={radiating}: {len(balances)} steps, worst {worst:.1e}, "
        f"first (source, storage, flows) {balances[0]}, last {balances[-1]}"
    )
    assert len(balances) == 12 + (2 if scheme == "crank_nicolson" else 0)
    assert balances[0][1] > 0.1 * balances[0][0]  # the storage term matters
    assert worst < 1e-10
