"""Method of manufactured solutions for the coefficient-form PDE (CLAUDE.md rule 6, ADR 0026 V1).

Space: the forms come from the formulation, with the coefficients written in
the model file (constants, expressions in space and in the field, a full
diffusion matrix); the test adds, in UFL, the source and the boundary flux that
make ``u_m`` exact, built from the **strong** operator

    R(u) = div(-c grad u - alpha u + gamma) + beta . grad u + a u - f

(cylindrical divergence on axisymmetric models), not from the weak form, so a
sign or a missing term in the translation is caught. Every case is solved by
Newton's method on ``a(u, v) - L(v) + N(u; v)``, so the nonlinear terms are
covered. Expected L2 rates p + 1.

Time: the backend's time integration with the formulation's mass and a
manufactured source in ``t``: backward Euler -> 1, Crank-Nicolson -> 2.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import SolverSettings, Stationary, Transient
from omphys.infrastructure.fenicsx import FenicsxContext, integrate
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import validate
from omphys_pde.infrastructure.fenicsx import PdeFenicsxFormulation

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: mms
geometry:
  space: {space}
  regions: [body]
  boundaries: [fixed, fed]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{fixed: {fixed}, fed: xmax}}
mesh: {{max_size: {max_size} m}}
materials: {{}}
physics:
  eq:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: 1
      source_unit: 1/m^2
      coefficients:
{coefficients}
    boundary_conditions:
      - {{type: dirichlet, boundaries: fixed, u: 0}}
      - {{type: flux, boundaries: fed, {flux}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

INDENT = " " * 8


def _linear_2d(x: Any, u: Any) -> dict[str, Any]:
    import ufl

    return {
        "c": ufl.as_matrix([[2.0, 0.5], [0.3, 1.0]]),
        "alpha": ufl.as_vector([0.5, -0.3]),
        "beta": ufl.as_vector([1 + x[0], 0.5]),
        "a": 2.0,
        "gamma": ufl.as_vector([x[1], 0.0]),
        "f": 1.0,
        "g": 0.5,
        "q": 1.0,
    }


def _nonlinear_2d(x: Any, u: Any) -> dict[str, Any]:
    return {"c": 1 + u**2, "a": 2.0 + u, "f": 0.0, "g": 0.5, "q": 1 + u**2}


def _gradient_2d(x: Any, u: Any) -> dict[str, Any]:
    import ufl

    grad = ufl.grad(u)  # unequal weights: a swapped diff(u, x) / diff(u, y) would show
    c = 1 + 0.5 * grad[0] ** 2 + 0.1 * grad[1] ** 2
    return {"c": c, "a": 1.0, "f": 0.0, "g": 0.5, "q": 1.0}


def _linear_3d(x: Any, u: Any) -> dict[str, Any]:
    import ufl

    return {
        "c": ufl.diag(ufl.as_vector([2.0, 1.0, 1.5])),
        "beta": ufl.as_vector([1.0, 0.5, -0.25]),
        "a": 2.0,
        "f": 1.0,
        "g": 0.0,
        "q": 1.0,
    }


def _axisymmetric(x: Any, u: Any) -> dict[str, Any]:
    import ufl

    return {
        "c": 2.0,
        "alpha": ufl.as_vector([0.0, 0.5]),
        "beta": ufl.as_vector([x[0], 1.0]),
        "a": 2.0,
        "gamma": ufl.as_vector([x[0], 0.0]),
        "f": 1.0,
        "g": 0.5,
        "q": 1.0,
    }


CASES: dict[str, tuple[str, str, str, str, str, str, Callable[..., dict[str, Any]]]] = {
    # space, primitive, size, fixed sides, coefficients (YAML), flux condition, UFL coefficients
    "linear_2d": (
        "2d",
        "rectangle",
        "[1 m, 1 m]",
        "[xmin, ymin, ymax]",
        "diffusion: [[2, 0.5], [0.3, 1]]\n"
        "conservative_convection: [0.5 1/m, -0.3 1/m]\n"
        'convection: [{expression: "1[1/m] + x*1[1/m^2]"}, 0.5 1/m]\n'
        "absorption: 2 1/m^2\n"
        'conservative_source: [{expression: "y*1[1/m^2]"}, 0 1/m]\n'
        "source: 1 1/m^2",
        "flux: 0.5 1/m, absorption: 1 1/m",
        _linear_2d,
    ),
    "nonlinear_2d": (
        "2d",
        "rectangle",
        "[1 m, 1 m]",
        "[xmin, ymin, ymax]",
        'diffusion: {expression: "1 + u^2"}\nabsorption: {expression: "2[1/m^2] + 1[1/m^2]*u"}',
        'flux: 0.5 1/m, absorption: {expression: "1[1/m]*(1 + u^2)"}',
        _nonlinear_2d,
    ),
    "gradient_2d": (
        "2d",
        "rectangle",
        "[1 m, 1 m]",
        "[xmin, ymin, ymax]",
        'diffusion: {expression: "1 + 0.5[m^2]*diff(u, x)^2 + 0.1[m^2]*diff(u, y)^2"}\n'
        "absorption: 1 1/m^2",
        "flux: 0.5 1/m, absorption: 1 1/m",
        _gradient_2d,
    ),
    "linear_3d": (
        "3d",
        "box",
        "[1 m, 1 m, 1 m]",
        "[xmin, ymin, ymax, zmin, zmax]",
        "diffusion: [2, 1, 1.5]\n"
        "convection: [1 1/m, 0.5 1/m, -0.25 1/m]\n"
        "absorption: 2 1/m^2\n"
        "source: 1 1/m^2",
        "absorption: 1 1/m",
        _linear_3d,
    ),
    "axisymmetric": (
        "2d_axisymmetric",
        "rectangle",
        "[1 m, 1 m]",
        "[ymin, ymax]",
        "diffusion: 2\n"
        "conservative_convection: [0 1/m, 0.5 1/m]\n"
        'convection: [{expression: "r*1[1/m^2]"}, 1 1/m]\n'
        "absorption: 2 1/m^2\n"
        'conservative_source: [{expression: "r*1[1/m^2]"}, 0 1/m]\n'
        "source: 1 1/m^2",
        "flux: 0.5 1/m, absorption: 1 1/m",
        _axisymmetric,
    ),
}


def _exact(case: str, x: Any) -> Any:
    """Manufactured solution (dimensionless): zero on ``fixed``."""
    import ufl

    if case == "axisymmetric":  # zero on z = 0, 1; du/dr = 0 on the axis
        return ufl.sin(ufl.pi * x[1]) * (2 + ufl.cos(ufl.pi * x[0] / 2) + x[0] ** 2)
    if case == "linear_3d":
        return ufl.sin(ufl.pi * x[1]) * ufl.sin(ufl.pi * x[2]) * (x[0] + ufl.exp(x[0]) - 1)
    return ufl.sin(ufl.pi * x[1]) * (x[0] + ufl.sin(2 * x[0]))


def _setup(path: Path) -> tuple[Any, Any, Any]:
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    return FenicsxContext(model, mesh, setup, step), setup, step


def _strong(case: str, context: Any, exact: Any) -> tuple[Any, Any]:
    """Return the manufactured source ``R(u_m)`` and the outward flux ``Gamma(u_m) . n``."""
    import ufl

    x = ufl.SpatialCoordinate(context.mesh)
    k = CASES[case][-1](x, exact)
    dim = context.mesh.geometry.dim
    zero = ufl.as_vector([0.0] * dim)
    alpha, gamma, beta = k.get("alpha", zero), k.get("gamma", zero), k.get("beta", zero)
    flux = -k["c"] * ufl.grad(exact) - alpha * exact + gamma
    divergence = ufl.div(flux)
    if context.axisymmetric:
        divergence = divergence + flux[0] / x[0]
    source = divergence + ufl.dot(beta, ufl.grad(exact)) + k["a"] * exact - k["f"]
    n = ufl.FacetNormal(context.mesh)
    return source, ufl.dot(flux, n), k


def _l2_error(path: Path, case: str, degree: int) -> tuple[float, int]:
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.backend import petsc_options
    from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver, newton_options

    context, setup, step = _setup(path)
    assert isinstance(step, Stationary)
    formulation = PdeFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    u = fem.Function(forms.space)
    terms = formulation.nonlinear(context, setup, u)
    assert (terms is not None) == (case in ("nonlinear_2d", "gradient_2d"))

    x = ufl.SpatialCoordinate(context.mesh)
    exact = _exact(case, x)
    source, outward, k = _strong(case, context, exact)
    v = ufl.TestFunction(forms.space)
    # -n . Gamma(u_m) = g + g_extra - q u_m on ``fed``
    extra = -outward + k["q"] * exact - k["g"]
    fed = context.ds([Identifier("fed")])
    residual = ufl.action(forms.a, u) - forms.L - source * v * context.dx() - extra * v * fed
    if terms is not None:
        residual = residual + terms.form

    settings = SolverSettings(relative_tolerance=1e-12, absolute_tolerance=1e-12)
    options = newton_options(settings, petsc_options(settings))
    NewtonSolver(residual, u, forms.bcs, options, f"pde_{path.stem}_").solve()

    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((u - exact) ** 2 * dx))
    error = float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))
    return error, forms.space.dofmap.index_map.size_global


RUNS = [
    ("linear_2d", 1, (8, 16, 32)),
    ("linear_2d", 2, (8, 16, 32)),
    ("linear_2d", 3, (4, 8, 16)),
    ("nonlinear_2d", 1, (8, 16, 32)),
    ("nonlinear_2d", 2, (8, 16, 32)),
    ("gradient_2d", 1, (8, 16, 32)),
    ("gradient_2d", 2, (8, 16, 32)),
    ("linear_3d", 1, (4, 8, 16)),
    ("linear_3d", 2, (3, 6, 12)),
    ("axisymmetric", 1, (8, 16, 32)),
    ("axisymmetric", 2, (8, 16, 32)),
]


@pytest.mark.parametrize(("case", "degree", "divisions"), RUNS)
def test_l2_convergence_rate(
    case: str, degree: int, divisions: tuple[int, ...], write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    space, primitive, size, fixed, coefficients, flux, _ = CASES[case]
    errors, unknowns = [], []
    for n in divisions:
        text = MODEL.format(
            space=space,
            primitive=primitive,
            size=size,
            fixed=fixed,
            max_size=1 / n,
            coefficients="\n".join(INDENT + line for line in coefficients.splitlines()),
            flux=flux,
        )
        error, dofs = _l2_error(write_model(f"mms_{case}_{degree}_{n}", text), case, degree)
        errors.append(error)
        unknowns.append(dofs)
    rate = np.polyfit(np.log(1 / np.array(divisions)), np.log(errors), 1)[0]
    print(f"MMS pde {case} P{degree}: L2 rate {rate:.2f}, errors {errors}, N {unknowns}")
    assert rate == pytest.approx(degree + 1, abs=0.2), (rate, errors, unknowns)


TIME_MODEL = """\
schema_version: 1
name: mms_time
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 0.005 m}}
materials: {{}}
physics:
  eq:
    type: pde
    discretization: {{degree: 2}}
    equation:
      form: coefficient
      field: u
      unit: K
      source_unit: K/s
      coefficients:
        damping: 2
        diffusion: 0.1 m^2/s
        convection: [1 m/s]
        absorption: 0.5 1/s
    boundary_conditions:
      - {{type: dirichlet, boundaries: [left, right], u: 1 K}}
    initial: {{u: 1 K}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: 1 s, step: {dt} s}}, scheme: {scheme}}}
"""


def _time_error(path: Path) -> float:
    """L2 error at the final time of u = 1 + sin(pi x) cos(t), with P2 elements."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    context, setup, step = _setup(path)
    assert isinstance(step, Transient)
    formulation = PdeFenicsxFormulation(2)
    forms = formulation.stationary(context, setup)
    mass = formulation.mass(context, setup, forms.space)

    x, t = ufl.SpatialCoordinate(context.mesh), context.time
    exact = 1 + ufl.sin(ufl.pi * x[0]) * ufl.cos(t)
    rate = -ufl.sin(ufl.pi * x[0]) * ufl.sin(t)
    source = 2 * rate - 0.1 * ufl.div(ufl.grad(exact)) + ufl.grad(exact)[0] + 0.5 * exact
    v = ufl.TestFunction(forms.space)
    forms.L = forms.L + source * v * context.dx()

    state = fem.Function(forms.space)
    context.time.value = 0.0
    state.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    options = {"ksp_type": "preonly", "pc_type": "lu"}
    integrate(context, forms, mass, state, step, options, f"pde_{path.stem}_")
    assert float(context.time.value) == pytest.approx(1.0)

    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 8})
    local = fem.assemble_scalar(fem.form((state - exact) ** 2 * dx))
    return float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))


@pytest.mark.parametrize(
    ("scheme", "steps", "expected"),
    [("backward_euler", (0.1, 0.05, 0.025), 1.0), ("crank_nicolson", (0.05, 0.025, 0.0125), 2.0)],
)
def test_time_convergence_rate(
    scheme: str,
    steps: tuple[float, ...],
    expected: float,
    write_model: Callable[[str, str], Path],
) -> None:
    import numpy as np

    errors = [
        _time_error(write_model(f"mms_{scheme}_{i}", TIME_MODEL.format(dt=dt, scheme=scheme)))
        for i, dt in enumerate(steps)
    ]
    rate = np.polyfit(np.log(steps), np.log(errors), 1)[0]
    print(f"MMS pde time {scheme}: rate {rate:.2f}, errors {errors}")
    assert rate == pytest.approx(expected, abs=0.15), (rate, errors)
