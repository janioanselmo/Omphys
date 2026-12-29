"""Method of manufactured solutions for laminar flow (CLAUDE.md, rule 6; ADR 0033).

The blocks come from the formulation itself; the test adds the manufactured body force,
the traction sigma n on one boundary and the exact velocity on the others, in UFL.
Expected rates of Taylor-Hood Pk-P(k-1): velocity k + 1 in L2 and k in H1, pressure k in
L2. The manufactured velocities are free of divergence.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import Stationary
from omphys.infrastructure.fenicsx.backend import petsc_options
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.fields import solve_forms
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import validate
from omphys_flow.infrastructure.fenicsx import FLOW_FENICSX

pytestmark = pytest.mark.integration

RHO, MU = 20.0, 0.7  # kg/m^3, Pa s

MODEL = """\
schema_version: 1
name: mms
geometry:
  space: {space}
  regions: [fluid]
  boundaries: [fixed, fed]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{fixed: {fixed}, fed: xmax}}
mesh: {{max_size: {max_size} m}}
materials:
  m: {{regions: fluid, properties: {{density: {rho} kg/m^3, dynamic_viscosity: {mu} Pa*s}}}}
physics:
  flow:
    type: laminar_flow
    discretization: {{degree: {degree}}}
    options: {{inertia: "{inertia}"}}
    boundary_conditions:
      - {{type: wall, boundaries: fixed}}
studies:
  main: {{steps: [{{type: stationary, solver: {{linear_solver: {solver}}}}}]}}
"""

SPACES = {  # space, primitive, size, sides with the velocity given
    "plane": ("2d", "rectangle", "[1 m, 1 m]", "[xmin, ymin, ymax]"),
    "3d": ("3d", "box", "[1 m, 1 m, 1 m]", "[xmin, ymin, ymax, zmin, zmax]"),
    "axisymmetric": ("2d_axisymmetric", "rectangle", "[1 m, 1 m]", "[ymin, ymax]"),
}


def _exact(case: str, x: Any) -> tuple[Any, Any]:
    """Manufactured velocity (m/s, no divergence) and pressure (Pa)."""
    import ufl

    if case == "axisymmetric":  # (r^2 (1 + r^2) cos z)' / r + d(u_z)/dz = 0
        r, z = x[0], x[1]
        u = ufl.as_vector([r * (1 + r**2) * ufl.cos(z), -(2 + 4 * r**2) * ufl.sin(z)])
        return u / 4, ufl.cos(ufl.pi * r) * ufl.sin(z) + z
    if case == "3d":  # each component independent of its own coordinate
        u = ufl.as_vector(
            [
                x[1] * x[2] + ufl.sin(ufl.pi * x[1]),
                x[0] ** 2 + ufl.cos(ufl.pi * x[2]),
                ufl.sin(ufl.pi * x[0]) * x[1],
            ]
        )
        return u, ufl.sin(ufl.pi * x[0]) * x[1] + ufl.cos(ufl.pi * x[2])
    u = ufl.as_vector(
        [
            ufl.sin(ufl.pi * x[0]) * ufl.cos(ufl.pi * x[1]) + x[1] ** 2,
            -ufl.cos(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + x[0],
        ]
    )
    return u, ufl.cos(ufl.pi * x[0]) * ufl.sin(x[1]) + x[0]


def _errors(path: Path, case: str) -> tuple[list[float], int]:
    """Solve on the mesh of ``path``; return velocity L2, H1, pressure L2 errors and unknowns."""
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
    forms = FLOW_FENICSX.fields(context, setup)
    V = forms.spaces[0]  # noqa: N806
    assert forms.constant is None  # the side "fed" is open

    x = ufl.SpatialCoordinate(context.mesh)
    u, p = _exact(case, x)
    n = ufl.FacetNormal(context.mesh)
    strain = FLOW_FENICSX.strain(context, u)
    sigma = 2 * MU * strain - p * ufl.Identity(strain.ufl_shape[0])
    if case == "axisymmetric":
        r = x[0]
        div = ufl.as_vector(
            [
                sigma[0, 0].dx(0) + sigma[0, 1].dx(1) + (sigma[0, 0] - sigma[2, 2]) / r,
                sigma[1, 0].dx(0) + sigma[1, 1].dx(1) + sigma[1, 0] / r,
            ]
        )
        sigma = ufl.as_matrix([[sigma[0, 0], sigma[0, 1]], [sigma[1, 0], sigma[1, 1]]])
    else:
        div = ufl.div(sigma)
    force = -div
    if setup.option("inertia") == "true":
        force += RHO * ufl.dot(ufl.grad(u), u)
    [v] = forms.L[0].arguments()
    forms.L[0] += ufl.dot(force, v) * context.dx()
    forms.L[0] += ufl.dot(sigma * n, v) * context.ds([Identifier("fed")])
    exact = fem.Function(V)
    exact.interpolate(fem.Expression(u, V.element.interpolation_points))
    given = fem.dirichletbc(exact, context.boundary_dofs(V, [Identifier("fixed")]))
    # after the condition u_r = 0 on the axis, which the exact velocity satisfies
    forms.bcs = [*forms.bcs, given]

    (uh, ph), _, _ = solve_forms(
        context, forms, step.solver, petsc_options(step.solver), f"mms_{path.stem}_"
    )
    weight = x[0] if context.axisymmetric else 1
    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 2 * context.degree + 4})
    squares = [
        ufl.inner(uh - u, uh - u),
        ufl.inner(ufl.grad(uh - u), ufl.grad(uh - u)),
        (ph - p) ** 2,
    ]
    comm = context.mesh.comm
    errors = [
        float(np.sqrt(comm.allreduce(fem.assemble_scalar(fem.form(s * weight * dx)), op=MPI.SUM)))
        for s in squares
    ]
    unknowns = sum(W.dofmap.index_map.size_global * W.dofmap.index_map_bs for W in forms.spaces)
    return errors, unknowns


@pytest.mark.parametrize(
    ("case", "inertia", "degree", "divisions", "solver"),
    [
        ("plane", "false", 2, (6, 12, 24), "direct"),
        ("plane", "true", 2, (6, 12, 24), "direct"),
        ("plane", "true", 3, (4, 8, 16), "direct"),
        ("axisymmetric", "true", 2, (6, 12, 24), "direct"),
        ("axisymmetric", "true", 3, (8, 16, 24), "direct"),
        ("3d", "true", 2, (3, 5, 7), "direct"),
        ("3d", "true", 2, (3, 5, 7), "iterative"),  # ADR 0077
    ],
)
def test_convergence_rates(
    case: str,
    inertia: str,
    degree: int,
    divisions: tuple[int, ...],
    solver: str,
    write_model: Callable[[str, str], Path],
) -> None:
    import numpy as np

    space, primitive, size, fixed = SPACES[case]
    errors, unknowns = [], []
    for n in divisions:
        text = MODEL.format(
            space=space,
            primitive=primitive,
            size=size,
            fixed=fixed,
            max_size=1 / n,
            rho=RHO,
            mu=MU,
            degree=degree,
            inertia=inertia,
            solver=solver,
        )
        found, dofs = _errors(write_model(f"{case}_{inertia}_{degree}_{n}_{solver}", text), case)
        errors.append(found)
        unknowns.append(dofs)
    h = np.log(1 / np.array(divisions))
    rates = np.polyfit(h, np.log(np.array(errors)), 1)[0]
    print(
        f"MMS flow {solver} {case} inertia {inertia} P{degree}-P{degree - 1}: rates velocity L2 "
        f"{rates[0]:.2f}, H1 {rates[1]:.2f}, pressure L2 {rates[2]:.2f}; N {unknowns}; {errors}"
    )
    margin = 0.35 if case == "3d" else 0.25
    # Never slower than the theory; the pressure of a smooth solution may converge faster.
    assert rates[0] == pytest.approx(degree + 1, abs=margin)
    assert rates[1] == pytest.approx(degree, abs=margin)
    assert degree - margin <= rates[2] <= degree + 1
