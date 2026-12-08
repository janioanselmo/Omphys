"""Thermal conductivity tabulated in temperature, k(T): MMS, Kirchhoff wall and errors.

- Wall with k linear in T between two table points, 500 K on one face and
  convection on the other: the Kirchhoff transform gives the face temperature
  T_s from  integral_{T_s}^{T_1} k(T) dT = h (T_s - T_inf) L. P1 is nodally
  exact in 1D when k(u_h) is integrated exactly, which holds for a linear k.
- MMS in 2D with a five-point table (k piecewise linear in T): L2 rates P1 -> 2,
  P2 -> 3, solved with the backend's Newton solver.
- A long transient reaches the steady Kirchhoff solution.
- Tables in a variable the physics does not solve are reported; a density
  tabulated in temperature runs in a transient step, in enthalpy form (ADR
  0024; its verification is in ``test_heat_tabulated_capacity.py``).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import SolverSettings, Stationary
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

pytestmark = pytest.mark.integration

T1, T_INF, H, L = 500.0, 300.0, 200.0, 0.05  # K, K, W/(m^2*K), m
TA, TB, KA, KB = 250.0, 600.0, 10.0, 30.0  # table: k(TA) = KA, k(TB) = KB


def _k(t: float) -> float:
    return KA + (KB - KA) * (t - TA) / (TB - TA)


def _kirchhoff_face() -> float:
    """Face temperature where conduction through the wall equals convection."""

    def imbalance(ts: float) -> float:
        conducted = 0.5 * (_k(ts) + _k(T1)) * (T1 - ts) / L  # exact: k is linear in T
        return conducted - H * (ts - T_INF)

    low, high = T_INF, T1
    for _ in range(200):
        mid = 0.5 * (low + high)
        low, high = (mid, high) if imbalance(mid) > 0 else (low, mid)
    return 0.5 * (low + high)


WALL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [wall]
  boundaries: [hot, cooled]
  source: {{primitive: interval, size: [5 cm], sides: {{hot: xmin, cooled: xmax}}}}
mesh: {{max_size: 5 mm}}
materials:
  m:
    regions: wall
    properties:
      thermal_conductivity:
        table: {{{variable}: [{a}, {b}], value: [10 W/(m*K), 30 W/(m*K)]}}
      density: {density}
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 500 K}}
      - type: convection
        boundaries: cooled
        heat_transfer_coefficient: 200 W/(m^2*K)
        external_temperature: 300 K
    initial: {{temperature: 300 K}}
studies:
  main: {{steps: [{step}]}}
"""


def _wall(
    name: str,
    step: str = "{type: stationary}",
    variable: str = "temperature",
    a: str = "250 K",
    b: str = "600 K",
    density: str = "1000 kg/m^3",
) -> str:
    return WALL.format(name=name, step=step, variable=variable, a=a, b=b, density=density)


def test_wall_with_linear_conductivity_matches_kirchhoff(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report = run(write_model("kirchhoff", _wall("kirchhoff")), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    assert field.maximum == pytest.approx(T1, rel=1e-12)
    assert field.minimum == pytest.approx(_kirchhoff_face(), rel=1e-9)
    assert report.manifest["engine"]["newton_iterations"] >= 1
    assert report.manifest["engine"]["newton_strategy"] == "line_search"


def test_long_transient_reaches_the_kirchhoff_solution(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    # alpha = k / (rho c_p) ~ 2e-2 m^2/s with rho c_p = 1000: L^2/alpha ~ 0.1 s.
    step = "{type: transient, span: {end: 5 s, step: 0.1 s}}"
    report = run(write_model("warm", _wall("warm", step)), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    assert field.minimum == pytest.approx(_kirchhoff_face(), rel=1e-7)


def test_table_in_an_unsolved_variable_is_reported(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    model = _wall("pressure", variable="pressure", a="1 bar", b="2 bar")
    report = run(write_model("pressure", model), shared_dir / "out")
    [problem] = report.problems
    assert "tabulated in pressure, which the physics heat does not solve" in str(problem)


def test_tabulated_density_runs_in_a_transient_step(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    density = "{table: {temperature: [250 K, 600 K], value: [1000 kg/m^3, 900 kg/m^3]}}"
    step = "{type: transient, span: {end: 5 s, step: 0.1 s}}"
    report = run(write_model("rho", _wall("rho", step, density=density)), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    engine = report.manifest["engine"]
    assert engine["nonlinear_storage"] == ["heat"]
    [field] = report.result.fields if report.result else []
    assert field.minimum == pytest.approx(_kirchhoff_face(), rel=1e-7)


def test_tabulated_density_in_an_unsolved_variable_is_reported_in_a_transient_step(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    density = "{table: {pressure: [1 bar, 2 bar], value: [1000 kg/m^3, 900 kg/m^3]}}"
    step = "{type: transient, span: {end: 1 s, step: 0.5 s}}"
    report = run(write_model("rhop", _wall("rhop", step, density=density)), shared_dir / "out")
    [problem] = report.problems
    assert "density is tabulated in pressure, which the physics heat does not solve" in str(
        problem
    )


MMS = """\
schema_version: 1
name: mms_table
geometry:
  space: 2d
  regions: [square]
  boundaries: [fixed, cooled]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{fixed: [xmin, ymin, ymax], cooled: xmax}}
mesh: {{max_size: {max_size} m}}
materials:
  m:
    regions: square
    properties:
      thermal_conductivity:
        table:
          temperature: [250 K, 300 K, 350 K, 400 K, 450 K]
          value: [1 W/(m*K), 1.5 W/(m*K), 2.5 W/(m*K), 3 W/(m*K), 3.2 W/(m*K)]
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: fixed, temperature: 300 K}}
      - type: convection
        boundaries: cooled
        heat_transfer_coefficient: 10 W/(m^2*K)
        external_temperature: 0 degC
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _mms_error(path: Path, degree: int) -> tuple[float, int]:
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.backend import petsc_options
    from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver, newton_options

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    context = FenicsxContext(model, mesh, setup, step)
    formulation = HeatFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    u = fem.Function(forms.space)
    terms = formulation.nonlinear(context, setup, u)
    assert terms is not None

    x = ufl.SpatialCoordinate(context.mesh)
    exact = 300 + 50 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + 30 * x[0] ** 2
    k = context.material_expression("thermal_conductivity", {"temperature": exact})
    n = ufl.FacetNormal(context.mesh)
    v = ufl.TestFunction(forms.space)
    source = -ufl.div(k * ufl.grad(exact))
    robin = k * ufl.dot(ufl.grad(exact), n) + 10.0 * (exact - 273.15)
    rhs = forms.L + source * v * context.dx() + robin * v * context.ds([Identifier("cooled")])
    residual = ufl.action(forms.a, u) - rhs + terms.form

    boundary = fem.Function(forms.space)
    boundary.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    dofs = context.boundary_dofs(forms.space, [Identifier("fixed")])
    u.x.array[:] = terms.guess
    settings = SolverSettings(relative_tolerance=1e-12, absolute_tolerance=1e-12)
    options = newton_options(settings, petsc_options(settings))
    NewtonSolver(residual, u, [fem.dirichletbc(boundary, dofs)], options, f"tab{degree}_").solve()

    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((u - exact) ** 2 * dx))
    error = float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))
    return error, forms.space.dofmap.index_map.size_global


@pytest.mark.parametrize(("degree", "expected"), [(1, 2.0), (2, 3.0)])
def test_l2_convergence_rate_with_tabulated_conductivity(
    degree: int, expected: float, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    errors, unknowns = [], []
    for divisions in (12, 24, 48):
        path = write_model(f"tab_{degree}_{divisions}", MMS.format(max_size=1 / divisions))
        error, dofs = _mms_error(path, degree)
        errors.append(error)
        unknowns.append(dofs)
    rate = -2 * np.polyfit(np.log(unknowns), np.log(errors), 1)[0]
    assert rate == pytest.approx(expected, abs=0.2), (rate, errors, unknowns)
