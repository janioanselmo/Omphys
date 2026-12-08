"""Surface radiation (nonlinear, Newton): MMS, a 1D wall and lumped radiative cooling.

Expected L2 rates of the stationary MMS: P1 -> 2, P2 -> 3. The wall has a
linear exact solution, so P1 is nodally exact and only Newton's tolerance is
left. Lumped cooling (Biot number ~ 1e-4) has the closed form
T(t) = T0 (1 + 3 eps sigma T0^3 t / (rho c_p L))^(-1/3) with T_amb = 0 K.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import SolverSettings, Stationary
from omphys.infrastructure.fenicsx import FenicsxContext
from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver, newton_options
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation
from omphys_heat.infrastructure.fenicsx.formulation import STEFAN_BOLTZMANN as SIGMA

pytestmark = pytest.mark.integration

C = 273.15
K, EPS, T_AMB = 2.0, 0.8, 273.15  # W/(m*K), -, K

MMS = """\
schema_version: 1
name: mms_radiation
geometry:
  space: 2d
  regions: [square]
  boundaries: [fixed, radiating]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{fixed: [xmin, ymin, ymax], radiating: xmax}}
mesh: {{max_size: {max_size} m}}
materials:
  m: {{regions: square, properties: {{thermal_conductivity: 2 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: fixed, temperature: 300 K}}
      - {{type: radiation, boundaries: radiating, emissivity: 0.8, ambient_temperature: 0 degC}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _mms_error(path: Path, degree: int) -> tuple[float, int]:
    """Solve with Newton on the mesh of ``path``; return the L2 error and the unknowns."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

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
    assert terms.guess == pytest.approx(300.0)

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    exact = 300 + 50 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + 30 * x[0] ** 2
    n = ufl.FacetNormal(domain)
    v = ufl.TestFunction(forms.space)
    source = -ufl.div(K * ufl.grad(exact))
    data = K * ufl.dot(ufl.grad(exact), n) + EPS * SIGMA * (exact**4 - T_AMB**4)
    ds = context.ds([Identifier("radiating")])
    residual = (
        ufl.action(forms.a, u) - forms.L + terms.form - source * v * context.dx() - data * v * ds
    )
    boundary = fem.Function(forms.space)
    boundary.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    bcs = [fem.dirichletbc(boundary, context.boundary_dofs(forms.space, [Identifier("fixed")]))]
    u.x.array[:] = terms.guess
    options = newton_options(SolverSettings(), {"ksp_type": "preonly", "pc_type": "lu"})
    iterations = NewtonSolver(residual, u, bcs, options, f"rad_{path.stem}_").solve()
    assert iterations <= 8

    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((u - exact) ** 2 * dx))
    error = float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))
    return error, forms.space.dofmap.index_map.size_global


@pytest.mark.parametrize(("degree", "expected"), [(1, 2.0), (2, 3.0)])
def test_l2_convergence_rate_with_radiation(
    degree: int, expected: float, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    errors, unknowns = [], []
    for divisions in (12, 24, 48):
        path = write_model(f"rad_{degree}_{divisions}", MMS.format(max_size=1 / divisions))
        error, dofs = _mms_error(path, degree)
        errors.append(error)
        unknowns.append(dofs)
    rate = -2 * np.polyfit(np.log(unknowns), np.log(errors), 1)[0]
    assert rate == pytest.approx(expected, abs=0.2), (rate, errors, unknowns)


WALL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [wall]
  boundaries: [left, right]
  source: {{primitive: interval, size: [{length}], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: {max_size}}}
materials:
  m:
    regions: wall
    properties:
      thermal_conductivity: {k} W/(m*K)
      density: {rho} kg/m^3
      heat_capacity: {c_p} J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
{conditions}
{initial}studies:
  main:
    steps:
      - {step}
"""


def _bisect(f: Callable[[float], float], low: float, high: float) -> float:
    for _ in range(200):
        middle = (low + high) / 2
        if f(low) * f(middle) <= 0:
            high = middle
        else:
            low = middle
    return (low + high) / 2


def test_wall_with_radiation_and_convection(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    k, length, t_hot, h, t_ext, eps, t_amb = 1.0, 0.1, 800.0, 10.0, 300.0, 0.9, 280.0
    conditions = [
        "{type: temperature, boundaries: left, temperature: 800 K}",
        "{type: convection, boundaries: right, heat_transfer_coefficient: 10 W/(m^2*K), "
        "external_temperature: 300 K}",
        "{type: radiation, boundaries: right, emissivity: 0.9, ambient_temperature: 280 K}",
    ]
    model = WALL.format(
        name="radiating_wall",
        length="10 cm",
        max_size="1 cm",
        k=k,
        rho=1,
        c_p=1,
        conditions="\n".join(f"      - {c}" for c in conditions),
        initial="",
        step="{type: stationary}",
    )
    out = shared_dir / "out"
    report = run(write_model("radiating_wall", model), out)
    assert report.ok, [str(p) for p in report.problems]

    def balance(t: float) -> float:
        return k * (t_hot - t) / length - h * (t - t_ext) - eps * SIGMA * (t**4 - t_amb**4)

    t_right = _bisect(balance, t_amb, t_hot)
    [field] = report.result.fields if report.result else []
    assert field.maximum == pytest.approx(t_hot, rel=1e-12)
    assert field.minimum == pytest.approx(t_right, rel=1e-9)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert 1 <= manifest["engine"]["newton_iterations"] <= 10
    assert manifest["engine"]["newton_strategy"] == "line_search"  # no fallback needed


@pytest.mark.parametrize(
    ("scheme", "dt", "tolerance"),
    [("crank_nicolson", "1 s", 0.1), ("backward_euler", "0.1 s", 1.0)],
)
def test_lumped_radiative_cooling(
    scheme: str,
    dt: str,
    tolerance: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    t0, length, rho_c, t_end = 1000.0, 0.01, 1.0e6, 200.0
    model = WALL.format(
        name=f"lumped_{scheme}",
        length="1 cm",
        max_size="1 mm",
        k=1.0e4,
        rho=1000,
        c_p=1000,
        conditions="      - {type: radiation, boundaries: right, emissivity: 1, "
        "ambient_temperature: 0 K}",
        initial="    initial: {temperature: 1000 K}\n",
        step=f"{{type: transient, span: {{end: 200 s, step: {dt}}}, scheme: {scheme}, "
        "output_every: 1000}",
    )
    report = run(write_model(f"lumped_{scheme}", model), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    lumped = t0 * (1 + 3 * SIGMA * t0**3 * t_end / (rho_c * length)) ** (-1 / 3)
    [field] = report.result.fields if report.result else []
    assert field.time == pytest.approx(t_end)
    assert field.maximum - field.minimum < 0.1  # nearly uniform: Biot ~ 1e-4
    assert field.maximum == pytest.approx(lumped, abs=tolerance)
