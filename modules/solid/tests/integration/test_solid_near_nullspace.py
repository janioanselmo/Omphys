"""The iterative solver (CG + GAMG) of elasticity with the rigid-body near-null space.

A clamped 4 x 1 (x 1) m bar under an end load, solved through the backend. Checked:

- the CG iterations stay bounded under refinement, and below those of the same
  solve without the rigid-body modes (2D and 3D, P1 and P2);
- the solution is the direct solver's, to the solver's tolerance;
- the vectors attached are orthonormal, with the matrix' layout and block size,
  span the rigid-body motions (``K v = 0`` without supports) and do not depend on
  the scale of the body or its distance from the origin;
- on an axisymmetric model the axial translation, its only rigid motion, is not enough:
  the plane rotation and the radial translation are needed too;
- the hyperelastic Newton path attaches them too; the direct solver gets none.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.fenicsx.backend import FenicsxSolverBackend
from omphys.infrastructure.fenicsx.near_nullspace import NearNullspace
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import validate
from omphys_solid.infrastructure.fenicsx.formulation import (
    SolidFenicsxFormulation,
    rigid_body_motions,
)

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: bar
geometry:
  space: {dim}d
  regions: [bar]
  boundaries: [left, right]
  source: {{primitive: {primitive}, size: {size}, sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: {h} m}}
materials:
  soft: {{regions: bar, properties: {{youngs_modulus: 200 MPa, poissons_ratio: 0.3}}}}
physics:
  solid:
    type: solid_mechanics
{law}    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: prescribed_displacement, boundaries: left, {fixed}}}
      - {{type: traction, boundaries: right, traction_{across}: 1 kPa}}
studies:
  main:
    steps:
      - {{type: stationary, solver: {{linear_solver: {solver}, relative_tolerance: 1.0e-9}}}}
"""


def _text(dim: int, h: float, degree: int, solver: str, law: str = "") -> str:
    return MODEL.format(
        dim=dim,
        primitive="rectangle" if dim == 2 else "box",
        size="[4 m, 1 m]" if dim == 2 else "[4 m, 1 m, 1 m]",
        h=h,
        degree=degree,
        solver=solver,
        law=f"    options: {{material_model: {law}}}\n" if law else "",
        fixed=", ".join(f"displacement_{axis}: 0 m" for axis in "xyz"[:dim]),
        across="xyz"[dim - 1],
    )


def _solve(path: Path, out: Path) -> tuple[Any, Any]:
    """Solve the model's only step; return the displacement and Newton's statistics."""
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    states: dict[str, Any] = {}
    result = FenicsxSolverBackend()._solve_one(
        model, mesh, model.physics[0], model.studies[0].steps[0], out, "main_solid", states
    )
    return states["solid"], result[3]


def _difference(u: Any, reference: Any) -> float:
    """Relative difference of the owned values (l2 norm)."""
    from mpi4py import MPI

    space = u.function_space
    owned = space.dofmap.index_map.size_local * space.dofmap.index_map_bs
    a, b = u.x.array[:owned], reference.x.array[:owned]
    comm = space.mesh.comm
    above = comm.allreduce(float((a - b) @ (a - b)), op=MPI.SUM)
    below = comm.allreduce(float(b @ b), op=MPI.SUM)
    return float((above / below) ** 0.5)


@pytest.fixture
def linear_solves(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int]]:
    """Krylov iterations and near-null space size of every linear stationary solve."""
    from dolfinx.fem.petsc import LinearProblem

    seen: list[tuple[int, int]] = []
    solve = LinearProblem.solve

    def recorded(problem: Any) -> Any:
        solution = solve(problem)
        modes = problem.A.getNearNullSpace()
        count = len(modes.getVecs()) if modes else 0
        seen.append((problem.solver.getIterationNumber(), count))
        return solution

    monkeypatch.setattr(LinearProblem, "solve", recorded)
    return seen


@pytest.mark.parametrize(
    ("dim", "degree", "sizes", "bound"),
    [
        (2, 1, (0.2, 0.1, 0.05), 15),
        (2, 2, (0.2, 0.1, 0.05), 26),
        (3, 1, (0.5, 0.25, 0.167), 22),
        (3, 2, (1.0, 0.5, 0.25), 38),
    ],
)
def test_iterations_stay_bounded_and_the_solution_is_the_direct_one(
    dim: int,
    degree: int,
    sizes: tuple[float, ...],
    bound: int,
    linear_solves: list[tuple[int, int]],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_modes = []
    for h in sizes:
        direct, _ = _solve(write_model("direct", _text(dim, h, degree, "direct")), shared_dir)
        assert linear_solves.pop() == (1, 0)  # the direct solver is left alone
        path = write_model("iterative", _text(dim, h, degree, "iterative"))
        u, _ = _solve(path, shared_dir)
        iterations, count = linear_solves.pop()
        assert count == {2: 3, 3: 6}[dim]
        assert _difference(u, direct) < 1e-6
        with_modes.append(iterations)
    monkeypatch.setattr(SolidFenicsxFormulation, "near_nullspace", lambda *_: None)
    _solve(path, shared_dir)
    without, count = linear_solves.pop()
    print(f"{dim}D P{degree}: {with_modes} iterations, {without} without the modes")
    assert count == 0
    assert max(with_modes) <= bound
    assert with_modes[-1] < without


def test_newton_attaches_the_modes(
    write_model: Callable[[str, str], Path], shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    law = "saint_venant_kirchhoff"
    direct, _ = _solve(write_model("direct", _text(2, 0.1, 1, "direct", law)), shared_dir)
    path = write_model("iterative", _text(2, 0.1, 1, "iterative", law))
    u, newton = _solve(path, shared_dir)
    assert _difference(u, direct) < 1e-6
    monkeypatch.setattr(SolidFenicsxFormulation, "near_nullspace", lambda *_: None)
    _, plain = _solve(path, shared_dir)
    print(f"Newton: {newton} with the modes, {plain} without")
    assert newton.iterations == plain.iterations
    assert newton.linear_iterations < plain.linear_iterations


@pytest.mark.parametrize("dim", [2, 3])
@pytest.mark.parametrize(("scale", "offset"), [(1.0, 0.0), (1e-10, 0.0), (1.0, 1e3)])
def test_the_vectors_are_orthonormal_rigid_motions(dim: int, scale: float, offset: float) -> None:
    import numpy as np
    import ufl
    from dolfinx import fem, mesh
    from dolfinx.fem.petsc import assemble_matrix
    from mpi4py import MPI

    n = 4
    domain = (
        mesh.create_unit_square(MPI.COMM_WORLD, n, n)
        if dim == 2
        else mesh.create_unit_cube(MPI.COMM_WORLD, n, n, n)
    )
    domain.geometry.x[:, :dim] = scale * (domain.geometry.x[:, :dim] + offset)
    space = fem.functionspace(domain, ("Lagrange", 2, (dim,)))
    u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
    strain = ufl.sym(ufl.grad(u))
    form = ufl.inner(strain, ufl.sym(ufl.grad(v))) * ufl.dx
    matrix = assemble_matrix(fem.form(form))
    matrix.assemble()

    NearNullspace(space, rigid_body_motions(dim)).attach(matrix)

    vectors = matrix.getNearNullSpace().getVecs()
    assert len(vectors) == {2: 3, 3: 6}[dim]
    gram = np.array([[a.dot(b) for b in vectors] for a in vectors])
    assert np.allclose(gram, np.eye(len(vectors)), atol=1e-12)
    largest = matrix.norm()
    for vector in vectors:
        assert vector.getBlockSize() == matrix.getBlockSize() == dim
        assert vector.getOwnershipRange() == matrix.getOwnershipRange()
        assert (matrix @ vector).norm() < 1e-10 * largest


def test_a_dependent_mode_is_left_out() -> None:
    import ufl
    from dolfinx import fem, mesh
    from dolfinx.fem.petsc import assemble_matrix
    from mpi4py import MPI

    domain = mesh.create_unit_square(MPI.COMM_WORLD, 3, 3)
    space = fem.functionspace(domain, ("Lagrange", 1, (2,)))
    u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
    matrix = assemble_matrix(fem.form(ufl.inner(u, v) * ufl.dx))
    matrix.assemble()
    modes = rigid_body_motions(2)
    NearNullspace(space, [*modes, modes[0]]).attach(matrix)
    assert len(matrix.getNearNullSpace().getVecs()) == 3


AXISYMMETRIC = """\
schema_version: 1
name: shaft
geometry:
  space: 2d_axisymmetric
  regions: [shaft]
  boundaries: [bottom, top, axis]
  source:
    primitive: rectangle
    size: [1 m, 4 m]
    sides: {{bottom: ymin, top: ymax, axis: xmin}}
mesh: {{max_size: {h} m}}
materials:
  soft: {{regions: shaft, properties: {{youngs_modulus: 200 MPa, poissons_ratio: 0.3}}}}
physics:
  solid:
    type: solid_mechanics
    discretization: {{degree: 1}}
    boundary_conditions:
      - type: prescribed_displacement
        boundaries: bottom
        displacement_r: 0 m
        displacement_z: 0 m
      - {{type: prescribed_displacement, boundaries: axis, displacement_r: 0 m}}
      - {{type: traction, boundaries: top, traction_r: 1 kPa, traction_z: 1 kPa}}
studies:
  main:
    steps:
      - {{type: stationary, solver: {{linear_solver: iterative, relative_tolerance: 1.0e-9}}}}
"""


def test_axisymmetric_needs_more_than_its_only_rigid_motion(
    linear_solves: list[tuple[int, int]],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plane = []
    for h in (0.2, 0.1, 0.05):
        path = write_model("shaft", AXISYMMETRIC.format(h=h))
        _solve(path, shared_dir)
        plane.append(linear_solves.pop()[0])
    axial = [rigid_body_motions(2)[1]]
    monkeypatch.setattr(SolidFenicsxFormulation, "near_nullspace", lambda *_: axial)
    _solve(path, shared_dir)
    alone, count = linear_solves.pop()
    print(f"axisymmetric: {plane} iterations, {alone} with the axial translation alone")
    assert count == 1
    assert max(plane) <= 20
    assert plane[-1] < alone


def test_a_hyperelastic_setup_has_no_separate_geometric_stiffness() -> None:
    from omphys.application.ports.simulation import SimulationError
    from omphys.domain.physics import PhysicsSetup
    from omphys.domain.shared import Identifier
    from omphys_solid.domain import SOLID_MECHANICS
    from omphys_solid.infrastructure.fenicsx import SOLID_FENICSX

    options = ((Identifier("material_model"), "neo_hookean"),)
    setup = PhysicsSetup(Identifier("solid"), SOLID_MECHANICS, options=options)
    with pytest.raises(SimulationError, match="the tangent of its nonlinear terms holds it"):
        SOLID_FENICSX.geometric_stiffness(None, setup, None, None)  # type: ignore[arg-type]
