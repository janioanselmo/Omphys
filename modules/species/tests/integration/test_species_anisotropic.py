r"""Anisotropic diffusivity (ADR 0048): manufactured solutions for species transport.

The diffusivity is given in the model file by principal values (0.4 and 0.1
m^2/s) rotated by 40 deg; advection by a velocity with a nonzero divergence and
a first-order reaction come from the file too. The test adds the manufactured
production (tested with ``v`` plus the SUPG perturbation when SUPG is on, whose
parameter uses the diffusivity along the velocity, ``u . D u / |u|^2``), the
inward molar flux on one boundary and the Dirichlet data in UFL. Expected L2
rates p + 1 (P1, P2), with SUPG and without it.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import Stationary
from omphys.infrastructure.fenicsx import FenicsxContext
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import validate
from omphys_species.infrastructure.fenicsx import SpeciesFenicsxFormulation

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: {name}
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
    orientation: {{angle: 40 deg}}
    properties: {{diffusivity: {{principal: [0.4 m^2/s, 0.1 m^2/s]}}}}
physics:
  species:
    type: species_transport
    boundary_conditions:
      - {{type: concentration, boundaries: fixed, concentration: 0 mol/m^3}}
      - {{type: molar_flux, boundaries: fed, molar_flux: 0 mol/(m^2*s)}}
    sources:
      - type: advection
        velocity_x: {{expression: "1[m/s] + 0.5[1/s]*x"}}
        velocity_y: 0.5 m/s{supg}
      - {{type: reaction, rate_constant: 2 1/s}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _errors(path: Path, degree: int) -> tuple[float, float]:
    """Solve on the mesh of ``path``; return the L2 error and the size ``N^(-1/2)``."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import LinearProblem
    from mpi4py import MPI

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup, step = model.physics[0], model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    context = FenicsxContext(model, mesh, setup, step)
    formulation = SpeciesFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    exact = 2 + 5 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + 3 * x[0] ** 2
    u = ufl.as_vector([1 + 0.5 * x[0], 0.5])
    c, s = math.cos(math.radians(40)), math.sin(math.radians(40))
    rotation = ufl.as_matrix([[c, -s], [s, c]])
    diffusivity = rotation * ufl.diag(ufl.as_vector([0.4, 0.1])) * rotation.T
    flux = diffusivity * ufl.grad(exact)
    production = ufl.dot(u, ufl.grad(exact)) - ufl.div(flux) + 2 * exact + ufl.div(u) * exact
    v = ufl.TestFunction(forms.space)
    test = formulation.streamline_test(context, setup, v)
    weight = v if test is None else v + test
    inward = ufl.dot(flux - u * exact, ufl.FacetNormal(domain))
    rhs = forms.L + production * weight * context.dx()
    rhs = rhs + inward * v * context.ds([Identifier("fed")])
    boundary = fem.Function(forms.space)
    boundary.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    dofs = context.boundary_dofs(forms.space, [Identifier("fixed")])
    solution = LinearProblem(
        forms.a,
        rhs,
        bcs=[fem.dirichletbc(boundary, dofs)],
        petsc_options={"ksp_type": "preonly", "pc_type": "lu"},
        petsc_options_prefix=f"aniso_species_{path.stem}_",
    ).solve()
    uh = solution[0] if isinstance(solution, tuple) else solution
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((uh - exact) ** 2 * dx))
    error = float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))
    return error, forms.space.dofmap.index_map.size_global ** (-1 / 2)


@pytest.mark.parametrize("supg", ["off", "default"])
@pytest.mark.parametrize("degree", [1, 2])
def test_l2_rates_with_a_rotated_diffusivity(
    degree: int, supg: str, write_model: Callable[[str, str], Path]
) -> None:
    stabilization = "\n        streamline_stabilization: 0" if supg == "off" else ""
    errors, sizes = [], []
    for n in (8, 16, 32):
        name = f"aniso_species_{supg}_p{degree}_{n}"
        text = MODEL.format(name=name, max_size=1 / n, supg=stabilization)
        error, size = _errors(write_model(name, text), degree)
        errors.append(error)
        sizes.append(size)
    rates = [
        math.log(errors[i] / errors[i + 1]) / math.log(sizes[i] / sizes[i + 1]) for i in range(2)
    ]
    print("species", supg, degree, errors, rates)
    assert rates[-1] > degree + 1 - 0.25
