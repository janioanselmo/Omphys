r"""Anisotropic electrical conductivity and permittivity (ADR 0048, RF-08).

The property is written in the model file; the forms come from the formulations
and the test adds the manufactured source, the inward normal flow on one
boundary and the Dirichlet data in UFL, with its own copy of the tensor.

1. Electric currents with a full conductivity ``tensor`` (2D and 3D, P1 and P2):
   L2 rates p + 1, H1 rates p; the derived ``current_density`` against
   :math:`-\sigma \nabla V`: rate p.
2. Electrostatics with a relative permittivity given by ``principal`` values
   rotated by 20 deg (2D, P1 and P2), and by a full ``tensor`` with every
   off-diagonal entry (3D, P1 and P2): L2 rates p + 1, H1 rates p, and the derived
   ``electric_displacement`` against :math:`-\varepsilon \nabla V`: rate p.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import Stationary
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import validate
from omphys_electric.infrastructure.fenicsx import (
    ElectricFenicsxFormulation,
    ElectrostaticsFenicsxFormulation,
)
from omphys_electric.infrastructure.fenicsx.formulation import VACUUM_PERMITTIVITY

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: {name}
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
  m:
    regions: body
{material}
physics:
{physics}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

CURRENTS = """\
  e:
    type: electric_currents
    boundary_conditions:
      - {type: ground, boundaries: fixed}
      - {type: normal_current_density, boundaries: fed, current_density: 0 A/m^2}"""

STATICS = """\
  e:
    type: electrostatics
    boundary_conditions:
      - {type: ground, boundaries: fixed}
      - {type: surface_charge_density, boundaries: fed, surface_charge_density: 0 C/m^2}"""

SIGMA_2D = ((12.0, 3.0), (3.0, 8.0))
SIGMA_3D = ((12.0, 3.0, 1.0), (3.0, 8.0, 0.5), (1.0, 0.5, 5.0))
EPS_3D = ((6.0, 2.0, -1.0), (2.0, 5.0, 1.5), (-1.0, 1.5, 3.0))  # eigenvalues 1.41, 5.03, 7.57


def _tensor_yaml(name: str, unit: str, matrix: tuple[tuple[float, ...], ...]) -> str:
    rows = ", ".join("[" + ", ".join(f'"{x} {unit}"' for x in row) + "]" for row in matrix)
    return f"    properties:\n      {name}: {{tensor: [{rows}]}}"


PERMITTIVITY_2D = """\
    orientation: {angle: 20 deg}
    properties:
      relative_permittivity: {principal: [8, 2]}"""

CASES = {  # space, primitive, size, fixed, divisions
    "2d": ("2d", "rectangle", "[1 m, 1 m]", "[xmin, ymin, ymax]", (8, 16, 32)),
    "3d": ("3d", "box", "[1 m, 1 m, 1 m]", "[xmin, ymin, ymax, zmin, zmax]", (3, 6, 12)),
}


def _exact(space: str, x: Any) -> Any:
    import ufl

    if space == "3d":
        return 2 + ufl.sin(ufl.pi * x[0]) * ufl.cos(x[1]) * ufl.exp(x[2]) + x[0] ** 2
    return 2 + 5 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + 3 * x[0] ** 2


def _permittivity(space: str) -> Any:
    import ufl

    if space == "3d":
        return VACUUM_PERMITTIVITY * ufl.as_matrix(EPS_3D)

    c, s = math.cos(math.radians(20)), math.sin(math.radians(20))
    rotation = ufl.as_matrix([[c, -s], [s, c]])
    return VACUUM_PERMITTIVITY * rotation * ufl.diag(ufl.as_vector([8.0, 2.0])) * rotation.T


def _errors(path: Path, space: str, degree: int, statics: bool) -> tuple[float, ...]:
    """Solve; return the L2 and H1 errors of V, the L2 error of the flux field, and h."""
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
    formulation = (
        ElectrostaticsFenicsxFormulation(degree) if statics else ElectricFenicsxFormulation(degree)
    )
    forms = formulation.stationary(context, setup)
    assert formulation.nonlinear(context, setup, fem.Function(forms.space)) is None

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    exact = _exact(space, x)
    matrix = SIGMA_3D if space == "3d" else SIGMA_2D
    tensor = _permittivity(space) if statics else ufl.as_matrix(matrix)
    flux = tensor * ufl.grad(exact)
    v = ufl.TestFunction(forms.space)
    rhs = forms.L - ufl.div(flux) * v * context.dx()
    rhs = rhs + ufl.dot(flux, ufl.FacetNormal(domain)) * v * context.ds([Identifier("fed")])
    boundary = fem.Function(forms.space)
    boundary.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    dofs = context.boundary_dofs(forms.space, [Identifier("fixed")])
    solution = LinearProblem(
        forms.a,
        rhs,
        bcs=[fem.dirichletbc(boundary, dofs)],
        petsc_options={"ksp_type": "preonly", "pc_type": "lu"},
        petsc_options_prefix=f"aniso_e_{space}_{statics}_p{degree}_{path.stem}_",
    ).solve()
    uh = solution[0] if isinstance(solution, tuple) else solution

    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})

    def norm(integrand: Any) -> float:
        local = fem.assemble_scalar(fem.form(integrand * dx))
        return float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))

    difference = uh - exact
    derived = {f.name: f.function for f in formulation.derived_fields(context, setup, uh)}
    name = "electric_displacement" if statics else "current_density"
    jump = derived[name] + flux
    unknowns = forms.space.dofmap.index_map.size_global
    return (
        norm(difference**2),
        norm(ufl.inner(ufl.grad(difference), ufl.grad(difference))),
        norm(ufl.inner(jump, jump)),
        unknowns ** (-1 / domain.geometry.dim),
    )


def _rates(errors: list[float], sizes: list[float]) -> list[float]:
    return [
        math.log(errors[i] / errors[i + 1]) / math.log(sizes[i] / sizes[i + 1])
        for i in range(len(errors) - 1)
    ]


@pytest.mark.parametrize(
    ("space", "degree", "statics"),
    [
        ("2d", 1, False),
        ("2d", 2, False),
        ("3d", 1, False),
        ("3d", 2, False),
        ("2d", 1, True),
        ("2d", 2, True),
        ("3d", 1, True),
        ("3d", 2, True),
    ],
)
def test_mms_with_a_tensor(
    space: str, degree: int, statics: bool, write_model: Callable[[str, str], Path]
) -> None:
    kind, primitive, size, fixed, divisions = CASES[space]
    if statics:
        full = _tensor_yaml("relative_permittivity", "dimensionless", EPS_3D)
        material, physics = full if space == "3d" else PERMITTIVITY_2D, STATICS
    else:
        matrix = SIGMA_3D if space == "3d" else SIGMA_2D
        material, physics = _tensor_yaml("electrical_conductivity", "S/m", matrix), CURRENTS
    results = []
    for n in divisions:
        name = f"aniso_e_{space}_{'es' if statics else 'ec'}_p{degree}_{n}"
        text = MODEL.format(
            name=name,
            space=kind,
            primitive=primitive,
            size=size,
            fixed=fixed,
            max_size=1 / n,
            material=material,
            physics=physics,
        )
        results.append(_errors(write_model(name, text), space, degree, statics))
    l2, h1, fluxes, sizes = (list(column) for column in zip(*results, strict=True))
    l2_rates, h1_rates, flux_rates = _rates(l2, sizes), _rates(h1, sizes), _rates(fluxes, sizes)
    print(space, degree, statics, "L2", l2_rates, "H1", h1_rates, "flux", flux_rates)
    assert l2_rates[-1] > degree + 1 - 0.25
    assert h1_rates[-1] > degree - 0.15
    assert flux_rates[-1] > degree - 0.2
