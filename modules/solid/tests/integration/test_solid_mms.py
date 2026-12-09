"""Method of manufactured solutions for linear elasticity (CLAUDE.md, rule 6).

The forms come from the formulation itself; the test adds the manufactured body
force, the traction sigma(u) n on one boundary and the Dirichlet data in UFL.
Expected L2 rates p + 1: P1 -> 2, P2 -> 3, in plane strain, plane stress, 3D and
2d_axisymmetric (divergence in cylindrical coordinates, with the hoop stress).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import Stationary
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import validate
from omphys_solid.infrastructure.fenicsx import SolidFenicsxFormulation

pytestmark = pytest.mark.integration

E, NU = 10.0, 0.3  # Pa, dimensionless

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
  m: {{regions: body, properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}}}}}
physics:
  solid:
    type: {physics}
    boundary_conditions:
      - {{type: fixed, boundaries: fixed}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

CASES = {  # space, physics, primitive, size, sides held fixed, mesh divisions
    "plane_strain": ("2d", "solid_mechanics", "rectangle", "[1 m, 1 m]",
                     "[xmin, ymin, ymax]", (8, 16, 32)),
    "plane_stress": ("2d", "solid_mechanics_plane_stress", "rectangle", "[1 m, 1 m]",
                     "[xmin, ymin, ymax]", (8, 16, 32)),
    "3d": ("3d", "solid_mechanics", "box", "[1 m, 1 m, 1 m]",
           "[xmin, ymin, ymax, zmin, zmax]", (4, 8, 16)),
    "axisymmetric": ("2d_axisymmetric", "solid_mechanics", "rectangle", "[1 m, 1 m]",
                     "[xmin, ymin, ymax]", (8, 16, 32)),
}  # fmt: skip


def _exact(case: str, x: Any) -> Any:
    """Manufactured displacement, in m."""
    import ufl

    if case == "axisymmetric":  # u_r = r g(r, z): smooth hoop strain u_r / r on the axis
        r, z = x[0], x[1]
        return ufl.as_vector(
            [r * (1 + ufl.sin(ufl.pi * z)) * (1 + r**2) / 4, ufl.cos(ufl.pi * r) * z**2 + r**2]
        )
    if case == "3d":
        return ufl.as_vector(
            [
                ufl.sin(ufl.pi * x[0]) * ufl.cos(x[1]) * ufl.exp(x[2]) / 4,
                x[0] ** 2 * x[2] + ufl.sin(x[1]),
                ufl.cos(ufl.pi * x[1]) * x[0] * x[2],
            ]
        )
    return ufl.as_vector(
        [
            ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + x[0] ** 2,
            ufl.cos(ufl.pi * x[0]) * ufl.sin(2 * x[1]) + x[0] * x[1],
        ]
    )


def _l2_error(path: Path, case: str, degree: int) -> tuple[float, int]:
    """Solve on the mesh of ``path``; return the L2 error and the number of unknowns."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import LinearProblem
    from mpi4py import MPI

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    context = FenicsxContext(model, mesh, setup, step)
    formulation = SolidFenicsxFormulation(degree, plane_stress=case == "plane_stress")
    forms = formulation.stationary(context, setup)

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    exact = _exact(case, x)
    mu = E / (2 * (1 + NU))
    lam = E * NU / ((1 + NU) * (1 - 2 * NU))
    if case == "plane_stress":
        lam = 2 * lam * mu / (lam + 2 * mu)
    sigma = formulation.stress(context, exact, lam, mu)
    n = ufl.FacetNormal(domain)
    if context.axisymmetric:
        r = x[0]
        force = -ufl.as_vector(
            [
                sigma[0, 0].dx(0) + sigma[0, 1].dx(1) + (sigma[0, 0] - sigma[2, 2]) / r,
                sigma[1, 0].dx(0) + sigma[1, 1].dx(1) + sigma[1, 0] / r,
            ]
        )
        plane = ufl.as_matrix([[sigma[0, 0], sigma[0, 1]], [sigma[1, 0], sigma[1, 1]]])
        traction = plane * n
    else:
        force = -ufl.div(sigma)
        traction = sigma * n
    v = ufl.TestFunction(forms.space)
    rhs = (
        forms.L
        + ufl.dot(force, v) * context.dx()
        + ufl.dot(traction, v) * context.ds([Identifier("fed")])
    )

    boundary = fem.Function(forms.space)
    boundary.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    dofs = context.boundary_dofs(forms.space, [Identifier("fixed")])
    problem = LinearProblem(
        forms.a,
        rhs,
        bcs=[fem.dirichletbc(boundary, dofs)],
        petsc_options={
            "ksp_type": "preonly",
            "pc_type": "lu",
            "pc_factor_mat_solver_type": "mumps",
        },
        petsc_options_prefix=f"mms_solid_{case}_p{degree}_",
    )
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution

    weight = x[0] if context.axisymmetric else 1
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    error_form = ufl.inner(uh - exact, uh - exact) * weight * dx
    local = fem.assemble_scalar(fem.form(error_form))
    error = float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))
    space = forms.space
    return error, space.dofmap.index_map.size_global * space.dofmap.index_map_bs


@pytest.mark.parametrize(
    ("case", "degree"),
    [
        ("plane_strain", 1),
        ("plane_strain", 2),
        ("plane_stress", 1),
        ("plane_stress", 2),
        ("3d", 1),
        ("3d", 2),
        ("axisymmetric", 1),
        ("axisymmetric", 2),
    ],
)
def test_l2_convergence_rate(
    case: str, degree: int, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    space, physics, primitive, size, fixed, divisions = CASES[case]
    errors, unknowns = [], []
    for n in divisions:
        text = MODEL.format(
            space=space,
            physics=physics,
            primitive=primitive,
            size=size,
            fixed=fixed,
            max_size=1 / n,
            e=E,
            nu=NU,
        )
        path = write_model(f"mms_solid_{case}_{degree}_{n}", text)
        error, dofs = _l2_error(path, case, degree)
        errors.append(error)
        unknowns.append(dofs)
    rate = np.polyfit(np.log(1 / np.array(divisions)), np.log(errors), 1)[0]
    print(f"MMS solid {case} P{degree}: L2 rate {rate:.2f}, errors {errors}, N {unknowns}")
    assert rate == pytest.approx(degree + 1, abs=0.2), (rate, errors, unknowns)
