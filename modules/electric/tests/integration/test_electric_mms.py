"""Method of manufactured solutions for electric currents (CLAUDE.md, rule 6; ADR 0018).

The forms come from the formulation itself; the test adds the manufactured
current source, the inward current density on one boundary and the Dirichlet
data in UFL. Expected L2 rates p + 1: P1 -> 2, P2 -> 3, P3 -> 4, in plane 2D,
3D and 2d_axisymmetric (operator -(1/r) d/dr(r sigma dV/dr) - sigma d2V/dz2).
The derived field ``current_density`` (discontinuous, one degree less) against
``-sigma grad V``: L2 rates p (P1 -> 1, P2 -> 2, P3 -> 3).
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
from omphys_electric.infrastructure.fenicsx import ElectricFenicsxFormulation

pytestmark = pytest.mark.integration

SIGMA = 3.0  # S/m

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
  m: {{regions: body, properties: {{electrical_conductivity: 3 S/m}}}}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {{type: ground, boundaries: fixed}}
      - {{type: normal_current_density, boundaries: fed, current_density: 0 A/m^2}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

CASES = {  # primitive, size, sides held fixed, mesh divisions
    "2d": ("rectangle", "[1 m, 1 m]", "[xmin, ymin, ymax]", (12, 24, 48)),
    "3d": ("box", "[1 m, 1 m, 1 m]", "[xmin, ymin, ymax, zmin, zmax]", (4, 8, 16)),
    "2d_axisymmetric": ("rectangle", "[1 m, 1 m]", "[ymin, ymax]", (12, 24, 48)),
}


def _exact(space: str, x: Any) -> Any:
    """Manufactured potential, in V."""
    import ufl

    if space == "2d_axisymmetric":  # zero on z = 0 and 1, dV/dr = 0 on the axis
        r, z = x[0], x[1]
        return ufl.sin(ufl.pi * z) * (5 * ufl.cos(ufl.pi * r / 2) + 3 * r**2)
    if space == "3d":
        return 2 + ufl.sin(ufl.pi * x[0]) * ufl.cos(x[1]) * ufl.exp(x[2]) + x[0] ** 2
    return 2 + 5 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + 3 * x[0] ** 2


def _l2_error(path: Path, space: str, degree: int) -> tuple[float, float, int]:
    """Solve on the mesh of ``path``; return the L2 errors of V and J, and the unknowns."""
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
    formulation = ElectricFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    exact = _exact(space, x)
    grad = ufl.grad(exact)
    source = -ufl.div(SIGMA * grad)
    if context.axisymmetric:
        source = source - SIGMA * grad[0] / x[0]
    inward = SIGMA * ufl.dot(grad, ufl.FacetNormal(domain))  # -J . n
    v = ufl.TestFunction(forms.space)
    rhs = forms.L + source * v * context.dx() + inward * v * context.ds([Identifier("fed")])

    boundary = fem.Function(forms.space)
    boundary.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    dofs = context.boundary_dofs(forms.space, [Identifier("fixed")])
    problem = LinearProblem(
        forms.a,
        rhs,
        bcs=[fem.dirichletbc(boundary, dofs)],
        petsc_options={"ksp_type": "preonly", "pc_type": "lu"},
        petsc_options_prefix=f"mms_electric_{space}_p{degree}_",
    )
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution

    weight = x[0] if context.axisymmetric else 1
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((uh - exact) ** 2 * weight * dx))
    error = float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))
    density, *_ = formulation.derived_fields(context, setup, uh)
    assert density.name == "current_density" and density.unit == "A/m^2"
    difference = density.function + SIGMA * grad
    local = fem.assemble_scalar(fem.form(ufl.inner(difference, difference) * weight * dx))
    j_error = float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))
    return error, j_error, forms.space.dofmap.index_map.size_global


@pytest.mark.parametrize(
    ("space", "degree"),
    [
        ("2d", 1),
        ("2d", 2),
        ("2d", 3),
        ("3d", 1),
        ("3d", 2),
        ("2d_axisymmetric", 1),
        ("2d_axisymmetric", 2),
    ],
)
def test_l2_convergence_rate(
    space: str, degree: int, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    primitive, size, fixed, divisions = CASES[space]
    errors, j_errors, unknowns = [], [], []
    for n in divisions:
        text = MODEL.format(
            space=space, primitive=primitive, size=size, fixed=fixed, max_size=1 / n
        )
        path = write_model(f"mms_{space}_{degree}_{n}", text)
        error, j_error, dofs = _l2_error(path, space, degree)
        errors.append(error)
        j_errors.append(j_error)
        unknowns.append(dofs)
    # Against the mesh size h = 1/n: the unknowns of the coarse unstructured 3D meshes do not
    # grow as n^3 (144, 718, 4076 for P1), which skews a fit against them.
    h = np.log(1 / np.array(divisions))
    rate = np.polyfit(h, np.log(errors), 1)[0]
    j_rate = np.polyfit(h, np.log(j_errors), 1)[0]
    print(f"MMS electric {space} P{degree}: L2 rate {rate:.2f}, errors {errors}, N {unknowns}")
    print(f"MMS electric {space} P{degree}: J L2 rate {j_rate:.2f}, errors {j_errors}")
    assert rate == pytest.approx(degree + 1, abs=0.2), (rate, errors, unknowns)
    assert j_rate == pytest.approx(degree, abs=0.2), (j_rate, j_errors)
