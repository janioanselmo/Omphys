"""The eigensolvers repeat a factorisation that ran out of its estimated memory (``direct``).

The error is made with PETSc's option for the margin of MUMPS, below zero, on the Laplacian of
a square, ``lambda = 4 (sin^2(i pi / 2 (n + 1)) + sin^2(j pi / 2 (n + 1)))``.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from omphys.application.ports.eigen import EigenProblem, EigenRequest
from omphys.application.ports.simulation import SimulationError, SolveResult
from omphys.infrastructure.engine import single_threaded
from omphys.infrastructure.fenicsx import direct

pytest.importorskip("slepc4py")

pytestmark = pytest.mark.integration

SIDE = 30  # unknowns along each side of a square
PREFIX = "omphys_test_memory_"
SMALL = -70  # %, too small for this matrix, and enough after a few retries


def _exact(count: int) -> list[float]:
    sines = [4 * math.sin(i * math.pi / (2 * (SIDE + 1))) ** 2 for i in range(1, SIDE + 1)]
    return sorted(a + b for a in sines for b in sines)[:count]


def _matrices() -> tuple[Any, Any]:
    from petsc4py import PETSc

    size = (SIDE**2, SIDE**2)
    k = PETSc.Mat().createAIJ(size, nnz=5, comm=PETSc.COMM_WORLD)
    m = PETSc.Mat().createAIJ(size, nnz=1, comm=PETSc.COMM_WORLD)
    for row in range(*k.getOwnershipRange()):
        i, j = divmod(row, SIDE)
        k[row, row], m[row, row] = 4.0, 1.0
        for a, b in ((i - 1, j), (i + 1, j), (i, j - 1), (i, j + 1)):
            if 0 <= a < SIDE and 0 <= b < SIDE:
                k[row, a * SIDE + b] = -1.0
    k.assemble()
    m.assemble()
    return k, m


@contextmanager
def _freed(*matrices: Any) -> Iterator[None]:
    """Free the matrices at the end: PETSc must not leave it to Python's collector."""
    try:
        yield
    finally:
        for matrix in matrices:
            matrix.destroy()


def _undamped(problem: EigenProblem) -> list[float]:
    from omphys.infrastructure.fenicsx.eigen import SlepcEigenSolver

    k, m = _matrices()
    a, b = (m, k) if problem is EigenProblem.BUCKLING else (k, m)
    with _freed(k, m):
        pairs = SlepcEigenSolver().solve(
            a, b, EigenRequest(3, 0.0, prefix=PREFIX, problem=problem)
        )
    for vector in pairs.vectors:
        vector.destroy()
    if problem is EigenProblem.BUCKLING:  # M x = mu K x
        return sorted(1 / value for value in pairs.values)
    return [abs(value) for value in pairs.values]


def _damped() -> list[float]:
    """Return ``|lambda|^2`` with ``C = 0.1 M``: the eigenvalues of ``K``."""
    from omphys.infrastructure.fenicsx.eigen_quadratic import solve_quadratic

    k, m = _matrices()
    c = m.copy()
    c.scale(0.1)
    request = EigenRequest(3, 0.0, prefix=PREFIX, problem=EigenProblem.QUADRATIC)
    with _freed(k, c, m):
        return [abs(pair.value) ** 2 for pair in solve_quadratic(k, c, m, 4.0, request).pairs]


CASES: dict[str, tuple[str, Callable[[], list[float]]]] = {
    "symmetric": ("st_", lambda: _undamped(EigenProblem.SYMMETRIC_DEFINITE)),
    "buckling": ("st_", lambda: _undamped(EigenProblem.BUCKLING)),
    "non-symmetric": ("st_", lambda: _undamped(EigenProblem.NON_SYMMETRIC)),
    "damped": ("st_", _damped),
}


@pytest.fixture(params=CASES)
def case(request: pytest.FixtureRequest) -> Iterator[Callable[[], list[float]]]:
    """The solve of each eigensolver, with an estimate that is too small."""
    from petsc4py import PETSc

    part, solve = CASES[request.param]
    option = f"{PREFIX}{part}mat_mumps_icntl_14"
    database = PETSc.Options()
    database.setValue(option, SMALL)
    with single_threaded():
        yield solve
    database.delValue(option)


def test_the_retry(case: Callable[[], list[float]]) -> None:
    found: list[float] = []

    def solve() -> SolveResult:
        found.extend(case())
        return SolveResult((), (), {})

    [note] = direct.direct_solves(solve).info["notes"]
    assert "needed more memory than estimated" in note
    assert found == pytest.approx(_exact(3), rel=1e-8)


def test_without_enough_retries_the_error_says_why(
    case: Callable[[], list[float]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(direct, "RETRIES", 0)

    def solve() -> SolveResult:
        case()
        return SolveResult((), (), {})

    with pytest.raises(SimulationError, match=r"needed more than 0\.3 times the memory"):
        direct.direct_solves(solve)
