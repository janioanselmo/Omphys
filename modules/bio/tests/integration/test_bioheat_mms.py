"""Method of manufactured solutions for the stationary bioheat formulation (CLAUDE.md, rule 6).

The forms come from the formulation itself (conduction, convection, perfusion
``h_v T`` and ``h_v T_a + Q_met`` with the model's material and blood values,
ADR 0032); the test adds only the manufactured source and Dirichlet data in
UFL. Expected L2 rates: P1 -> 2, P2 -> 3, in plane 2D, 3D and 2d_axisymmetric. With an
``advection`` source too: the perfusion and the metabolic heat are in the residual SUPG tests
(left out, P2 falls to rate 2). The perfusion weighs as much as the conduction, so a wrong
coefficient or a missing factor r leaves an error that no mesh reduces: the rate falls to 0.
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
  space: {space}
  regions: [body]
  boundaries: [fixed, cooled]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{fixed: {fixed}, cooled: xmax}}
mesh: {{max_size: {max_size} m}}
materials:
  tissue:
    regions: body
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


CASES = {  # primitive, size, sides held fixed, component of the velocity, mesh divisions
    "2d": ("rectangle", "[1 m, 1 m]", "[xmin, ymin, ymax]", "x", (12, 24, 48)),
    "3d": ("box", "[1 m, 1 m, 1 m]", "[xmin, ymin, ymax, zmin, zmax]", "y", (4, 8, 12)),
    "2d_axisymmetric": ("rectangle", "[1 m, 1 m]", "[ymin, ymax]", "z", (12, 24, 48)),
}
ALONG = {"x": 0, "y": 1, "z": 1}  # coordinate of the velocity: z is the second one, of (r, z)


def _exact(space: str, x: Any) -> Any:
    """Manufactured temperature, in K."""
    import ufl

    if space == "2d_axisymmetric":  # dT/dr = 0 on the axis, which has no condition
        r, z = x[0], x[1]
        return 300 + 50 * ufl.cos(ufl.pi * r / 2) * ufl.sin(ufl.pi * z) + 30 * r**2
    if space == "3d":
        wave = ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) * ufl.cos(ufl.pi * x[2])
        return 300 + 50 * wave + 30 * x[0] ** 2
    return 300 + 50 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + 30 * x[0] ** 2


def _l2_error(path: Path, space: str, degree: int) -> tuple[float, int]:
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
    exact = _exact(space, x)
    n = ufl.FacetNormal(domain)
    v = ufl.TestFunction(forms.space)
    h_v = OMEGA * RHO_B * C_B
    source = -ufl.div(K * ufl.grad(exact)) + h_v * (exact - T_A) - Q_MET
    if context.axisymmetric:  # the cylindrical divergence
        source -= K * exact.dx(0) / x[0]
    robin = K * ufl.dot(ufl.grad(exact), n) + H * (exact - T_EXT)
    test = formulation.streamline_test(context, setup, v)
    if test is not None:
        source += CAPACITY * SPEED * exact.dx(ALONG[CASES[space][3]])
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
        petsc_options_prefix=f"bio_mms_{space}_p{degree}_",
    )
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution

    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    r = x[0] if context.axisymmetric else 1
    local = fem.assemble_scalar(fem.form((uh - exact) ** 2 * r * dx))
    error = float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))
    return error, forms.space.dofmap.index_map.size_global


@pytest.mark.parametrize("motion", ["still", "moving"])
@pytest.mark.parametrize(("degree", "expected"), [(1, 2.0), (2, 3.0)])
@pytest.mark.parametrize("space", list(CASES))
def test_l2_convergence_rate(
    space: str,
    degree: int,
    expected: float,
    motion: str,
    write_model: Callable[[str, str], Path],
) -> None:
    """Manufactured solution: the order of the elements, 0.2 off at most."""
    import numpy as np

    primitive, size, fixed, along, divisions = CASES[space]
    moving = f"    sources: [{{type: advection, velocity_{along}: {SPEED} m/s}}]\n"
    errors, unknowns = [], []
    for n in divisions:
        text = MODEL.format(
            space=space,
            primitive=primitive,
            size=size,
            fixed=fixed,
            max_size=1 / n,
            sources=moving if motion == "moving" else "",
        )
        path = write_model(f"mms_{space}_{degree}_{motion}_{n}", text)
        error, dofs = _l2_error(path, space, degree)
        errors.append(error)
        unknowns.append(dofs)
    # h ~ N^(-1/2) in 2D. In 3D the size asked: N^(-1/3) is not yet proportional to it on meshes
    # so coarse, with a third or more of their nodes on the boundary.
    sizes = 1 / np.array(divisions) if space == "3d" else np.array(unknowns) ** -0.5
    rate = np.polyfit(np.log(sizes), np.log(errors), 1)[0]
    print(f"bioheat MMS {space} P{degree}, {motion}: rate {rate:.3f}, errors {errors}")
    assert rate == pytest.approx(expected, abs=0.2), (rate, errors, unknowns)
    assert errors[-1] < errors[0]
