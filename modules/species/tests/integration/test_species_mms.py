"""Method of manufactured solutions for species transport (CLAUDE.md, rule 6).

Space: the forms come from the formulation (diffusion, advection by a velocity
given as an expression, with a nonzero divergence, and a first-order reaction,
all from the model file); the test adds the manufactured production, tested
with ``v`` plus the SUPG perturbation when SUPG is on (so the method stays
consistent), the inward molar flux on one boundary and the Dirichlet data, in
UFL. Expected L2 rates p + 1: P1 -> 2, P2 -> 3, in plane 2D, 3D and
2d_axisymmetric, with SUPG (on by default: no ``streamline_stabilization``) and
without it (``streamline_stabilization: 0``); the cell Péclet numbers are moderate.

Time: the backend's time integration (``integrate``) with the formulation's
forms and mass (with the SUPG term when on) and a manufactured production that
depends on ``FenicsxContext.time``, again with SUPG by default and without it.
Expected rates: backward Euler -> 1, Crank-Nicolson -> 2.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import Stationary, Transient
from omphys.infrastructure.fenicsx import FenicsxContext, integrate
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import validate
from omphys_species.infrastructure.fenicsx import SpeciesFenicsxFormulation

pytestmark = pytest.mark.integration

D = 0.2  # m^2/s
K = 2.0  # 1/s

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
materials:
  m: {{regions: body, properties: {{diffusivity: 0.2 m^2/s}}}}
physics:
  species:
    type: species_transport
    boundary_conditions:
      - {{type: concentration, boundaries: fixed, concentration: 0 mol/m^3}}
      - {{type: molar_flux, boundaries: fed, molar_flux: 0 mol/(m^2*s)}}
    sources:
      - {{type: advection, {velocity}{supg}}}
      - {{type: reaction, rate_constant: 2 1/s}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _stabilization(supg: str) -> str:
    """The ``streamline_stabilization`` entry of the advection source: SUPG off, or by default."""
    return ", streamline_stabilization: 0" if supg == "off" else ""


CASES = {  # primitive, size, sides held fixed, velocity, mesh divisions
    "2d": (
        "rectangle",
        "[1 m, 1 m]",
        "[xmin, ymin, ymax]",
        'velocity_x: {expression: "1[m/s] + 0.5[1/s]*x"}, velocity_y: 0.5 m/s',
        (12, 24, 48),
    ),
    "3d": (
        "box",
        "[1 m, 1 m, 1 m]",
        "[xmin, ymin, ymax, zmin, zmax]",
        "velocity_x: 1 m/s, velocity_y: 0.5 m/s, velocity_z: -0.25 m/s",
        (4, 8, 16),
    ),
    "2d_axisymmetric": (
        "rectangle",
        "[1 m, 1 m]",
        "[ymin, ymax]",
        'velocity_r: {expression: "0.5[1/s]*r"}, velocity_z: 1 m/s',
        (12, 24, 48),
    ),
}


def _exact(space: str, x: Any) -> Any:
    """Manufactured concentration, in mol/m^3."""
    import ufl

    if space == "2d_axisymmetric":  # zero on z = 0 and 1, dc/dr = 0 on the axis
        r, z = x[0], x[1]
        return ufl.sin(ufl.pi * z) * (5 * ufl.cos(ufl.pi * r / 2) + 3 * r**2)
    if space == "3d":
        return 2 + ufl.sin(ufl.pi * x[0]) * ufl.cos(x[1]) * ufl.exp(x[2]) + x[0] ** 2
    return 2 + 5 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + 3 * x[0] ** 2


def _velocity(space: str, x: Any) -> Any:
    """The velocity of :data:`CASES`, in m/s."""
    import ufl

    if space == "2d_axisymmetric":
        return ufl.as_vector([0.5 * x[0], 1.0])
    if space == "3d":
        return ufl.as_vector([1.0, 0.5, -0.25])
    return ufl.as_vector([1 + 0.5 * x[0], 0.5])


def _setup(path: Path) -> tuple[Any, Any, Any]:
    """Validate, mesh and build the context of a model file."""
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    return FenicsxContext(model, mesh, setup, step), setup, step


def _l2_error(path: Path, space: str, degree: int) -> tuple[float, int]:
    """Solve on the mesh of ``path``; return the L2 error and the number of unknowns."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import LinearProblem
    from mpi4py import MPI

    context, setup, step = _setup(path)
    assert isinstance(step, Stationary)
    formulation = SpeciesFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    assert formulation.nonlinear(context, setup, fem.Function(forms.space)) is None

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    exact, u = _exact(space, x), _velocity(space, x)
    grad = ufl.grad(exact)
    divergence = ufl.div(u)
    production = ufl.dot(u, grad) - ufl.div(D * grad) + K * exact
    if context.axisymmetric:  # cylindrical divergences of D grad(c) and u
        production = production - D * grad[0] / x[0]
        divergence = divergence + u[0] / x[0]
    production = production + divergence * exact
    v = ufl.TestFunction(forms.space)
    test = formulation.streamline_test(context, setup, v)
    weight = v if test is None else v + test
    inward = ufl.dot(D * grad - u * exact, ufl.FacetNormal(domain))  # -N . n
    rhs = forms.L + production * weight * context.dx()
    rhs = rhs + inward * v * context.ds([Identifier("fed")])

    boundary = fem.Function(forms.space)
    boundary.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    dofs = context.boundary_dofs(forms.space, [Identifier("fixed")])
    problem = LinearProblem(
        forms.a,
        rhs,
        bcs=[fem.dirichletbc(boundary, dofs)],
        petsc_options={"ksp_type": "preonly", "pc_type": "lu"},
        petsc_options_prefix=f"mms_species_{space}_p{degree}_",
    )
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution

    r = x[0] if context.axisymmetric else 1
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((uh - exact) ** 2 * r * dx))
    error = float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))
    return error, forms.space.dofmap.index_map.size_global


@pytest.mark.parametrize("supg", ["off", "default"])
@pytest.mark.parametrize(
    ("space", "degree"),
    [
        ("2d", 1),
        ("2d", 2),
        ("3d", 1),
        ("3d", 2),
        ("2d_axisymmetric", 1),
        ("2d_axisymmetric", 2),
    ],
)
def test_l2_convergence_rate(
    space: str, degree: int, supg: str, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    primitive, size, fixed, velocity, divisions = CASES[space]
    errors, unknowns = [], []
    for n in divisions:
        text = MODEL.format(
            space=space,
            primitive=primitive,
            size=size,
            fixed=fixed,
            max_size=1 / n,
            velocity=velocity,
            supg=_stabilization(supg),
        )
        path = write_model(f"mms_{space}_{degree}_{supg}_{n}", text)
        error, dofs = _l2_error(path, space, degree)
        errors.append(error)
        unknowns.append(dofs)
    rate = np.polyfit(np.log(1 / np.array(divisions)), np.log(errors), 1)[0]
    print(
        f"MMS species {space} P{degree} SUPG {supg}: L2 rate {rate:.2f}, "
        f"errors {errors}, N {unknowns}"
    )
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
materials:
  m: {{regions: bar, properties: {{diffusivity: {diffusivity} m^2/s}}}}
physics:
  species:
    type: species_transport
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: concentration, boundaries: [left, right], concentration: 1 mol/m^3}}
    sources:
      - {{type: advection, velocity_x: 1 m/s{supg}}}
      - {{type: reaction, rate_constant: 0.5 1/s}}
    initial: {{concentration: 1 mol/m^3}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: 1 s, step: {dt} s}}, scheme: {scheme}}}
"""
TIME_D = 0.002  # m^2/s: cell Péclet number 1.25 on the P2 mesh, so SUPG acts


def _time_error(path: Path) -> float:
    """L2 error at the final time of c = 1 + sin(pi x) cos(t), with P2 elements."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    context, setup, step = _setup(path)
    assert isinstance(step, Transient)
    formulation = SpeciesFenicsxFormulation(2)
    forms = formulation.stationary(context, setup)
    mass = formulation.mass(context, setup, forms.space)

    x, t = ufl.SpatialCoordinate(context.mesh), context.time
    exact = 1 + ufl.sin(ufl.pi * x[0]) * ufl.cos(t)
    rate = -ufl.sin(ufl.pi * x[0]) * ufl.sin(t)
    production = rate + ufl.grad(exact)[0] - TIME_D * ufl.div(ufl.grad(exact)) + 0.5 * exact
    v = ufl.TestFunction(forms.space)
    test = formulation.streamline_test(context, setup, v)
    weight = v if test is None else v + test
    forms.L = forms.L + production * weight * context.dx()

    state = fem.Function(forms.space)
    context.time.value = 0.0
    state.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    options = {"ksp_type": "preonly", "pc_type": "lu"}
    integrate(context, forms, mass, state, step, options, f"mms_{path.stem}_")
    assert float(context.time.value) == pytest.approx(1.0)

    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 8})
    local = fem.assemble_scalar(fem.form((state - exact) ** 2 * dx))
    return float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))


@pytest.mark.parametrize("supg", ["off", "default"])
@pytest.mark.parametrize(
    ("scheme", "steps", "expected"),
    [("backward_euler", (0.1, 0.05, 0.025), 1.0), ("crank_nicolson", (0.05, 0.025, 0.0125), 2.0)],
)
def test_time_convergence_rate(
    scheme: str,
    steps: tuple[float, ...],
    expected: float,
    supg: str,
    write_model: Callable[[str, str], Path],
) -> None:
    import numpy as np

    errors = [
        _time_error(
            write_model(
                f"mms_{scheme}_{supg}_{i}",
                TIME_MODEL.format(
                    dt=dt, scheme=scheme, supg=_stabilization(supg), diffusivity=TIME_D
                ),
            )
        )
        for i, dt in enumerate(steps)
    ]
    rate = np.polyfit(np.log(steps), np.log(errors), 1)[0]
    print(f"MMS species time {scheme} SUPG {supg}: rate {rate:.2f}, errors {errors}")
    assert rate == pytest.approx(expected, abs=0.15), (rate, errors)
