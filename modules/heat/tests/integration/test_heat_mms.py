"""Method of manufactured solutions for the stationary heat formulation (CLAUDE.md, rule 6).

The forms come from the formulation itself (conduction and convection terms);
the test only adds the manufactured source and Dirichlet data in UFL (the
same checks with data written in the model file are in
``test_heat_expressions.py`` and ``test_heat_dirichlet.py``). Expected L2
rates: P1 -> 2, P2 -> 3, in 2D and 3D (2d_axisymmetric: ``test_heat_axisymmetric.py``).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import Stationary
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import validate
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

pytestmark = pytest.mark.integration

K, H, T_EXT = 2.0, 10.0, 273.15  # W/(m*K), W/(m^2*K), K

MODEL = """\
schema_version: 1
name: mms
geometry:
  space: {space}
  regions: [body]
  boundaries: [fixed, cooled]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{fixed: {fixed}, cooled: xmax}}
mesh: {{max_size: {max_size} m}}
materials:
  m: {{regions: body, properties: {{thermal_conductivity: 2 W/(m*K)}}}}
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

CASES = {  # primitive, size, sides held fixed, mesh divisions
    "2d": ("rectangle", "[1 m, 1 m]", "[xmin, ymin, ymax]", (12, 24, 48)),
    "3d": ("box", "[1 m, 1 m, 1 m]", "[xmin, ymin, ymax, zmin, zmax]", (4, 8, 12)),
}


def _l2_error(path: Path, degree: int) -> tuple[float, int]:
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
    forms = HeatFenicsxFormulation(degree).stationary(context, setup)

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    wave = ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1])
    if domain.geometry.dim == 3:
        wave = wave * ufl.cos(ufl.pi * x[2])
    exact = 300 + 50 * wave + 30 * x[0] ** 2
    n = ufl.FacetNormal(domain)
    v = ufl.TestFunction(forms.space)
    source = -ufl.div(K * ufl.grad(exact))
    robin = K * ufl.dot(ufl.grad(exact), n) + H * (exact - T_EXT)
    rhs = forms.L + source * v * context.dx() + robin * v * context.ds([Identifier("cooled")])

    boundary = fem.Function(forms.space)
    boundary.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    dofs = context.boundary_dofs(forms.space, [Identifier("fixed")])
    problem = LinearProblem(
        forms.a,
        rhs,
        bcs=[fem.dirichletbc(boundary, dofs)],
        petsc_options={"ksp_type": "preonly", "pc_type": "lu"},
        petsc_options_prefix=f"mms_p{degree}_",
    )
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution

    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((uh - exact) ** 2 * dx))
    error = float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))
    return error, forms.space.dofmap.index_map.size_global


@pytest.mark.parametrize("space", list(CASES))
@pytest.mark.parametrize(("degree", "expected"), [(1, 2.0), (2, 3.0)])
def test_l2_convergence_rate(
    degree: int, expected: float, space: str, write_model: Callable[[str, str], Path]
) -> None:
    """Manufactured solution: the order of the elements, 0.2 off at most."""
    import numpy as np

    primitive, size, fixed, divisions = CASES[space]
    errors, unknowns = [], []
    for n in divisions:
        text = MODEL.format(
            space=space, primitive=primitive, size=size, fixed=fixed, max_size=1 / n
        )
        error, dofs = _l2_error(write_model(f"mms_{space}_{degree}_{n}", text), degree)
        errors.append(error)
        unknowns.append(dofs)
    # h ~ N^(-1/2) in 2D. In 3D the size asked: N^(-1/3) is not yet proportional to it on meshes
    # so coarse, with a third or more of their nodes on the boundary.
    sizes = 1 / np.array(divisions) if space == "3d" else np.array(unknowns) ** -0.5
    rate = np.polyfit(np.log(sizes), np.log(errors), 1)[0]
    print(f"heat MMS {space} P{degree}: rate {rate:.3f}, errors {errors}")
    assert rate == pytest.approx(expected, abs=0.2), (rate, errors, unknowns)
    assert errors[-1] < errors[0]
