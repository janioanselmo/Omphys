"""Elasticity on second-order (curved) cells, ``mesh.geometric_order: 2``.

- A disc (plane strain) and a ball of radius R = 1 m, held at the surface, under the radial
  force per volume ``f = 2 (d + 2) (lambda + 2 mu) U r / R^3``: the exact displacement
  is ``u_r = U (r / R - r^3 / R^3)`` (d = 2, 3). P2 on curved cells has its
  orders, 3 in L2 and 2 in H1; on straight ones the polygon limits them to 2 and 3/2.
- A quarter of a thick ring under pressure (Lamé, plane strain): the pressure acts
  along the normal of the curved bore, and the outside is free.
- Without supports the stiffness matrix does no work on the rigid-body motions,
  the near-null space given to GAMG, which are P2 functions on these cells too.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.study import Stationary
from omphys.infrastructure.fenicsx.backend import FenicsxSolverBackend
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.near_nullspace import NearNullspace
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.interfaces.api import validate
from omphys_solid.infrastructure.fenicsx.formulation import (
    SolidFenicsxFormulation,
    rigid_body_motions,
)

pytestmark = pytest.mark.integration

E, NU, U = 200e9, 0.3, 1e-3
LAM, MU = E * NU / ((1 + NU) * (1 - 2 * NU)), E / (2 * (1 + NU))

MODEL = """\
schema_version: 1
name: curved
geometry:
  space: {dim}d
  regions: [body]
  boundaries: [{boundaries}]
  source:
{source}
mesh: {{max_size: {h} m, geometric_order: {order}}}
materials:
  steel: {{regions: body, properties: {{youngs_modulus: 200 GPa, poissons_ratio: 0.3}}}}
physics:
  solid:
    type: solid_mechanics
    discretization: {{degree: 2}}
    boundary_conditions:
{conditions}
{sources}
studies:
  main: {{steps: [{{type: stationary, solver: {{linear_solver: {solver}}}}}]}}
"""


def _ball(dim: int, h: float, order: int, solver: str = "direct") -> str:
    amplitude = 2 * (dim + 2) * (LAM + 2 * MU) * U
    forces = "".join(
        f'\n        force_density_{c}: {{expression: "{amplitude!r}[N/m^3]*{c}/1[m]"}}'
        for c in "xyz"[:dim]
    )
    return MODEL.format(
        dim=dim,
        boundaries="skin",
        source=f"    primitive: {'disk' if dim == 2 else 'sphere'}\n    radius: 1 m\n"
        "    sides: {skin: outer}",
        h=h,
        order=order,
        conditions="      - {type: fixed, boundaries: skin}",
        sources=f"    sources:\n      - type: body_force\n        regions: body{forces}",
        solver=solver,
    )


def _solve(path: Path, out: Path) -> tuple[Any, int]:
    """Displacement of the model's only step, and the number of cells."""
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshMesher().mesh(model, report.document.geometry.source, path.parent)
    states: dict[str, Any] = {}
    FenicsxSolverBackend()._solve_one(
        model, mesh, model.physics[0], model.studies[0].steps[0], out, "main_solid", states
    )
    return states["solid"], mesh.cells


def _errors(u: Any, radial: Callable[[Any], Any]) -> tuple[float, float]:
    """L2 and H1 errors against the displacement ``radial(r^2) x``."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    domain = u.function_space.mesh
    x = ufl.SpatialCoordinate(domain)
    difference = u - radial(ufl.dot(x, x)) * x
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 10})

    def norm(expression: Any) -> float:
        local = fem.assemble_scalar(fem.form(ufl.inner(expression, expression) * dx))
        return math.sqrt(domain.comm.allreduce(local, op=MPI.SUM))

    return norm(difference), norm(ufl.grad(difference))


def _rates(
    dim: int,
    texts: list[str],
    radial: Callable[[Any], Any],
    write: Callable[[str, str], Path],
    out: Path,
) -> tuple[float, float]:
    """Orders of convergence in L2 and H1 between two models."""
    found = []
    for index, text in enumerate(texts):
        u, cells = _solve(write(f"mesh_{index}", text), out)
        found.append((*_errors(u, radial), cells ** (-1 / dim)))
    (l2, h1, h), (fine_l2, fine_h1, fine_h) = found
    span = math.log(h / fine_h)
    return math.log(l2 / fine_l2) / span, math.log(h1 / fine_h1) / span


@pytest.mark.parametrize(("dim", "sizes"), [(2, (0.1, 0.05)), (3, (0.3, 0.15))])
def test_disc_and_ball_under_a_radial_force(
    dim: int, sizes: tuple[float, float], write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    def exact(r2: Any) -> Any:
        return U * (1 - r2)

    curved, straight = (
        _rates(dim, [_ball(dim, h, order) for h in sizes], exact, write_model, shared_dir)
        for order in (2, 1)
    )
    assert curved[0] > 2.8 and curved[1] > 1.85
    assert straight[0] < 2.3 and straight[1] < 1.75


R1, R2, P = 0.5, 1.0, 1e8

RING = """\
    shapes:
      outer: {primitive: disk, radius: 1 m}
      bore: {primitive: disk, radius: 0.5 m}
      corner: {primitive: rectangle, size: [2 m, 2 m]}
    regions: {body: {difference: [{intersection: [outer, corner]}, bore]}}
    boundaries: {bore: bore.outer, along_x: corner.ymin, along_y: corner.xmin}"""


def _ring(h: float, order: int) -> str:
    return MODEL.format(
        dim=2,
        boundaries="bore, along_x, along_y",
        source=RING,
        h=h,
        order=order,
        conditions=f"      - {{type: pressure, boundaries: bore, pressure: {P} Pa}}\n"
        "      - {type: prescribed_displacement, boundaries: along_x, displacement_y: 0 m}\n"
        "      - {type: prescribed_displacement, boundaries: along_y, displacement_x: 0 m}",
        sources="",
        solver="direct",
    )


def test_pressure_on_a_curved_bore(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    scale = P * R1**2 / (R2**2 - R1**2)

    def exact(r2: Any) -> Any:  # u_r / r, plane strain
        return scale / (2 * MU) * ((1 - 2 * NU) + R2**2 / r2)

    curved, straight = (
        _rates(2, [_ring(h, order) for h in (0.1, 0.05)], exact, write_model, shared_dir)
        for order in (2, 1)
    )
    assert curved[0] > 2.8 and curved[1] > 1.85
    assert straight[0] < 2.3


@pytest.mark.parametrize("dim", [2, 3])
def test_rigid_body_motions_do_no_work_on_curved_cells(
    dim: int, write_model: Callable[[str, str], Path]
) -> None:
    from dolfinx.fem import petsc

    path = write_model("free", _ball(dim, 0.4, 2))
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshMesher().mesh(model, report.document.geometry.source, path.parent)
    step = model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    context = FenicsxContext(model, mesh, model.physics[0], step)
    forms = SolidFenicsxFormulation().stationary(context, model.physics[0])
    matrix = petsc.assemble_matrix(context.form(forms.a))
    matrix.assemble()
    modes = rigid_body_motions(dim)
    NearNullspace(forms.space, modes).attach(matrix)
    vectors = matrix.getNearNullSpace().getVecs()
    assert len(vectors) == len(modes) == (3 if dim == 2 else 6)
    for vector in vectors:
        assert (matrix * vector).norm() < 1e-11 * matrix.norm()


def test_gamg_solves_on_curved_cells(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    direct, _ = _solve(write_model("direct", _ball(3, 0.3, 2)), shared_dir)
    iterative, _ = _solve(write_model("iterative", _ball(3, 0.3, 2, "iterative")), shared_dir)
    difference = direct.copy()
    difference.x.array[:] -= iterative.x.array
    exact, _ = _errors(direct, lambda r2: 0 * r2)
    gap, _ = _errors(difference, lambda r2: 0 * r2)
    assert gap < 1e-5 * exact
