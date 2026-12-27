"""Method of manufactured solutions for the stationary bioheat formulation (CLAUDE.md, rule 6).

The forms come from the formulation itself (conduction, convection, perfusion
``h_v T`` and ``h_v T_a + Q_met`` with the model's material and blood values,
ADR 0032); the test adds only the manufactured source and Dirichlet data in
UFL. Expected L2 rates: P1 -> 2, P2 -> 3. With an ``advection`` source too: the perfusion and
the metabolic heat are in the residual SUPG tests (left out, P2 falls to rate 2).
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
from omphys_bio.infrastructure.fenicsx import BioheatFenicsxFormulation

pytestmark = pytest.mark.integration

K, H, T_EXT = 2.0, 10.0, 273.15  # W/(m*K), W/(m^2*K), K
RHO_B, C_B, T_A = 1000.0, 4.0, 310.0  # kg/m^3, J/(kg*K), K
CAPACITY, SPEED = 100.0, 0.5  # J/(m^3*K), m/s
OMEGA, Q_MET = 1.0e-2, 400.0  # 1/s (h_v = 40 W/(m^3*K), 1/m = 0.22 m), W/m^3

MODEL = """\
schema_version: 1
name: mms
geometry:
  space: 2d
  regions: [square]
  boundaries: [fixed, cooled]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{fixed: [xmin, ymin, ymax], cooled: xmax}}
mesh: {{max_size: {max_size} m}}
materials:
  tissue:
    regions: square
    properties:
      thermal_conductivity: 2 W/(m*K)
      density: 100 kg/m^3
      heat_capacity: 1 J/(kg*K)
      blood_perfusion_rate: 1e-2 1/s
      metabolic_heat: 400 W/m^3
physics:
  tissue:
    type: bioheat
    parameters:
      blood_density: 1000 kg/m^3
      blood_heat_capacity: 4 J/(kg*K)
      arterial_temperature: 310 K
    boundary_conditions:
      - {{type: temperature, boundaries: fixed, temperature: 300 K}}
      - type: convection
        boundaries: cooled
        heat_transfer_coefficient: 10 W/(m^2*K)
        external_temperature: 0 degC
{sources}studies:
  main: {{steps: [{{type: stationary}}]}}
"""


MOVING = "    sources: [{type: advection, velocity_x: 0.5 m/s}]\n"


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
    formulation = BioheatFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    exact = 300 + 50 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + 30 * x[0] ** 2
    n = ufl.FacetNormal(domain)
    v = ufl.TestFunction(forms.space)
    h_v = OMEGA * RHO_B * C_B
    source = -ufl.div(K * ufl.grad(exact)) + h_v * (exact - T_A) - Q_MET
    robin = K * ufl.dot(ufl.grad(exact), n) + H * (exact - T_EXT)
    test = formulation.streamline_test(context, setup, v)
    if test is not None:
        source += CAPACITY * SPEED * exact.dx(0)
    rhs = forms.L + source * (v if test is None else v + test) * context.dx()
    rhs += robin * v * context.ds([Identifier("cooled")])

    boundary = fem.Function(forms.space)
    boundary.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    dofs = context.boundary_dofs(forms.space, [Identifier("fixed")])
    problem = LinearProblem(
        forms.a,
        rhs,
        bcs=[fem.dirichletbc(boundary, dofs)],
        petsc_options={"ksp_type": "preonly", "pc_type": "lu"},
        petsc_options_prefix=f"bio_mms_p{degree}_",
    )
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution

    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((uh - exact) ** 2 * dx))
    error = float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))
    return error, forms.space.dofmap.index_map.size_global


@pytest.mark.parametrize("sources", ["", MOVING], ids=["still", "moving"])
@pytest.mark.parametrize(("degree", "expected"), [(1, 2.0), (2, 3.0)])
def test_l2_convergence_rate(
    degree: int, expected: float, sources: str, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    errors, unknowns = [], []
    for divisions in (12, 24, 48):
        text = MODEL.format(max_size=1 / divisions, sources=sources)
        path = write_model(f"mms_{degree}_{divisions}", text)
        error, dofs = _l2_error(path, degree)
        errors.append(error)
        unknowns.append(dofs)
    # h ~ N^(-1/2) in 2D, so error ~ N^(-rate/2).
    slope = np.polyfit(np.log(unknowns), np.log(errors), 1)[0]
    rate = -2 * slope
    print(f"bioheat MMS P{degree}, {sources and 'moving'}: rate {rate:.3f}, errors {errors}")
    assert rate == pytest.approx(expected, abs=0.2), (rate, errors, unknowns)
    assert errors[-1] < errors[0]
