"""An eigensolver that fails half way gives its own error, not that of freeing it (ADR 0028).

SLEPc then leaves a matrix of its small dense problem in use, and PETSc refuses to free it
(error 58). Also under ``mpirun -n 2``: every process gets the same error.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest

from omphys.application.ports.eigen import EigenProblem, EigenRequest
from omphys.application.ports.simulation import SimulationError

pytest.importorskip("slepc4py")

pytestmark = pytest.mark.integration

SIZE = 60
PREFIX = "omphys_test_failure_"


@pytest.fixture
def diagonal() -> Iterator[Callable[..., Any]]:
    """Make matrices with ``value(row)`` on the diagonal, freed at the end."""
    from petsc4py import PETSc

    made: list[Any] = []

    def make(value: Callable[[int], float]) -> Any:
        matrix = PETSc.Mat().createAIJ((SIZE, SIZE), nnz=1, comm=PETSc.COMM_WORLD)
        for row in range(*matrix.getOwnershipRange()):
            matrix[row, row] = value(row)
        matrix.assemble()
        made.append(matrix)
        return matrix

    yield make
    for matrix in made:
        matrix.destroy()


def _leave_in_use(solver: Any) -> None:
    """Take a matrix of the small dense problem, as a solve that stops half way does."""
    from slepc4py import SLEPc

    solver.getDS().getMat(SLEPc.DS.MatType.A)


@pytest.mark.parametrize("problem", [EigenProblem.BUCKLING, EigenProblem.SYMMETRIC_DEFINITE])
def test_an_inner_product_that_is_not_positive(
    diagonal: Callable[..., Any], problem: EigenProblem
) -> None:
    """Its first vectors have a positive norm, and a later one has not."""
    from omphys.infrastructure.fenicsx.eigen import SlepcEigenSolver

    a, b = diagonal(lambda row: row + 1.0), diagonal(lambda row: 1.0 if row else -1e-2)
    target = 0.0 if problem is EigenProblem.BUCKLING else -0.5
    request = EigenRequest(4, target, prefix=PREFIX, problem=problem)
    for _ in range(3):
        with pytest.raises(SimulationError, match=r"eigensolver failed \(PETSc error 95\)"):
            SlepcEigenSolver().solve(a, b, request)


@pytest.mark.parametrize("target", [0.0, 3.0], ids=["slowest", "around"])
def test_the_damped_problem(
    diagonal: Callable[..., Any], monkeypatch: pytest.MonkeyPatch, target: float
) -> None:
    from petsc4py import PETSc

    from omphys.infrastructure.fenicsx import eigen_quadratic

    k, c, m = diagonal(lambda row: row + 1.0), diagonal(lambda _: 0.1), diagonal(lambda _: 1.0)
    taken = 0

    def search(solver: Any, *_: Any) -> None:
        nonlocal taken
        solver.solve()
        _leave_in_use(solver)
        taken += 1
        raise PETSc.Error(76)

    monkeypatch.setattr(eigen_quadratic, "_search", search)
    request = EigenRequest(2, target, prefix=PREFIX, problem=EigenProblem.QUADRATIC)
    with pytest.raises(SimulationError, match=r"eigensolver failed \(PETSc error 76\)"):
        eigen_quadratic.solve_quadratic(k, c, m, 60.0, request)
    assert taken == 1


def test_an_error_of_freeing_is_not_hidden(
    diagonal: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a good solve it is raised; after a failure it goes with it as a note."""
    from petsc4py import PETSc
    from slepc4py import SLEPc

    from omphys.infrastructure.fenicsx.eigen import configured

    class Stuck(SLEPc.EPS):  # type: ignore[misc]
        def destroy(self) -> None:
            super().destroy()
            raise PETSc.Error(73)

    monkeypatch.setattr(SLEPc, "EPS", Stuck)
    a, b = diagonal(lambda row: row + 1.0), diagonal(lambda _: 1.0)
    request = EigenRequest(2, -0.5, prefix=PREFIX)

    def met(failure: Exception | None) -> tuple[str, list[str]]:
        """Kind and notes of the error; kept itself, it would hold the solver in a cycle."""
        try:
            with configured(a, b, request, 2) as eps:
                eps.solve()
                if failure is not None:
                    raise failure
        except (PETSc.Error, SimulationError) as error:
            return type(error).__name__, getattr(error, "__notes__", [])
        return "", []

    assert met(None) == ("Error", [])
    note = "the eigensolver was not freed either (PETSc error 73)"
    assert met(SimulationError("the real one")) == ("SimulationError", [note])
