"""Fixed temperatures and initial values that vary (ADR 0015, phase 3): verification.

All data come from model files:

- MMS in space with the temperature fixed to an expression in x and y on two
  sides: L2 rates P1 -> 2, P2 -> 3, on the linear and the Newton paths.
- MMS in time with the temperature fixed to an expression in x and t at both
  ends: backward Euler -> 1, Crank-Nicolson -> 2 (with its start-up
  half-steps), on the linear and the Newton paths.
- Decay of an initial profile sin(pi x / L) between faces held at 300 K, against
  exp(-alpha (pi/L)^2 t).
- A stationary step after a transient one takes the fixed temperature at the
  end of that step.
- The ``ramped_wall`` example against its series solution.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.study import SolverSettings, Stationary, Transient
from omphys.infrastructure.fenicsx import FenicsxContext, integrate
from omphys.infrastructure.fenicsx.backend import _solve_linear, petsc_options
from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver, newton_options
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

pytestmark = pytest.mark.integration

EXAMPLES = Path(__file__).parents[4] / "examples" / "thermal"
LU = {"ksp_type": "preonly", "pc_type": "lu"}
TIGHT = SolverSettings(relative_tolerance=1e-12, absolute_tolerance=1e-10)
# A term that vanishes at the exact solution but depends on the temperature: it moves the
# problem onto the Newton path without changing the solution.
ON_FIELD = " + 1[W/(m^3*K)] * ({exact} - temperature)"


def _context(path: Path) -> FenicsxContext:
    """Validate a model, mesh it and return the context of its first physics and step."""
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    return FenicsxContext(model, mesh, model.physics[0], model.studies[0].steps[0])


def _l2_error(context: FenicsxContext, uh: Any, exact: Any, degree: int) -> float:
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((uh - exact) ** 2 * dx))
    return float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))


# -- MMS in space ---------------------------------------------------------------------------
# T = 300 + 50 sin(pi x) sin(pi y) + 30 x^2 on the unit square, k = 2: fixed on the left and
# bottom sides, convection (h = 10) on the right and top ones.

SX, SY, CX, CY = ("sin(pi*x/1[m])", "sin(pi*y/1[m])", "cos(pi*x/1[m])", "cos(pi*y/1[m])")
EXACT = f"300[K] + 50[K]*{SX}*{SY} + 30[K]*(x/1[m])^2"
DT_DX = f"(50[K/m]*pi*{CX}*{SY} + 60[K/m^2]*x)"
DT_DY = f"50[K/m]*pi*{SX}*{CY}"
SOURCE = f"2[W/(m*K)] * (100[K/m^2]*pi^2*{SX}*{SY} - 60[K/m^2])"

SPACE_MMS = f"""\
schema_version: 1
name: mms_dirichlet_space
geometry:
  space: 2d
  regions: [square]
  boundaries: [left, bottom, right, top]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{{{left: xmin, bottom: ymin, right: xmax, top: ymax}}}}
mesh: {{{{max_size: {{max_size}} m}}}}
materials:
  m: {{{{regions: square, properties: {{{{thermal_conductivity: 2 W/(m*K)}}}}}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - type: temperature
        boundaries: [left, bottom]
        temperature: {{{{expression: "{EXACT}"}}}}
      - type: convection
        boundaries: right
        heat_transfer_coefficient: 10 W/(m^2*K)
        external_temperature: {{{{expression: "{EXACT} + 0.2[m] * {DT_DX}"}}}}
      - type: convection
        boundaries: top
        heat_transfer_coefficient: 10 W/(m^2*K)
        external_temperature: {{{{expression: "{EXACT} + 0.2[m] * {DT_DY}"}}}}
    sources:
      - type: heat_source
        regions: square
        power_density: {{{{expression: "{{source}}"}}}}
studies:
  main: {{{{steps: [{{{{type: stationary}}}}]}}}}
"""


def _solve_stationary(
    context: FenicsxContext, formulation: HeatFenicsxFormulation, prefix: str
) -> tuple[Any, int]:
    """Solve a stationary step as the backend does; return the solution and Newton iterations."""
    import ufl
    from dolfinx import fem

    forms = formulation.stationary(context, context.setup)
    u = fem.Function(forms.space)
    terms = formulation.nonlinear(context, context.setup, u)
    if terms is None:
        return _solve_linear(forms, LU, prefix), 0
    u.x.array[:] = terms.guess
    for bc in forms.bcs:
        bc.set(u.x.array)
    residual = ufl.action(forms.a, u) - forms.L + terms.form
    options = newton_options(TIGHT, petsc_options(TIGHT))
    return u, NewtonSolver(residual, u, forms.bcs, options, prefix).solve()


def _space_error(path: Path, degree: int) -> tuple[float, int, int]:
    import ufl

    context = _context(path)
    assert isinstance(context.step, Stationary)
    uh, iterations = _solve_stationary(context, HeatFenicsxFormulation(degree), path.stem)
    x = ufl.SpatialCoordinate(context.mesh)
    exact = 300 + 50 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + 30 * x[0] ** 2
    error = _l2_error(context, uh, exact, degree)
    return error, uh.function_space.dofmap.index_map.size_global, iterations


@pytest.mark.parametrize("path", ["linear", "newton"])
@pytest.mark.parametrize(("degree", "expected"), [(1, 2.0), (2, 3.0)])
def test_space_convergence_rate_with_a_fixed_temperature_in_space(
    degree: int, expected: float, path: str, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    source = SOURCE + (ON_FIELD.format(exact=EXACT) if path == "newton" else "")
    errors, unknowns = [], []
    for divisions in (12, 24, 48):
        text = SPACE_MMS.format(max_size=1 / divisions, source=source)
        name = f"mms_dx_{path}_{degree}_{divisions}"
        error, dofs, iterations = _space_error(write_model(name, text), degree)
        assert (iterations > 0) == (path == "newton")
        errors.append(error)
        unknowns.append(dofs)
    rate = -2 * np.polyfit(np.log(unknowns), np.log(errors), 1)[0]
    print(f"Dirichlet space MMS P{degree} ({path}): rate {rate:.3f}, errors {errors}")
    assert rate == pytest.approx(expected, abs=0.2), (rate, errors, unknowns)


# -- MMS in time ----------------------------------------------------------------------------
# u = 300 + sin(t) (50 sin(pi x) + 20 x + 30) on a 1 m bar, rho c_p = k = 1; u is fixed at
# both ends by the same expression in x and t (300 + 30 sin t and 300 + 50 sin t).

EXACT_T = "300[K] + sin(t/1[s]) * (50[K]*sin(pi*x/1[m]) + 20[K]*x/1[m] + 30[K])"
SOURCE_T = (
    "1[J/(m^3*K)] * cos(t/1[s]) / 1[s] * (50[K]*sin(pi*x/1[m]) + 20[K]*x/1[m] + 30[K])"
    " + 1[W/(m*K)] * 50[K/m^2] * pi^2 * sin(pi*x/1[m]) * sin(t/1[s])"
)
TIME_MMS = f"""\
schema_version: 1
name: mms_dirichlet_time
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {{{{primitive: interval, size: [1 m], sides: {{{{left: xmin, right: xmax}}}}}}}}
mesh: {{{{max_size: 0.005 m}}}}
materials:
  m:
    regions: bar
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - type: temperature
        boundaries: [left, right]
        temperature: {{{{expression: "{EXACT_T}"}}}}
    sources:
      - {{{{type: heat_source, regions: bar, power_density: {{{{expression: "{{source}}"}}}}}}}}
    initial: {{{{temperature: 300 K}}}}
studies:
  main:
    steps:
      - {{{{type: transient, span: {{{{end: 1 s, step: {{dt}} s}}}}, scheme: {{scheme}}}}}}
"""


def _time_error(path: Path) -> tuple[float, int]:
    """L2 error at t = 1 s with P2 elements, and the Newton iterations."""
    import ufl
    from dolfinx import fem

    context = _context(path)
    step = context.step
    assert isinstance(step, Transient)
    formulation = HeatFenicsxFormulation(2)
    forms = formulation.stationary(context, context.setup)
    assert context.time_dependent_conditions
    mass = formulation.mass(context, context.setup, forms.space)
    unknown = fem.Function(forms.space)
    terms = formulation.nonlinear(context, context.setup, unknown)
    state = fem.Function(forms.space)
    state.x.array[:] = 300.0
    iterations = integrate(
        context, forms, mass, state, step, LU, f"mms_{path.stem}_", None, terms, unknown
    )
    x, t = ufl.SpatialCoordinate(context.mesh), context.time
    exact = 300 + ufl.sin(t) * (50 * ufl.sin(ufl.pi * x[0]) + 20 * x[0] + 30)
    return _l2_error(context, state, exact, 2), iterations


@pytest.mark.parametrize("path", ["linear", "newton"])
@pytest.mark.parametrize(
    ("scheme", "steps", "expected"),
    [
        ("backward_euler", (0.1, 0.05, 0.025), 1.0),
        ("crank_nicolson", (0.1, 0.05, 0.025), 2.0),
    ],
)
def test_time_convergence_rate_with_a_fixed_temperature_in_time(
    path: str,
    scheme: str,
    steps: tuple[float, ...],
    expected: float,
    write_model: Callable[[str, str], Path],
) -> None:
    import numpy as np

    source = SOURCE_T + (ON_FIELD.format(exact=EXACT_T) if path == "newton" else "")
    errors = []
    for i, dt in enumerate(steps):
        text = TIME_MMS.format(dt=dt, scheme=scheme, source=source)
        error, iterations = _time_error(write_model(f"mms_dt_{path}_{scheme}_{i}", text))
        assert (iterations > 0) == (path == "newton")
        errors.append(error)
    rate = np.polyfit(np.log(steps), np.log(errors), 1)[0]
    print(f"Dirichlet time MMS {scheme} ({path}): rate {rate:.3f}, errors {errors}")
    assert rate == pytest.approx(expected, abs=0.15), (rate, errors)


# -- Initial profile ------------------------------------------------------------------------

SLAB = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [slab]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 cm], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 0.1 mm}}
materials:
  m:
    regions: slab
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
{conditions}
    initial: {{temperature: {initial}}}
studies:
  main:
    steps:
{steps}
"""


def test_initial_sine_profile_decays_exponentially(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = SLAB.format(
        name="sine_decay",
        conditions="      - {type: temperature, boundaries: [left, right], temperature: 300 K}",
        initial='{expression: "300[K] + 100[K]*sin(pi*x/1[cm])"}',
        steps=(
            "      - {type: transient, span: {end: 10 s, step: 0.05 s}, "
            "scheme: crank_nicolson, output_every: 200}"
        ),
    )
    report = run(write_model("sine_decay", text), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    [field] = report.result.fields
    alpha, length = 1e-6, 0.01  # m^2/s, m
    centre = 300 + 100 * math.exp(-alpha * (math.pi / length) ** 2 * 10.0)
    print(f"sine decay: centre {field.maximum!r} K, exact {centre!r} K")
    assert field.minimum == pytest.approx(300.0, abs=1e-9)
    assert field.maximum == pytest.approx(centre, abs=1e-2)
    # Heat leaves through both faces: -k dT/dx at the faces, 100 pi / L e^(...) each. With
    # Crank-Nicolson the flow is the mean over the last step (t = 9.975 s), 0.25 % higher.
    flows = {q.boundary: q.value for q in report.result.boundary_quantities}
    expected = 1.0 * (centre - 300) * math.pi / length
    assert flows["left"] == pytest.approx(expected, rel=1e-2)
    assert flows["right"] == pytest.approx(expected, rel=1e-2)


def test_stationary_step_takes_the_fixed_temperature_at_the_end_of_the_previous_step(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = SLAB.format(
        name="ramp_then_hold",
        conditions=(
            "      - type: temperature\n"
            "        boundaries: left\n"
            '        temperature: {expression: "300[K] + 1[K/s]*t"}'
        ),
        initial="300 K",
        steps=(
            "      - {type: transient, span: {end: 30 s, step: 1 s}, scheme: crank_nicolson}\n"
            "      - {type: stationary}"
        ),
    )
    report = run(write_model("ramp_then_hold", text), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    transient, stationary = report.result.fields
    assert transient.maximum == pytest.approx(330.0, rel=1e-12)  # the face at t = 30 s
    assert transient.minimum < 330.0 - 1.0  # the insulated face lags behind
    assert stationary.minimum == pytest.approx(330.0, rel=1e-12)
    assert stationary.maximum == pytest.approx(330.0, rel=1e-12)


def test_field_dependent_fixed_temperature_is_refused(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    from omphys.application.ports.simulation import SimulationError

    text = SLAB.format(
        name="fixed_in_field",
        conditions="      - {type: temperature, boundaries: left, temperature: 300 K}",
        initial="300 K",
        steps="      - {type: stationary}",
    )
    context = _context(write_model("fixed_in_field", text))
    from dolfinx import fem

    from omphys.domain.expressions import Expression
    from omphys.domain.shared import Identifier

    space = fem.functionspace(context.mesh, ("Lagrange", 1))
    with pytest.raises(SimulationError, match="essential condition reads temperature"):
        context.dirichlet(space, [Identifier("left")], Expression.parse("temperature"))


# -- The ramped_wall example ----------------------------------------------------------------


def test_ramped_wall_example_matches_the_series_solution(shared_dir: Path) -> None:
    length, alpha, beta, t0, end = 0.02, 15.0 / (8000 * 500), 5 / 60, 293.15, 600.0
    series = sum(
        2 * beta / (alpha * length * lam**3) * (-1) ** (n + 1) * math.exp(-alpha * lam**2 * end)
        for n in range(1, 200)
        for lam in [(2 * n - 1) * math.pi / (2 * length)]
    )
    back = t0 + beta * end - beta * length**2 / (2 * alpha) + series
    report = run(EXAMPLES / "ramped_wall" / "model.yaml", shared_dir / "ramp")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    [field] = report.result.fields
    print(f"ramped_wall: back face {field.minimum!r} K, exact {back!r} K")
    assert field.time == pytest.approx(end)
    assert field.maximum == pytest.approx(t0 + beta * end, rel=1e-12)
    assert field.minimum == pytest.approx(back, abs=1e-3)
