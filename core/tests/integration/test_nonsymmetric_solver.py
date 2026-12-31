"""The iterative solver of a matrix that is not symmetric (ADR 0084), on forms of dolfinx.

- the measure of the asymmetry: round-off for symmetric forms, whatever the size of their
  coefficients; far above the limit for an advection, also one in a corner of the domain only;
- conjugate gradients stay, with the same iterates, where the matrix is symmetric, and give way
  to the other solver at the first matrix that is not;
- the solution, not only the residual, has settled when the solver stops;
- a system that is given up says so, and nothing holds the PETSc objects in a cycle.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import gc
import weakref
from typing import Any

import pytest

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")

CG = {"ksp_type": "cg", "pc_type": "gamg", "ksp_rtol": 1e-8, "ksp_atol": 1e-10}
LU = {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}


def _system(diffusion: float, advection: Any, contrast: float = 1.0) -> tuple[Any, Any]:
    """Assemble a diffusion with an advection on a square, held on its left side; give A and b."""
    import ufl
    from dolfinx import fem, mesh
    from dolfinx.fem.petsc import apply_lifting, assemble_matrix, assemble_vector, set_bc
    from mpi4py import MPI
    from petsc4py import PETSc

    domain = mesh.create_unit_square(MPI.COMM_WORLD, 24, 24)
    space = fem.functionspace(domain, ("Lagrange", 1))
    u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
    x = ufl.SpatialCoordinate(domain)
    k = diffusion * ufl.conditional(ufl.lt(x[1], 0.5), 1.0, contrast)
    a = fem.form((k * ufl.dot(ufl.grad(u), ufl.grad(v)) + advection(x) * u.dx(0) * v) * ufl.dx)
    load = fem.form(diffusion * v * ufl.dx)
    facets = mesh.locate_entities_boundary(domain, 1, lambda y: y[0] < 1e-12)
    dofs = fem.locate_dofs_topological(space, 1, facets)
    bcs = [fem.dirichletbc(1.0, dofs, space)]
    matrix = assemble_matrix(a, bcs=bcs)
    matrix.assemble()
    b = assemble_vector(load)
    apply_lifting(b, [a], bcs=[bcs])
    b.ghostUpdate(addv=PETSc.InsertMode.ADD_VALUES, mode=PETSc.ScatterMode.REVERSE)
    set_bc(b, bcs)
    for thing in (matrix, b):
        thing.setAttr("space", space)  # their communicator goes with it
    return matrix, b


def _solver(matrix: Any, options: dict[str, Any], prefix: str, *, prepared: bool = True) -> Any:
    from petsc4py import PETSc

    from omphys.infrastructure.fenicsx.krylov import prepare_linear_solver

    solver = PETSc.KSP().create(matrix.comm)
    solver.setOptionsPrefix(prefix)
    settings = PETSc.Options()
    for key, value in options.items():
        settings[f"{prefix}{key}"] = value
    solver.setFromOptions()
    for key in options:
        del settings[f"{prefix}{key}"]
    solver.setOperators(matrix)
    if prepared:
        prepare_linear_solver(solver)
    return solver


def _like(b: Any) -> Any:
    """An empty vector, which keeps the space whose communicator it is on."""
    vector = b.duplicate()
    vector.setAttr("space", b.getAttr("space"))
    return vector


def _difference(matrix: Any, b: Any, solver: Any) -> float:
    """Solve; return the largest difference from the direct solver, relative to the field."""
    from petsc4py import PETSc

    exact, found = _like(b), _like(b)
    _solver(matrix, LU, "nonsym_lu_").solve(b, exact)
    solver.solve(b, found)
    assert solver.getConvergedReason() > 0
    size = exact.norm(PETSc.NormType.NORM_INFINITY)
    found.axpy(-1.0, exact)
    return float(found.norm(PETSc.NormType.NORM_INFINITY) / size)


@pytest.mark.parametrize("diffusion", [1e-12, 1.0, 1e9])
def test_the_measure_does_not_depend_on_the_units_or_the_materials(diffusion: float) -> None:
    from omphys.infrastructure.fenicsx.krylov import SYMMETRIC, asymmetry

    symmetric, _ = _system(diffusion, lambda x: 0.0, contrast=1e8)
    assert asymmetry(symmetric) < 1e-3 * SYMMETRIC
    weak, _ = _system(diffusion, lambda x: 1e-5 * diffusion, contrast=1e8)
    assert asymmetry(weak) > 1e3 * SYMMETRIC


def test_an_advection_in_a_corner_counts() -> None:
    import ufl

    from omphys.infrastructure.fenicsx.krylov import SYMMETRIC, asymmetry

    corner = _system(1.0, lambda x: ufl.conditional(ufl.lt(x[0] + x[1], 0.1), 1e-3, 0.0))
    assert asymmetry(corner[0]) > 1e3 * SYMMETRIC


def test_a_symmetric_matrix_keeps_its_iterates() -> None:
    matrix, b = _system(1.0, lambda x: 0.0, contrast=100.0)
    plain, watched = _like(b), _like(b)
    before = _solver(matrix, CG, "nonsym_plain_", prepared=False)
    before.solve(b, plain)
    after = _solver(matrix, CG, "nonsym_watched_")
    after.solve(b, watched)
    assert after.getType() == "cg"
    assert after.getIterationNumber() == before.getIterationNumber() > 0
    watched.axpy(-1.0, plain)
    assert watched.norm() == 0.0


@pytest.mark.parametrize("speed", [1e-3, 30.0, 300.0, 3000.0])
def test_an_advection_gives_the_field_of_the_direct_solver(speed: float) -> None:
    matrix, b = _system(1.0, lambda x: speed)
    solver = _solver(matrix, CG, "nonsym_speed_")
    assert _difference(matrix, b, solver) < 1e-9
    assert solver.getType() == "python"
    if speed < 1000.0:  # beyond, without stabilisation, it may need both preconditioners
        assert solver.getIterationNumber() < 30


def test_the_solver_follows_a_matrix_assembled_again() -> None:
    """A symmetric matrix first, then others of the same pattern in its place, as Newton's."""
    from petsc4py import PETSc

    matrix, b = _system(1.0, lambda x: 0.0)
    solver = _solver(matrix, CG, "nonsym_again_")
    assert _difference(matrix, b, solver) < 1e-6
    assert solver.getType() == "cg"
    for speed in (5.0, 50.0):
        other, b = _system(1.0, lambda x, speed=speed: speed)
        other.copy(matrix, structure=PETSc.Mat.Structure.SAME_NONZERO_PATTERN)
        assert _difference(matrix, b, solver) < 1e-9
        assert solver.getType() == "python"


def test_a_system_that_is_given_up_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    from omphys.application.ports.simulation import SimulationError
    from omphys.infrastructure.fenicsx import krylov
    from omphys.infrastructure.fenicsx.direct import direct_solves

    matrix, b = _system(1.0, lambda x: 100.0)
    solver = _solver(matrix, CG, "nonsym_failed_")

    def solve() -> Any:
        solver.solve(b, _like(b))
        assert solver.getConvergedReason() < 0
        raise SimulationError("linear solver did not converge")

    said = r"not symmetric.*linear_solver: direct"
    with monkeypatch.context() as patch:
        patch.setattr(krylov, "MAX_ITERATIONS", 1)
        with pytest.raises(SimulationError, match=said):
            direct_solves(solve)
    assert _difference(matrix, b, solver) < 1e-9  # and the next solve starts clean


def test_a_reached_tolerance_is_not_enough() -> None:
    """With a loose first round the later ones still bring the solution to the direct solver's."""
    matrix, b = _system(1.0, lambda x: 30.0)
    solver = _solver(matrix, {**CG, "ksp_rtol": 1e-2}, "nonsym_loose_")
    assert _difference(matrix, b, solver) < 1e-6


def test_the_solver_is_freed_without_the_cycle_collector() -> None:
    matrix, b = _system(1.0, lambda x: 10.0)
    solver = _solver(matrix, CG, "nonsym_freed_")
    collecting = gc.isenabled()
    gc.disable()
    try:
        solver.solve(b, _like(b))
        context = weakref.ref(solver.getPythonContext())
        solver.destroy()
        assert context() is None
    finally:
        if collecting:
            gc.enable()
