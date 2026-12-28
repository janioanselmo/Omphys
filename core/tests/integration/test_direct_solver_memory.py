"""The direct solver gets more work space when its estimate was too small (``direct``).

The error is made on an ordinary matrix with PETSc's option for the margin, below zero. A flow
that needs the retry by itself: ``modules/flow/tests/integration/test_flow_solver_memory.py``.
Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import numpy as np
import pytest

from omphys.application.ports.simulation import SimulationError, SolveResult
from omphys.infrastructure.engine import single_threaded
from omphys.infrastructure.fenicsx import direct

pytest.importorskip("petsc4py")

pytestmark = pytest.mark.integration

SIDE = 30  # unknowns along each side of a square
PREFIX = "omphys_test_direct_"
OPTION = f"{PREFIX}mat_mumps_icntl_14"
SMALL = -70  # %, too small for this matrix, and enough after two retries


@pytest.fixture(autouse=True)
def one_thread() -> Iterator[None]:
    """As in a run: with more, two solves of the same matrix already differ in the last bits."""
    with single_threaded():
        yield


@pytest.fixture
def small_estimate() -> Iterator[Any]:
    from petsc4py import PETSc

    database = PETSc.Options()
    database.setValue(OPTION, SMALL)
    yield database
    database.delValue(OPTION)


def _matrix(shift: float = 0.0, empty: int | None = None) -> Any:
    """Five-point Laplacian plus a skew part; row and column ``empty`` are zero."""
    from petsc4py import PETSc

    matrix = PETSc.Mat().createAIJ((SIDE**2, SIDE**2), nnz=5, comm=PETSc.COMM_WORLD)
    for row in range(*matrix.getOwnershipRange()):
        i, j = divmod(row, SIDE)
        near = [(i - 1, j, -1.3), (i + 1, j, -0.7), (i, j - 1, -1.2), (i, j + 1, -0.8)]
        entries = {row: 4.0 + shift}
        entries |= {a * SIDE + b: v for a, b, v in near if 0 <= a < SIDE and 0 <= b < SIDE}
        for column, value in entries.items():
            matrix[row, column] = 0.0 if empty in (row, column) else value
    matrix.assemble()
    return matrix


def _solver(matrix: Any, retry: bool = True) -> Any:
    from petsc4py import PETSc

    solver = PETSc.KSP().create(matrix.comm)
    solver.setOptionsPrefix(PREFIX)
    solver.setType("preonly")
    solver.getPC().setType("lu")
    solver.getPC().setFactorSolverType("mumps")
    solver.setOperators(matrix)
    if retry:
        direct.retry_with_more_memory(solver)
    return solver


def _solve(solver: Any) -> tuple[int, Any]:
    """Return the reason and the values of this process."""
    matrix = solver.getOperators()[0]
    x, b = matrix.createVecs()
    b.setArray(np.arange(*matrix.getOwnershipRange()) % 7 + 1.0)
    solver.solve(b, x)
    return int(solver.getConvergedReason()), x.getArray().copy()


def _recorded(solve: Any) -> SolveResult:
    def run() -> SolveResult:
        solve()
        return SolveResult((), (), {"notes": ["first"]})

    return direct.direct_solves(run)


def test_a_factorisation_that_works_is_not_touched() -> None:
    """The same bits, the same pivots and no note."""
    found, counts = [], []
    for retry in (False, True):
        solver = _solver(_matrix(), retry)

        def solve(solver: Any = solver) -> None:
            reason, values = _solve(solver)
            assert reason > 0
            found.append(values)

        assert _recorded(solve).info == {"notes": ["first"]}
        factor = solver.getPC().getFactorMatrix()
        counts.append([factor.getMumpsInfog(i) for i in (3, 9, 12, 13, 14, 28)])
        assert factor.getMumpsIcntl(14) == 20
    assert np.array_equal(*found)
    assert counts[0] == counts[1]


def test_the_retry(small_estimate: Any) -> None:
    """The result of the default space; the margin found serves the next matrices."""
    reason, _ = _solve(_solver(_matrix(), retry=False))
    assert reason < 0  # the error that the retry answers
    small_estimate.delValue(OPTION)
    _, expected = _solve(_solver(_matrix(), retry=False))
    small_estimate.setValue(OPTION, SMALL)

    solver = _solver(_matrix())
    margins = []

    def solve() -> None:
        for shift in (0.0, 0.5):
            solver.setOperators(_matrix(shift))
            reason, values = _solve(solver)
            assert reason > 0
            margins.append(solver.getPC().getFactorMatrix().getMumpsIcntl(14))
            if not shift:
                assert values == pytest.approx(expected, rel=1e-12)

    _, note = _recorded(solve).info["notes"]
    assert margins[0] == margins[1] > SMALL
    assert note.startswith("direct solver (MUMPS): 1 factorisation(s) needed more memory")
    assert f"up to {margins[0]} %" in note
    assert small_estimate.getAll()[OPTION] == str(SMALL)  # the user's option is left as it was


def test_the_retry_of_a_symmetric_factor(small_estimate: Any) -> None:
    """A solver that gets a new factor for every matrix starts at the margin found."""
    from omphys.infrastructure.fenicsx.symmetric import SymmetricFactor

    solver = _solver(_matrix())
    symmetric = SymmetricFactor(solver)

    def solve() -> None:
        for shift in (0.0, 0.5, 1.0):
            symmetric.update(_matrix(shift))
            assert _solve(solver)[0] > 0

    _, note = _recorded(solve).info["notes"]
    symmetric.release()
    assert "1 factorisation(s)" in note


def test_a_matrix_assembled_again_in_place(small_estimate: Any) -> None:
    """The margin that served the first matrix is too small for the second: repeated again."""
    small_estimate.delValue(OPTION)
    _, expected = _solve(_solver(_matrix(0.5), retry=False))
    solver = _solver(_matrix())
    matrix = solver.getOperators()[0]
    assert _solve(solver)[0] > 0
    factor = solver.getPC().getFactorMatrix()
    factor.setMumpsIcntl(14, SMALL)  # of the next factorisation, in the same factor
    _matrix(0.5).copy(matrix)

    def solve() -> None:
        reason, values = _solve(solver)
        assert reason > 0
        assert values == pytest.approx(expected, rel=1e-12)

    assert "1 factorisation(s)" in _recorded(solve).info["notes"][1]


def test_the_limit(small_estimate: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The error says what happened, and the solver may be used again."""
    monkeypatch.setattr(direct, "RETRIES", 0)
    solver = _solver(_matrix())

    def solve() -> None:
        reason, _ = _solve(solver)
        assert reason < 0
        assert direct.out_of_memory(solver)
        raise SimulationError("it did not converge", ("studies",))

    with pytest.raises(SimulationError, match="it did not converge; the direct solver") as error:
        _recorded(solve)
    assert "more than 0.3 times the memory it estimated" in str(error.value)
    assert error.value.location == ("studies",)
    monkeypatch.undo()
    assert _solve(solver)[0] > 0
    solver.destroy()  # the traceback above holds it


def test_a_singular_matrix_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    made = []
    drop = direct._drop_factor
    monkeypatch.setattr(direct, "_drop_factor", lambda solver: made.append(drop(solver)))
    solver = _solver(_matrix(empty=17))

    def solve() -> None:
        reason, _ = _solve(solver)
        assert reason < 0
        assert solver.getPC().getFactorMatrix().getMumpsInfog(1) == -10
        assert not direct.out_of_memory(solver)
        raise SimulationError("it did not converge")

    with pytest.raises(SimulationError) as error:
        _recorded(solve)
    assert str(error.value) == "it did not converge"
    assert not made
    solver.destroy()  # the traceback above holds it


def test_a_machine_without_memory_has_its_own_message() -> None:
    assert -13 not in direct._TOO_SMALL
    assert "machine with more memory" in direct._explain(-13, 20)
    assert direct._explain(-10, 20) == ""
