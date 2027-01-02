"""The solver of a block system tells PETSc how each solve ended (ADR 0018, 2027-01-01).

Two blocks of one unknown per process, with a diagonal preconditioner. Holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration

PETSc = pytest.importorskip("petsc4py.PETSc")


def _solved(coupling: float) -> tuple[int, int, list[float]]:
    """Solve ``x = 1, y + coupling x = 1``; return the reason, the iterations and ``x, y``."""
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.balanced import BalancedSolver

    matrix = PETSc.Mat().createAIJ(((2, None), (2, None)), nnz=2, comm=MPI.COMM_WORLD)
    first = matrix.getOwnershipRange()[0]
    matrix.setValue(first, first, 1.0)
    matrix.setValue(first + 1, first + 1, 1.0)
    matrix.setValue(first + 1, first, coupling)
    matrix.assemble()
    b, x = matrix.createVecRight(), matrix.createVecRight()
    b.set(1.0)
    options = {"ksp_rtol": 1e-10, "ksp_gmres_restart": 30, "pc_type": "jacobi"}
    solver = PETSc.KSP().create(MPI.COMM_WORLD)
    solver.setOperators(matrix)
    BalancedSolver([1, 1], [[], []], options, "balanced_test_", lambda _: None).install(solver)
    try:
        solver.solve(b, x)
        return solver.getConvergedReason(), solver.getIterationNumber(), x.array.tolist()
    finally:
        for thing in (solver, matrix, b, x):
            thing.destroy()


@pytest.mark.parametrize("coupling", [1e200, float("inf")])
def test_loads_that_are_not_finite_are_a_failed_solve(coupling: float) -> None:
    """It said 0, still iterating, which Newton's method takes for a solution: that of zeros."""
    reason, _, _ = _solved(coupling)
    assert reason == PETSc.KSP.ConvergedReason.DIVERGED_NANORINF


@pytest.mark.parametrize("coupling", [0.0, 0.5])
def test_a_system_solved_exactly_has_converged(coupling: float) -> None:
    reason, iterations, values = _solved(coupling)
    assert reason > 0
    assert iterations >= 1
    assert values == pytest.approx([1.0, 1.0 - coupling], rel=1e-14)
