"""The direct solver gets more work space when its estimate was too small (``direct``).

The error is made on an ordinary matrix with PETSc's option for the margin, below zero. A flow
that needs the retry by itself: ``modules/flow/tests/integration/test_flow_solver_memory.py``.
Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from types import SimpleNamespace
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
ROUND_OFF = 1.0e-14
"""Two factorisations of one matrix by two processes, relative to each entry: MUMPS adds the
contributions in the order the messages come. In 2000 pairs with two processes 38 differed, by
4e-16 at most, and 32 of those on one process only; in 400 with one process, none (2026-12-30)."""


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


def _agree(values: Any, expected: Any, tolerance: float = ROUND_OFF) -> bool:
    """Say whether two solutions agree, the same answer on every process (collective).

    A process that failed alone would leave the others waiting in the next test. With the default
    tolerance one process must give the same bits.
    """
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    if comm.size == 1 and tolerance == ROUND_OFF:
        return bool(np.array_equal(values, expected))
    largest = float(np.max(np.abs(values - expected) / np.abs(expected), initial=0.0))
    every = comm.allgather(largest)
    print(f"largest relative difference of each process: {every}")
    return all(found <= tolerance for found in every)


def _recorded(solve: Any) -> SolveResult:
    def run() -> SolveResult:
        solve()
        return SolveResult((), (), {"notes": ["first"]})

    return direct.direct_solves(run)


def test_a_factorisation_that_works_is_not_touched() -> None:
    """The same solution, the same pivots and no note."""
    found, counts = [], []
    for spaces in (None, (), _halves(_matrix())):  # as given, one field, two very uneven ones
        solver = _solver(_uneven(_matrix(), 2.0**-20)[0], retry=False)
        if spaces is not None:
            direct.retry_with_more_memory(solver, spaces)

        def solve(solver: Any = solver) -> None:
            reason, values = _solve(solver)
            assert reason > 0
            found.append(values)

        assert _recorded(solve).info == {"notes": ["first"]}
        factor = solver.getPC().getFactorMatrix()
        counts.append([factor.getMumpsInfog(i) for i in (3, 9, 12, 13, 14, 28)])
        assert factor.getMumpsIcntl(14) == 20
    for values, count in zip(found, counts, strict=True):
        assert _agree(values, found[0])
        assert count == counts[0]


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
                assert _agree(values, expected, 1e-12)

    _, note = _recorded(solve).info["notes"]
    assert margins[0] == margins[1] > SMALL
    assert note.startswith("direct solver (MUMPS): 1 factorisation(s) needed more memory")
    assert f"up to {margins[0]} %" in note
    assert small_estimate.getAll()[OPTION] == str(SMALL)  # the user's option is left as it was


def test_the_solve_after_a_singular_matrix() -> None:
    """PETSc would not factorise again, and would ask MUMPS for a solution it does not have."""
    from petsc4py import PETSc

    good, singular = _matrix(0.5), _matrix(empty=7)
    _, expected = _solve(_solver(good, retry=False))
    for retry in (False, True):
        solver = _solver(_matrix(), retry=retry)
        matrix = solver.getOperators()[0]
        assert _solve(solver)[0] > 0
        for _ in range(3):  # PETSc fails at the second solve after the first failure
            singular.copy(matrix)
            assert _solve(solver)[0] < 0
            good.copy(matrix)
            if not retry:
                with pytest.raises(PETSc.Error, match="76"):
                    _solve(solver)
                break
            reason, values = _solve(solver)
            assert reason > 0
            assert _agree(values, expected)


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
        assert _agree(values, expected, 1e-12)

    assert "1 factorisation(s)" in _recorded(solve).info["notes"][1]


def _halves(matrix: Any) -> list[Any]:
    """Two fields, as spaces: the first half of the rows of each process and the others."""
    low, high = matrix.getOwnershipRange()
    sizes = [(high - low) // 2, high - low - (high - low) // 2]
    return [
        SimpleNamespace(
            dofmap=SimpleNamespace(index_map=SimpleNamespace(size_local=n), index_map_bs=1)
        )
        for n in sizes
    ]


def _uneven(matrix: Any, scale: float) -> tuple[Any, Any]:
    """Return ``S A S`` and the diagonal of ``S``: 1 in the first field, ``scale`` in the other."""
    diagonal = matrix.createVecLeft()
    rows = _halves(matrix)[0].dofmap.index_map.size_local
    diagonal.setArray(np.where(np.arange(diagonal.getLocalSize()) < rows, 1.0, scale))
    matrix.diagonalScale(diagonal, diagonal)
    return matrix, diagonal


def test_the_scales_of_the_blocks() -> None:
    """Those that undo the difference, up to the rounding to powers of two; the same everywhere."""
    from mpi4py import MPI

    for scale in (2.0**-20, 1.0, 1.0e9):
        matrix, _ = _uneven(_matrix(), scale)
        sizes = [s.dofmap.index_map.size_local for s in _halves(matrix)]
        first, second = direct.block_scales(matrix, sizes)
        assert MPI.COMM_WORLD.allgather((first, second)).count((first, second)) == (
            MPI.COMM_WORLD.size
        )
        assert math.frexp(first)[0] == math.frexp(second)[0] == 0.5
        assert 0.4 < first / (second * scale) < 2.5


def test_the_scaled_system(small_estimate: Any) -> None:
    """The caller gets the solution of its own system, and its right-hand side as it was.

    The estimate is too small for the scaled matrix too, so both answers are used. The second
    matrix is the first one with new values, the third solve has the same matrix.
    """
    scale = 2.0**-20
    solver = _solver(_uneven(_matrix(), scale)[0], retry=False)
    matrix = solver.getOperators()[0]
    direct.retry_with_more_memory(solver, _halves(matrix))
    x, b = matrix.createVecs()

    def solve() -> None:
        expected: Any = None
        for shift in (0.0, 0.5, None):
            if shift is not None:
                small_estimate.delValue(OPTION)
                _, expected = _solve(_solver(_matrix(shift), retry=False))
                small_estimate.setValue(OPTION, SMALL)
                other, diagonal = _uneven(_matrix(shift), scale)
                other.copy(matrix)
            b.setArray((np.arange(*matrix.getOwnershipRange()) % 7 + 1.0) * diagonal.getArray())
            given = b.getArray().copy()
            solver.solve(b, x)
            assert solver.getConvergedReason() > 0
            assert solver.getOperators()[0].handle != matrix.handle  # the scaled one
            assert np.array_equal(b.getArray(), given)
            assert _agree(x.getArray() * diagonal.getArray(), expected, 1e-10)

    _, scaled, repeated = _recorded(solve).info["notes"]
    assert "1 factorisation(s)" in scaled and "fields scaled" in scaled
    assert "1 factorisation(s)" in repeated and "margin" in repeated


@pytest.mark.parametrize(
    ("counts", "outcome"),
    [
        ([(35, 900)], "few"),
        ([(100, 900), (76, 900)], "no better"),
        ([(100, 900), (75, 900)], "scaled"),
    ],
)
def test_many_delayed_pivots(
    monkeypatch: pytest.MonkeyPatch, counts: list[tuple[int, int]], outcome: str
) -> None:
    """Scaled if that leaves far fewer pivots delayed; if not, the solution stays the same."""
    matrix, _ = _uneven(_matrix(), 2.0**-20)
    _, expected = _solve(_solver(matrix, retry=False))
    solver = _solver(matrix, retry=False)
    direct.retry_with_more_memory(solver, _halves(matrix))
    left = list(counts)
    monkeypatch.setattr(direct, "_delayed", lambda pc: left.pop(0) if left else (0, 900))

    def solve() -> None:
        for shift in (None, None, 0.5):  # the last one with new values
            if shift is not None:
                _uneven(_matrix(shift), 2.0**-20)[0].copy(matrix)
            reason, values = _solve(solver)
            assert reason > 0
            if shift is None and outcome != "scaled":
                assert _agree(values, expected)
            elif shift is None:
                assert _agree(values, expected, 1e-10)
        assert (solver.getOperators()[0].handle != matrix.handle) == (outcome == "scaled")

    notes = _recorded(solve).info["notes"][1:]
    assert not left
    assert len(notes) == (outcome == "scaled")
    assert all("1 factorisation(s) put off many pivots" in note for note in notes)


def test_a_matrix_singular_only_as_scaled(monkeypatch: pytest.MonkeyPatch) -> None:
    """The scales of the first matrix may not suit a later one: that is factorised as given."""
    matrix, _ = _uneven(_matrix(), 2.0**-20)
    solver = _solver(matrix, retry=False)
    direct.retry_with_more_memory(solver, _halves(matrix))
    counts = [(100, 900), (0, 900)]
    monkeypatch.setattr(direct, "_delayed", lambda pc: counts.pop(0) if counts else (100, 900))
    assert _solve(solver)[0] > 0
    assert solver.getOperators()[0].handle != matrix.handle
    _uneven(_matrix(0.5), 2.0**-20)[0].copy(matrix)
    _, expected = _solve(_solver(matrix, retry=False))
    given, errors = direct._state, [-10]
    monkeypatch.setattr(direct, "_state", lambda pc: (errors.pop(), 20) if errors else given(pc))
    for _ in range(2):
        b = matrix.createVecRight()
        b.setArray(np.arange(*matrix.getOwnershipRange()) % 7 + 1.0)
        x = b.duplicate()
        solver.solve(b, x)
        assert solver.getConvergedReason() > 0
        assert _agree(x.getArray(), expected)
        assert solver.getOperators()[0].handle == matrix.handle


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
