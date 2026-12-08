"""Density and heat capacity tabulated in temperature: the enthalpy form (ADR 0024).

The storage of a transient step is ``(H(T^{n+1}) - H(T^n)) / dt`` with
``H(T) = integral of rho(s) c_p(s) ds`` built exactly from the tables. The
cases are those of ADR 0024, section 6:

- T1, MMS in time with smooth C(T) = rho(T) c_p(T): backward Euler -> 1,
  Crank-Nicolson -> 2.
- T2, as T1 with a five-point c_p table whose knots the solution crosses.
- S, MMS in space with C linear in T, where the Crank-Nicolson quotient is
  exact in time: L2 rates P1 -> 2, P2 -> 3.
- E, exact discrete energy balance on two regions (rho tabulated in one, a
  latent peak of c_p in the other), insulated: the stored heat integral of H
  changes by the heat supplied, to the Newton tolerance, while the integral
  of T is not conserved; with a fixed-temperature face, the consistent
  heat_flow of the last step closes the balance.
- A, lumped body (Biot 1e-8) with rho and c_p linear in T, cooled by
  convection: closed form t(T).
- P, the same body through a latent peak of 1 K: reference by quadrature;
  the regression that apparent-capacity forms fail (they skip the peak).
- The adaptive time step (ADR 0023) on case P, and the manifest entry.

Measured (serial, WSL, dolfinx 0.11, 08/12/2026):

- T1: Euler L2 errors 1.12e-1, 5.45e-2, 2.68e-2 (rate 1.03); Crank-Nicolson
  1.54e-2, 3.78e-3, 9.48e-4 (rate 2.01).
- T2: Euler 9.91e-2, 4.77e-2, 2.33e-2 (1.04); Crank-Nicolson 1.85e-2, 4.58e-3,
  1.14e-3 (2.01).
- S (h = 1/12, 1/24, 1/48): P1 2.30e-1, 5.78e-2, 1.45e-2 (rate 2.08); P2
  4.55e-3, 5.53e-4, 6.87e-5 (3.10).
- E: relative balance error below 5e-15 (P1, P2; Euler, Crank-Nicolson).
- A (error at 200 s): Euler dt = 2, 1, 0.5 s: +0.750, +0.375, +0.188 K (rate
  1.00); Crank-Nicolson dt = 8, 4, 2, 1 s: +4.27e-2, +1.04e-2, +2.58e-3,
  +6.41e-4 K (2.02).
- P (error at 600 s): Euler dt = 20, 10, 5, 2.5 s: +1.167, +0.568, +0.280,
  +0.139 K (1.03); Crank-Nicolson +0.021, +0.0056, +0.0016, +0.0005 K (1.82,
  Rannacher start-up included; the ADR prototype, without it, gave 2.0); about 3
  Newton iterations per step (88 for 30 steps). Adaptive Crank-Nicolson, tol
  1e-5: -0.007 K in 40 steps (10 rejected), steps from 1 s to 60 s.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx import FenicsxContext, NewtonThetaStepper, integrate
from omphys.infrastructure.fenicsx.nonlinear import newton_options
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.interfaces.api import run, validate
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

pytestmark = pytest.mark.integration

LU = {"ksp_type": "preonly", "pc_type": "lu"}


def _build(path: Path, degree: int) -> tuple[FenicsxContext, Any, Any, Any, Transient]:
    """Context, forms, unknown and storage form of the model file at ``path``."""
    from dolfinx import fem

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    assert isinstance(step, Transient)
    context = FenicsxContext(model, mesh, setup, step)
    formulation = HeatFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    unknown = fem.Function(forms.space)
    storage = formulation.storage(context, setup, unknown)
    assert storage is not None
    return context, forms, unknown, storage, step


def _integral(context: FenicsxContext, integrand: Any) -> float:
    from dolfinx import fem
    from mpi4py import MPI

    local = fem.assemble_scalar(fem.form(integrand * context.dx()))
    return float(context.mesh.comm.allreduce(local, op=MPI.SUM))


def _l2(context: FenicsxContext, difference: Any, degree: int) -> float:
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": degree})
    local = fem.assemble_scalar(fem.form(difference**2 * dx))
    return math.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM))


def _rate(steps: list[float], errors: list[float]) -> float:
    import numpy as np

    return float(np.polyfit(np.log(steps), np.log(errors), 1)[0])


# --------------------------------------------------------------------- T1, T2

BAR = """\
schema_version: 1
name: bar
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 0.005 m}}
materials:
  m:
    regions: bar
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: {density}
      heat_capacity: {heat_capacity}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [left, right], temperature: 300 K}}
    initial: {{temperature: 300 K}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: 1 s, step: {dt} s}}
        scheme: {scheme}
        solver: {{relative_tolerance: 1.0e-12, absolute_tolerance: 1.0e-14}}
"""
SMOOTH = {
    "density": "{table: {temperature: [200 K, 400 K], value: [0.8 kg/m^3, 1.2 kg/m^3]}}",
    "heat_capacity": (
        "{table: {temperature: [200 K, 400 K], value: [0.6 J/(kg*K), 1.4 J/(kg*K)]}}"
    ),
}
KNOTS = {
    "density": "1 kg/m^3",
    "heat_capacity": (
        "{table: {temperature: [200 K, 260 K, 300 K, 340 K, 400 K], "
        "value: [0.6 J/(kg*K), 1.0 J/(kg*K), 0.9 J/(kg*K), 1.3 J/(kg*K), 1.4 J/(kg*K)]}}"
    ),
}


def _time_error(path: Path) -> float:
    """L2 error at t = 1 s of T = 300 + 50 sin(pi x) cos(t) (P2), through ``integrate``."""
    import ufl
    from dolfinx import fem

    context, forms, unknown, storage, step = _build(path, 2)
    x, t = ufl.SpatialCoordinate(context.mesh), context.time
    exact = 300 + 50 * ufl.sin(ufl.pi * x[0]) * ufl.cos(t)
    fields = {"temperature": exact}
    capacity = context.material_expression("density", fields) * context.material_expression(
        "heat_capacity", fields
    )
    source = capacity * (-50 * ufl.sin(ufl.pi * x[0]) * ufl.sin(t)) + 50 * ufl.pi**2 * ufl.sin(
        ufl.pi * x[0]
    ) * ufl.cos(t)
    forms.L = forms.L + source * ufl.TestFunction(forms.space) * context.dx()
    state = fem.Function(forms.space)
    context.time.value = 0.0
    state.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    integrate(
        context, forms, None, state, step, LU, f"t_{path.stem}_", unknown=unknown, storage=storage
    )
    assert float(context.time.value) == pytest.approx(1.0)
    return _l2(context, state - exact, 8)


@pytest.mark.parametrize(
    ("scheme", "steps", "expected"),
    [("backward_euler", [0.1, 0.05, 0.025], 1.0), ("crank_nicolson", [0.2, 0.1, 0.05], 2.0)],
)
def test_time_convergence_with_smooth_tabulated_capacity(
    scheme: str, steps: list[float], expected: float, write_model: Callable[[str, str], Path]
) -> None:
    """T1. Smooth C(T): the orders of the constant-capacity scheme."""
    errors = [
        _time_error(write_model(f"t1_{scheme}_{i}", BAR.format(dt=dt, scheme=scheme, **SMOOTH)))
        for i, dt in enumerate(steps)
    ]
    assert _rate(steps, errors) == pytest.approx(expected, abs=0.15), errors


@pytest.mark.parametrize(
    ("scheme", "steps", "low"),
    [("backward_euler", [0.1, 0.05, 0.025], 0.85), ("crank_nicolson", [0.2, 0.1, 0.05], 1.8)],
)
def test_time_convergence_when_the_solution_crosses_table_points(
    scheme: str, steps: list[float], low: float, write_model: Callable[[str, str], Path]
) -> None:
    """T2. The quotient's local error is O(dt) only in the steps that cross a knot."""
    errors = [
        _time_error(write_model(f"t2_{scheme}_{i}", BAR.format(dt=dt, scheme=scheme, **KNOTS)))
        for i, dt in enumerate(steps)
    ]
    rate = _rate(steps, errors)
    assert low <= rate <= low + 0.4, (rate, errors)


# -------------------------------------------------------------------------- S

SQUARE = """\
schema_version: 1
name: square
geometry:
  space: 2d
  regions: [square]
  boundaries: [edge]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{edge: [xmin, xmax, ymin, ymax]}}
mesh: {{max_size: {size} m}}
materials:
  m:
    regions: square
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1 kg/m^3
      heat_capacity:
        table: {{temperature: [200 K, 400 K], value: [0.6 J/(kg*K), 1.4 J/(kg*K)]}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: edge, temperature: 300 K}}
    initial: {{temperature: 300 K}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: 1 s, step: 0.25 s}}
        scheme: crank_nicolson
        solver: {{relative_tolerance: 1.0e-12, absolute_tolerance: 1.0e-14}}
"""


def _space_error(path: Path, degree: int) -> tuple[float, int]:
    """L2 error at t = 1 s of T = 300 + 50 sin(pi x) sin(pi y) + 20 t, Crank-Nicolson steps."""
    import ufl
    from dolfinx import fem

    context, forms, unknown, storage, step = _build(path, degree)
    x, t = ufl.SpatialCoordinate(context.mesh), context.time
    bump = 50 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1])
    exact = 300 + bump + 20 * t
    capacity = context.material_expression("heat_capacity", {"temperature": exact})
    source = 20 * capacity + 2 * ufl.pi**2 * bump
    forms.L = forms.L + source * ufl.TestFunction(forms.space) * context.dx()
    compiled = fem.Expression(exact, forms.space.element.interpolation_points)
    boundary = fem.Function(forms.space)
    boundary.interpolate(compiled)
    forms.bcs = [
        fem.dirichletbc(boundary, context.boundary_dofs(forms.space, [Identifier("edge")]))
    ]
    state = fem.Function(forms.space)
    context.time.value = 0.0
    state.interpolate(compiled)
    options = newton_options(step.solver, LU)
    with NewtonThetaStepper(
        forms,
        None,
        context.time,
        state,
        unknown,
        None,
        0.5,
        options,
        f"s_{path.stem}_",
        lambda: boundary.interpolate(compiled),
        storage,
    ) as stepper:
        for n in range(1, 5):
            stepper.advance(0.25 * n, 0.25)
    return _l2(context, state - exact, 2 * degree + 4), forms.space.dofmap.index_map.size_global


@pytest.mark.parametrize(("degree", "expected"), [(1, 2.0), (2, 3.0)])
def test_space_convergence_with_tabulated_capacity(
    degree: int, expected: float, write_model: Callable[[str, str], Path]
) -> None:
    """S. No time error by construction: the rates of the stationary MMS."""
    import numpy as np

    errors, unknowns = [], []
    for divisions in (12, 24, 48):
        path = write_model(f"s_{degree}_{divisions}", SQUARE.format(size=1 / divisions))
        error, dofs = _space_error(path, degree)
        errors.append(error)
        unknowns.append(dofs)
    rate = -2 * np.polyfit(np.log(unknowns), np.log(errors), 1)[0]
    assert rate == pytest.approx(expected, abs=0.15), (rate, errors, unknowns)


# -------------------------------------------------------------------------- E

LATENT = (
    "{table: {temperature: [300 K, 399.5 K, 400 K, 400.5 K, 600 K], value: [1000 J/(kg*K), "
    "1000 J/(kg*K), 401000 J/(kg*K), 1000 J/(kg*K), 1000 J/(kg*K)]}}"
)
"""Base c_p of 1000 J/(kg*K) and a triangle of area 2e5 J/kg between 399.5 and 400.5 K."""

TWO = """\
schema_version: 1
name: two
geometry:
  space: 2d
  regions: [a, b]
  boundaries: [left, right]
  source:
    cad: {cad}
    regions: {{a: A, b: B}}
    boundaries:
      left: {{line: {{x: 0 m}}}}
      right: {{line: {{x: 10 mm}}}}
mesh: {{max_size: 1 mm}}
materials:
  steel:
    regions: a
    properties:
      thermal_conductivity: 50 W/(m*K)
      density: {{table: {{temperature: [300 K, 600 K], value: [8000 kg/m^3, 7600 kg/m^3]}}}}
      heat_capacity: 500 J/(kg*K)
  wax:
    regions: b
    properties:
      thermal_conductivity: 50 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: {latent}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions: [{conditions}]
    sources:
      - {{type: heat_source, regions: a, power_density: {power} W/m^3}}
    initial: {{temperature: 350 K}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: 2 s, step: 0.1 s}}
        scheme: {scheme}
        solver: {{relative_tolerance: 1.0e-12, absolute_tolerance: 1.0e-12}}
"""
RECTANGLES = [("A", (0, 0), (5, 10)), ("B", (5, 0), (5, 10))]
FIXED = "{type: temperature, boundaries: right, temperature: 380 K}"


def _energy_run(
    path: Path, degree: int
) -> tuple[FenicsxContext, Any, list[float], list[float], Any, float, list[Any]]:
    """Integrate case E from T0 = 350 + 100 x / (1 cm) K; return E(t) and the last residual."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    context, forms, unknown, storage, step = _build(path, degree)
    x = ufl.SpatialCoordinate(context.mesh)
    state = fem.Function(forms.space)
    state.interpolate(
        fem.Expression(350 + 100 * x[0] / 0.01, forms.space.element.interpolation_points)
    )
    ones = fem.Function(forms.space)
    ones.x.array[:] = 1.0
    # E(t) = integral of H(T_h) as the storage form tested with v = 1: the same expression
    # and quadrature. Integrating H(T_h) alone lets UFL pick a lower degree, and the balance
    # then closed only to ~1e-4.
    stored = fem.form(ufl.action(ufl.replace(storage, {unknown: state}), ones))
    energies: list[float] = []
    temperatures: list[float] = []

    def write(at: float, current: Any) -> None:
        local = fem.assemble_scalar(stored)
        energies.append(float(context.mesh.comm.allreduce(local, op=MPI.SUM)))
        temperatures.append(_integral(context, current))

    prefix = f"e_{path.stem}_"
    last: list[Any] = []
    integrate(
        context,
        forms,
        None,
        state,
        step,
        LU,
        prefix,
        write,
        unknown=unknown,
        last_step=lambda form, at: last.extend((form, at)),
        storage=storage,
    )
    area_a = _integral(context, fem.Constant(context.mesh, 1.0) * _indicator(context, "a"))
    return context, forms, energies, temperatures, step, area_a, last


def _indicator(context: FenicsxContext, region: str) -> Any:
    from dolfinx import fem

    indicator = fem.Function(fem.functionspace(context.mesh, ("DG", 0)))
    indicator.x.array[context.cell_tags.find(context.region_tag(Identifier(region)))] = 1.0
    indicator.x.scatter_forward()
    return indicator


@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
@pytest.mark.parametrize("degree", [1, 2])
def test_stored_heat_changes_by_the_heat_supplied_exactly(
    degree: int,
    scheme: str,
    write_model: Callable[[str, str], Path],
    step_file: Callable[[str, list[Any]], Path],
) -> None:
    """E. Insulated: E(t_f) - E(0) = Q0 |A| t_f, also through the latent peak of region b."""
    cad = step_file("two", RECTANGLES)
    power = 1.0e8
    text = TWO.format(
        cad=cad.name, latent=LATENT, degree=degree, conditions="", power=power, scheme=scheme
    )
    path = write_model(f"e_{degree}_{scheme}", text)
    _, _, energies, _, _, area_a, _ = _energy_run(path, degree)
    supplied = power * area_a * 2.0  # J per metre of depth
    assert area_a == pytest.approx(5e-5, rel=1e-12)
    assert energies[-1] - energies[0] == pytest.approx(supplied, rel=1e-9)


def test_integral_of_temperature_is_not_conserved_but_stored_heat_is(
    write_model: Callable[[str, str], Path], step_file: Callable[[str, list[Any]], Path]
) -> None:
    """E without source: the test sees the nonlinearity (H is the invariant, T is not)."""
    cad = step_file("two", RECTANGLES)
    text = TWO.format(
        cad=cad.name, latent=LATENT, degree=1, conditions="", power=0.0, scheme="crank_nicolson"
    )
    _, _, energies, temperatures, _, _, _ = _energy_run(write_model("e_free", text), 1)
    assert energies[-1] == pytest.approx(energies[0], rel=1e-9, abs=1e-9 * abs(energies[0]))
    assert abs(temperatures[-1] - temperatures[0]) > 1e-4 * abs(temperatures[0])


def test_heat_flow_of_the_last_step_closes_the_energy_balance(
    write_model: Callable[[str, str], Path], step_file: Callable[[str, list[Any]], Path]
) -> None:
    """E with a face at 380 K: sum of the flows = Q0 |A| - (E^{n+1} - E^n) / dt."""
    from omphys.infrastructure.fenicsx.reaction import boundary_reactions

    cad = step_file("two", RECTANGLES)
    power = 1.0e8
    text = TWO.format(
        cad=cad.name,
        latent=LATENT,
        degree=1,
        conditions=FIXED,
        power=power,
        scheme="crank_nicolson",
    )
    context, forms, energies, _, _, area_a, last = _energy_run(write_model("e_flow", text), 1)
    residual, at = last
    flows = dict(boundary_reactions(context, residual, forms.bcs))
    storage = (energies[-1] - energies[-2]) / 0.1
    assert at == pytest.approx(1.95)
    assert flows["left"] == pytest.approx(0.0, abs=1e-9 * power * area_a)
    assert flows["right"] == pytest.approx(power * area_a - storage, rel=1e-8)


# ----------------------------------------------------------------------- A, P

LUMPED = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [wall]
  boundaries: [inner, outer]
  source: {{primitive: interval, size: [1 cm], sides: {{inner: xmin, outer: xmax}}}}
mesh: {{max_size: 1 mm}}  # enough cells for every process under mpirun -n 2
materials:
  m:
    regions: wall
    properties:
      thermal_conductivity: 1.0e8 W/(m*K)
      density: {density}
      heat_capacity: {heat_capacity}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - type: convection
        boundaries: outer
        heat_transfer_coefficient: 100 W/(m^2*K)
        external_temperature: 300 K
    initial: {{temperature: {t0} K}}
studies:
  main:
    steps:
      - {step}
"""
LINEAR = {
    "density": "{table: {temperature: [300 K, 500 K], value: [1000 kg/m^3, 900 kg/m^3]}}",
    "heat_capacity": (
        "{table: {temperature: [300 K, 500 K], value: [500 J/(kg*K), 1500 J/(kg*K)]}}"
    ),
}
BETA = 100 / 0.01  # h / L, W/(m^3*K)


def _bisect(time_to: Callable[[float], float], at: float, low: float, high: float) -> float:
    """Temperature reached at ``at`` (s), ``time_to(T)`` decreasing in T."""
    for _ in range(200):
        mid = 0.5 * (low + high)
        low, high = (low, mid) if time_to(mid) < at else (mid, high)
    return 0.5 * (low + high)


def _lumped_linear(at: float) -> float:
    """T(t) of case A: C(theta) dtheta/dt = -beta theta, C = C0 + C1 theta + C2 theta^2."""
    c0, c1, c2, theta0 = 5.0e5, 4750.0, -2.5, 200.0

    def time_to(t: float) -> float:
        theta = t - 300
        return (
            c0 * math.log(theta0 / theta) + c1 * (theta0 - theta) + c2 * (theta0**2 - theta**2) / 2
        ) / BETA

    return _bisect(time_to, at, 300 + 1e-9, 500.0)


def _lumped_latent(at: float, t0: float = 450.0) -> float:
    """T(t) of case P: t(T) = integral from T to T0 of C(s) / (beta (s - 300)) ds."""
    import numpy as np

    points = [300.0, 399.5, 400.0, 400.5, 600.0]
    values = [1.0e6, 1.0e6, 4.01e8, 1.0e6, 1.0e6]  # rho c_p, J/(m^3*K)
    nodes, weights = np.polynomial.legendre.leggauss(40)

    def time_to(t: float) -> float:
        cuts = [t, *(p for p in points if t < p < t0), t0]
        total = 0.0
        for lo, hi in itertools.pairwise(cuts):
            s = 0.5 * (hi - lo) * nodes + 0.5 * (hi + lo)
            c = np.interp(s, points, values)
            total += 0.5 * (hi - lo) * float(np.sum(weights * c / (BETA * (s - 300))))
        return total

    return _bisect(time_to, at, 300 + 1e-6, t0)


def _lumped_run(
    write_model: Callable[[str, str], Path], out: Path, name: str, step: str, **values: str
) -> tuple[float, dict[str, Any]]:
    report = run(write_model(name, LUMPED.format(name=name, step=step, **values)), out / name)
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    return 0.5 * (field.maximum + field.minimum), report.manifest["engine"]


def test_lumped_references_match_the_adr() -> None:
    assert _lumped_linear(50.0) == pytest.approx(432.3094, abs=1e-4)
    assert _lumped_linear(100.0) == pytest.approx(378.7233, abs=1e-4)
    assert _lumped_linear(200.0) == pytest.approx(318.5892, abs=1e-4)
    assert _lumped_latent(600.0) == pytest.approx(302.7474, abs=1e-4)


@pytest.mark.parametrize(
    ("scheme", "steps", "expected", "finest"),
    [
        ("backward_euler", [4.0, 2.0, 1.0], 1.0, 0.4),
        ("crank_nicolson", [8.0, 4.0, 2.0], 2.0, 5e-3),
    ],
)
def test_lumped_body_with_linear_rho_and_cp_matches_the_closed_form(
    scheme: str,
    steps: list[float],
    expected: float,
    finest: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    """A. Error at 200 s against the closed form."""
    exact = _lumped_linear(200.0)
    errors = []
    for i, dt in enumerate(steps):
        step = f"{{type: transient, span: {{end: 200 s, step: {dt} s}}, scheme: {scheme}}}"
        mean, engine = _lumped_run(
            write_model, shared_dir, f"a_{scheme}_{i}", step, t0="500", **LINEAR
        )
        errors.append(abs(mean - exact))
        assert engine["nonlinear_storage"] == ["heat"]
    assert _rate(steps, errors) == pytest.approx(expected, abs=0.1), errors
    assert errors[-1] <= finest, errors


@pytest.mark.parametrize(
    ("scheme", "steps", "expected", "finest"),
    [
        ("backward_euler", [20.0, 10.0, 5.0], 1.0, 0.4),
        ("crank_nicolson", [20.0, 10.0, 5.0], 2.0, 5e-3),
    ],
)
def test_lumped_body_through_a_latent_peak_converges(
    scheme: str,
    steps: list[float],
    expected: float,
    finest: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    """P. The latent heat is accounted for whatever the step (apparent capacity: -2.4 K)."""
    exact = _lumped_latent(600.0)
    errors = []
    for i, dt in enumerate(steps):
        step = f"{{type: transient, span: {{end: 600 s, step: {dt} s}}, scheme: {scheme}}}"
        mean, _ = _lumped_run(
            write_model,
            shared_dir,
            f"p_{scheme}_{i}",
            step,
            t0="450",
            density="1000 kg/m^3",
            heat_capacity=LATENT,
        )
        errors.append(abs(mean - exact))
    assert _rate(steps, errors) == pytest.approx(expected, abs=0.25), errors
    assert errors[-1] <= finest, errors


def test_adaptive_step_through_a_latent_peak(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """P with the adaptive step (ADR 0023): accurate, with steps growing off the peak."""
    step = (
        "{type: transient, span: {end: 600 s, step: 600 s}, scheme: crank_nicolson, "
        "adaptive: {tolerance: 1e-5, initial_step: 1 s}}"
    )
    mean, engine = _lumped_run(
        write_model,
        shared_dir,
        "p_adaptive",
        step,
        t0="450",
        density="1000 kg/m^3",
        heat_capacity=LATENT,
    )
    assert mean == pytest.approx(_lumped_latent(600.0), abs=0.02)
    assert engine["nonlinear_storage"] == ["heat"]
    assert engine["time_step_max_s"] > 10 * engine["time_step_min_s"]
    assert engine["newton_iterations"] >= engine["time_steps"]
