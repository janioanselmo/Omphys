"""Electrical conductivity given as an expression in the material (ADR 0045).

1. **MMS** on the unit square: ``sigma = 2 S/m (1 + x^2) (1 + 0.1 |grad V|^2 + 0.05 V)``
   (space, the potential's gradient and the potential itself), written in the model
   file; the formulation puts it in Newton's residual and UFL derives the Jacobian.
   The manufactured source and boundary current come from the same expression,
   evaluated at the exact potential. L2 rates P1 -> 2, P2 -> 3.
2. **1D analytical** bar ``0 < x < L``, ground at 0, inward current density ``J``
   at ``L``, ``sigma = sigma0 (1 + x/L)(1 + |V'|/E0)``: the current is uniform,
   so ``g = V'`` solves ``sigma0 (1 + x/L)(1 + g/E0) g = J``, and with
   ``a = 4 J/(sigma0 E0)``, ``w = 1 + x/L``,
   ``V(x) = (E0 L/2) [F(w) - F(1) - x/L]``, ``F(w) = sqrt(w (w + a)) + a ln(sqrt(w) +
   sqrt(w + a))``. Newton starts from a uniform potential, where ``|V'| = 0``.
3. **Feedback from a state variable** (ADR 0042) through the material: the bar
   fed with ``J``, ``sigma = sigma0 + c s`` in the material, ``ds/dt = k |grad V|``
   carried by the electric physics; ``sigma0 s + c s^2/2 = k J t``; the state
   enters the conductivity through the explicit predictor, order 2 in time in ``s``
   and in ``V(x) = J x / sigma``.

Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import SolverSettings, Stationary
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_electric.infrastructure.fenicsx import ElectricFenicsxFormulation

pytestmark = pytest.mark.integration

SIGMA = (
    "2[S/m]*(1 + x^2/1[m^2])*(1 + 0.1*(norm(grad(electric_potential))/1[V/m])^2"
    " + 0.05*electric_potential/1[V])"
)

MMS = """\
schema_version: 1
name: mms_sigma
geometry:
  space: 2d
  regions: [body]
  boundaries: [fixed, fed]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{fixed: [xmin, ymin, ymax], fed: xmax}}
mesh: {{max_size: {max_size} m}}
materials:
  m:
    regions: body
    properties:
      electrical_conductivity: {{expression: "{sigma}"}}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {{type: ground, boundaries: fixed}}
      - {{type: normal_current_density, boundaries: fed, current_density: 0 A/m^2}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _exact(x: Any) -> Any:
    """Manufactured potential, in V; its gradient never vanishes (dV/dx >= 3 - pi/2)."""
    import ufl

    return 1 + 3 * x[0] + 0.5 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1])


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
    formulation = ElectricFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    u = fem.Function(forms.space)
    terms = formulation.nonlinear(context, setup, u)
    assert terms is not None  # sigma reads the potential: Newton's residual

    x = ufl.SpatialCoordinate(context.mesh)
    exact = _exact(x)
    sigma = context.material_expression("electrical_conductivity", {"electric_potential": exact})
    n = ufl.FacetNormal(context.mesh)
    v = ufl.TestFunction(forms.space)
    source = -ufl.div(sigma * ufl.grad(exact))
    inward = sigma * ufl.dot(ufl.grad(exact), n)
    rhs = forms.L + source * v * context.dx() + inward * v * context.ds([Identifier("fed")])
    residual = ufl.action(forms.a, u) - rhs + terms.form

    boundary = fem.Function(forms.space)
    boundary.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    dofs = context.boundary_dofs(forms.space, [Identifier("fixed")])
    u.x.array[:] = terms.guess
    settings = SolverSettings(relative_tolerance=1e-12, absolute_tolerance=1e-12)
    options = newton_options(settings, petsc_options(settings))
    prefix = f"sigma_expr_{degree}_"
    NewtonSolver(residual, u, [fem.dirichletbc(boundary, dofs)], options, prefix).solve()

    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((u - exact) ** 2 * dx))
    error = float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))
    return error, forms.space.dofmap.index_map.size_global


@pytest.mark.parametrize(("degree", "expected"), [(1, 2.0), (2, 3.0)])
def test_mms_with_a_conductivity_in_space_and_in_the_field_gradient(
    degree: int, expected: float, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    errors, unknowns = [], []
    for divisions in (12, 24, 48):
        text = MMS.format(max_size=1 / divisions, sigma=SIGMA)
        error, dofs = _mms_error(write_model(f"sigma_{degree}_{divisions}", text), degree)
        errors.append(error)
        unknowns.append(dofs)
    rate = -2 * np.polyfit(np.log(unknowns), np.log(errors), 1)[0]
    print(f"sigma(x, V, |grad V|) P{degree}: errors {errors}, rate {rate:.3f}")
    assert rate == pytest.approx(expected, abs=0.2), (rate, errors, unknowns)


def test_a_fixed_quadrature_degree_keeps_the_rate(
    write_model: Callable[[str, str], Path],
) -> None:
    """``discretization.quadrature_degree`` reaches every measure and keeps P2's rate.

    The conductivity's estimated degree is far above 4; with the quadrature fixed
    at 2 * degree the forms are cheaper and the L2 rate is still 3.
    """
    import numpy as np

    errors, unknowns = [], []
    for divisions in (12, 24, 48):
        text = MMS.format(max_size=1 / divisions, sigma=SIGMA).replace(
            "    type: electric_currents\n",
            "    type: electric_currents\n    discretization: {degree: 2, quadrature_degree: 4}\n",
        )
        path = write_model(f"sigma_quadrature_{divisions}", text)
        error, dofs = _mms_error(path, 2)
        errors.append(error)
        unknowns.append(dofs)
    report = validate(path)
    assert report.model is not None and report.document is not None
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    context = FenicsxContext(model, mesh, model.physics[0], model.studies[0].steps[0])
    assert context.dx().metadata() == {"quadrature_degree": 4}
    assert context.ds([Identifier("fed")]).metadata() == {"quadrature_degree": 4}
    rate = -2 * np.polyfit(np.log(unknowns), np.log(errors), 1)[0]
    print(f"sigma(x, V, |grad V|) P2, quadrature degree 4: errors {errors}, rate {rate:.3f}")
    assert rate == pytest.approx(3.0, abs=0.2), (rate, errors, unknowns)


BAR = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [bar]
  boundaries: [grounded, fed]
  source: {{primitive: interval, size: [1 m], sides: {{grounded: xmin, fed: xmax}}}}
mesh: {{max_size: {h} m}}
materials:
  m:
    regions: bar
    properties:
      electrical_conductivity: {{expression: "{sigma}"}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: ground, boundaries: grounded}}
      - {{type: normal_current_density, boundaries: fed, current_density: 2 A/m^2}}
{states}studies:
  main: {{steps: [{study}]}}
probes:
  quarter: {{point: [0.25 m]}}
  middle: {{point: [0.5 m]}}
  end: {{point: [1 m]}}
"""

STATIONARY = "{type: stationary, solver: {relative_tolerance: 1e-12}}"


def _rows(path: Path) -> list[dict[str, str]]:
    """Rows of a CSV file, read on rank 0 and shared."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    shared: list[dict[str, str]] = comm.bcast(rows, root=0)
    return shared


def _potential_1d(x: float, current: float = 2.0) -> float:
    """Exact V(x), in V, of case 2 (sigma0 = 1 S/m, E0 = 1 V/m, L = 1 m)."""
    a = 4 * current

    def f(w: float) -> float:
        return math.sqrt(w * (w + a)) + a * math.log(math.sqrt(w) + math.sqrt(w + a))

    return 0.5 * (f(1 + x) - f(1.0) - x)


@pytest.mark.parametrize("degree", [1, 2])
def test_a_conductivity_in_the_field_strength_matches_the_closed_form(
    degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    sigma = "1[S/m]*(1 + x/1[m])*(1 + norm(grad(electric_potential))/1[V/m])"
    errors = []
    for h in (0.1, 0.05, 0.025):
        name = f"strength_p{degree}_{round(1 / h)}"
        text = BAR.format(name=name, h=h, degree=degree, sigma=sigma, states="", study=STATIONARY)
        out = shared_dir / name
        report = run(write_model(name, text), out)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        assert report.manifest["engine"]["newton_iterations"] >= 2
        currents = {q.boundary: q.value for q in report.result.boundary_quantities}
        assert currents["grounded"] == pytest.approx(2.0, rel=1e-9)  # outward at ground
        rows = _rows(out / "main_electric_probes.csv")
        error = max(
            abs(float(r["electric_potential [V]"]) - _potential_1d(x))
            for r, x in zip(rows, (0.25, 0.5, 1.0), strict=True)
        )
        errors.append(error)
    rates = [math.log2(a / b) for a, b in pairwise(errors)]
    print(f"sigma(|grad V|) P{degree}: errors {errors}, orders {rates}")
    assert errors[-1] < (2e-4 if degree == 1 else 1e-6)
    assert all(r > 1.8 for r in rates)


def test_a_conductivity_fed_back_by_a_state_variable(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    sigma0, c, kj = 1.0, 1.0, 1.0  # S/m, S/m, k*J in S/(m*s)
    states = """\
state_variables:
  s:
    physics: electric
    rate: "0.5[m/(V*s)]*norm(grad(electric_potential))"
    initial: 0
"""

    def exact(t: float) -> float:
        return (-sigma0 + math.sqrt(sigma0**2 + 2 * c * kj * t)) / c

    s_errors, v_errors = [], []
    for step in (0.1, 0.05, 0.025):
        name = f"fed_{round(1 / step)}"
        study = f"{{type: transient, span: {{end: 1 s, step: {step} s}}}}"
        sigma = "1[S/m] + 1[S/m]*s"
        text = BAR.format(name=name, h=0.1, degree=1, sigma=sigma, states=states, study=study)
        out = shared_dir / name
        report = run(write_model(name, text), out)
        assert report.ok, [str(p) for p in report.problems]
        s_rows = [r for r in _rows(out / "main_electric_s_probes.csv") if r["probe"] == "middle"]
        s_column = next(k for k in s_rows[0] if k.startswith("s ["))
        s_errors.append(abs(float(s_rows[-1][s_column]) - exact(1.0)))
        v_rows = [r for r in _rows(out / "main_electric_probes.csv") if r["probe"] == "end"]
        v_end = float(v_rows[-1]["electric_potential [V]"])
        v_errors.append(abs(v_end - 2.0 * 1.0 / (sigma0 + c * exact(1.0))))
    s_rates = [math.log2(a / b) for a, b in pairwise(s_errors)]
    v_rates = [math.log2(a / b) for a, b in pairwise(v_errors)]
    print(f"feedback: s {s_errors} orders {s_rates}; V {v_errors} orders {v_rates}")
    assert all(r == pytest.approx(2.0, abs=0.15) for r in s_rates + v_rates)
