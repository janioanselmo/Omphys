r"""Method of manufactured solutions for electrostatics (CLAUDE.md, rule 6; ADR 0049).

The forms come from the formulation itself, with a relative permittivity given
as an expression of the first coordinate (ADR 0045), :math:`\varepsilon_r = 2 + x/(1\,\mathrm{m})`
(:math:`r` on axisymmetric models);
the test adds the manufactured space charge :math:`\rho_v = -\nabla \cdot
(\varepsilon \nabla V)`, the surface charge :math:`\rho_s = -\mathbf{n} \cdot
\mathbf{D}` on one boundary and the Dirichlet data in UFL. Expected L2 rates
p + 1 (P1 -> 2, P2 -> 3, P3 -> 4) in plane 2D, 3D and 2d_axisymmetric (operator
with the :math:`1/r` term); the derived ``electric_field`` (discontinuous, one
degree less) against :math:`-\nabla V`: rates p.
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
from omphys_electric.infrastructure.fenicsx import ElectrostaticsFenicsxFormulation
from omphys_electric.infrastructure.fenicsx.formulation import VACUUM_PERMITTIVITY

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: mms_es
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
  m: {{regions: body, properties: {{relative_permittivity: {{expression: "2 + {first}/1[m]"}}}}}}
physics:
  es:
    type: electrostatics
    boundary_conditions:
      - {{type: ground, boundaries: fixed}}
      - {{type: surface_charge_density, boundaries: fed, surface_charge_density: 0 C/m^2}}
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


def _l2_errors(path: Path, space: str, degree: int) -> tuple[float, float, int]:
    """Solve on the mesh of ``path``; return the L2 errors of V and E, and the unknowns."""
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
    formulation = ElectrostaticsFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    assert formulation.nonlinear(context, setup, fem.Function(forms.space)) is None

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    exact = _exact(space, x)
    grad = ufl.grad(exact)
    eps = VACUUM_PERMITTIVITY * (2 + x[0])
    charge = -ufl.div(eps * grad)
    if context.axisymmetric:
        charge = charge - eps * grad[0] / x[0]
    surface = eps * ufl.dot(grad, ufl.FacetNormal(domain))  # -D . n
    v = ufl.TestFunction(forms.space)
    rhs = forms.L + charge * v * context.dx() + surface * v * context.ds([Identifier("fed")])

    boundary = fem.Function(forms.space)
    boundary.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    dofs = context.boundary_dofs(forms.space, [Identifier("fixed")])
    problem = LinearProblem(
        forms.a,
        rhs,
        bcs=[fem.dirichletbc(boundary, dofs)],
        petsc_options={"ksp_type": "preonly", "pc_type": "lu"},
        petsc_options_prefix=f"mms_es_{space}_p{degree}_",
    )
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution

    weight = x[0] if context.axisymmetric else 1
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((uh - exact) ** 2 * weight * dx))
    error = float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))
    field, *_ = formulation.derived_fields(context, setup, uh)
    assert field.name == "electric_field" and field.unit == "V/m"
    difference = field.function + grad
    local = fem.assemble_scalar(fem.form(ufl.inner(difference, difference) * weight * dx))
    e_error = float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))
    return error, e_error, forms.space.dofmap.index_map.size_global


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
    errors, e_errors, unknowns = [], [], []
    for n in divisions:
        text = MODEL.format(
            space=space,
            primitive=primitive,
            size=size,
            fixed=fixed,
            max_size=1 / n,
            first="r" if space == "2d_axisymmetric" else "x",
        )
        path = write_model(f"mms_es_{space}_{degree}_{n}", text)
        error, e_error, dofs = _l2_errors(path, space, degree)
        errors.append(error)
        e_errors.append(e_error)
        unknowns.append(dofs)
    h = np.log(1 / np.array(divisions))
    rate = np.polyfit(h, np.log(errors), 1)[0]
    e_rate = np.polyfit(h, np.log(e_errors), 1)[0]
    print(f"MMS electrostatics {space} P{degree}: L2 rate {rate:.2f}, errors {errors}")
    print(f"MMS electrostatics {space} P{degree}: E L2 rate {e_rate:.2f}, errors {e_errors}")
    assert rate == pytest.approx(degree + 1, abs=0.2), (rate, errors, unknowns)
    assert e_rate == pytest.approx(degree, abs=0.2), (e_rate, e_errors)
