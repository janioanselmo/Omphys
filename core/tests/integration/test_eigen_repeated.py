"""Repeated eigenvalues: the eigensolver returns every copy.

Diagonal matrices, with the identity (and with zeros, as on the Dirichlet rows) for
``B``. A Krylov space built from one vector holds one direction of each eigenspace, so
without the second search copies are missed in favour of farther eigenvalues. For the
non-symmetric problem (ADR 0051), blocks with known eigenvalues, some complex, coupled so
that the vectors are far from orthogonal.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from typing import Any

import pytest

from omphys.application.ports.eigen import EigenProblem, EigenRequest

pytest.importorskip("dolfinx")

pytestmark = pytest.mark.integration

SIZE = 60
SPECTRUM = [1.0] * 3 + [2.0] + [3.0] * 5 + [5.0 + 0.5 * i for i in range(SIZE - 9)]


def _diagonal(values: list[float]) -> Any:
    from mpi4py import MPI
    from petsc4py import PETSc

    matrix = PETSc.Mat().createAIJ((SIZE, SIZE), nnz=1, comm=MPI.COMM_WORLD)
    for row in range(*matrix.getOwnershipRange()):
        matrix.setValue(row, row, values[row])
    matrix.assemble()
    return matrix


@pytest.mark.parametrize("count", [1, 2, 3, 4, 6, 9, 12])
def test_every_copy_is_found(count: int) -> None:
    from omphys.infrastructure.fenicsx.eigen import SlepcEigenSolver

    prescribed = [1.0 if i % 10 else 0.0 for i in range(SIZE)]  # rows with B = 0
    kept = sorted(v for v, w in zip(SPECTRUM, prescribed, strict=True) if w)
    for weight, exact in (([1.0] * SIZE, SPECTRUM), (prescribed, kept)):
        a, b = _diagonal(SPECTRUM), _diagonal(weight)
        found = SlepcEigenSolver().solve(a, b, EigenRequest(count, -1e-3, prefix="repeated_"))
        assert found.values == pytest.approx(exact[:count], rel=1e-8)
        assert max(found.residuals) < 1e-7
        for i, x in enumerate(found.vectors):  # independent: orthogonal in B
            product = b.createVecLeft()
            b.mult(x, product)
            size = x.dot(product)
            assert size > 0
            assert all(abs(y.dot(product)) < 1e-7 * size for y in found.vectors[:i])


def test_every_copy_of_a_load_factor_is_found() -> None:
    from omphys.infrastructure.fenicsx.eigen import SlepcEigenSolver

    ratios = [4.0, 4.0, -4.0, -4.0, 3.0, 3.0] + [1.0 / (1 + i) for i in range(SIZE - 6)]
    request = EigenRequest(6, 0.0, prefix="repeated_", problem=EigenProblem.BUCKLING)
    found = SlepcEigenSolver().solve(_diagonal(ratios), _diagonal([1.0] * SIZE), request)
    assert found.values == pytest.approx([-4.0, -4.0, 3.0, 3.0, 4.0, 4.0], rel=1e-8)


@pytest.mark.parametrize(
    ("options", "exact"),
    [
        ({"eps_target": "2.9", "st_shift": "2.9"}, [3.0] * 5),
        ({"eps_type": "lapack"}, SPECTRUM[:5]),
    ],
    ids=["another target", "another method"],
)
def test_the_options_given_are_followed(options: dict[str, str], exact: list[float]) -> None:
    from omphys.infrastructure.fenicsx.eigen import SlepcEigenSolver

    request = EigenRequest(5, -1e-3, prefix="repeated_", options=options)
    found = SlepcEigenSolver().solve(_diagonal(SPECTRUM), _diagonal([1.0] * SIZE), request)
    assert found.values == pytest.approx(exact, rel=1e-8)


def test_all_the_eigenvalues_there_are() -> None:
    """Nothing is left for the second search, which must end without an error."""
    from omphys.infrastructure.fenicsx.eigen import SlepcEigenSolver

    few = [1.0 if i < 5 else 0.0 for i in range(SIZE)]
    found = SlepcEigenSolver().solve(
        _diagonal(SPECTRUM), _diagonal(few), EigenRequest(5, -1e-3, prefix="repeated_")
    )
    assert found.values == pytest.approx(SPECTRUM[:5], rel=1e-8)


PAIRS = {4: 0.5, 6: 0.5, 9: 2.0}  # row of a 2 x 2 block: imaginary part of its eigenvalues
CARRIED = [1.0] * 3 + [2.0] + [3.0] * 6 + [4.0] * 2 + [5.0 + 0.5 * i for i in range(SIZE - 12)]


def _carried() -> Any:
    """A matrix with the eigenvalues of ``CARRIED`` and ``PAIRS``, each copy with its vector."""
    from mpi4py import MPI
    from petsc4py import PETSc

    entries = {(i, i): value for i, value in enumerate(CARRIED)}
    for row, size in PAIRS.items():
        entries[row, row + 1], entries[row + 1, row] = size, -size
        entries[row + 1, row + 1] = entries[row, row]
    for row in range(12):  # onto distinct eigenvalues only: no Jordan block
        entries[row, 14 + row] = 6.0
        entries[row, 15 + 2 * row] = -4.0
    matrix = PETSc.Mat().createAIJ((SIZE, SIZE), nnz=6, comm=MPI.COMM_WORLD)
    for (row, column), value in entries.items():
        if matrix.getOwnershipRange()[0] <= row < matrix.getOwnershipRange()[1]:
            matrix.setValue(row, column, value)
    matrix.assemble()
    return matrix


@pytest.mark.parametrize("count", [1, 2, 3, 4, 5, 6, 8, 10, 12])
def test_every_copy_of_a_non_symmetric_problem_is_found(count: int) -> None:
    import numpy as np

    from omphys.infrastructure.fenicsx.eigen import SlepcEigenSolver

    matrix, weight = _carried(), _diagonal([1.0] * SIZE)
    request = EigenRequest(count, -1e-3, prefix="copies_", problem=EigenProblem.NON_SYMMETRIC)
    found = SlepcEigenSolver().solve(matrix, weight, request)
    exact = [complex(v) for i, v in enumerate(CARRIED) if i not in PAIRS and i - 1 not in PAIRS]
    exact += [complex(CARRIED[row], s * w) for row, w in PAIRS.items() for s in (1, -1)]
    exact = sorted((complex(v.real, abs(v.imag)) for v in exact), key=lambda v: abs(v + 1e-3))
    values = [complex(v, abs(w)) for v, w in zip(found.values, found.imaginary, strict=True)]
    values.sort(key=lambda value: abs(value + 1e-3))
    assert sum(found.imaginary) == 0  # whole pairs
    assert len(values) in (count, count + 1)
    assert values == pytest.approx(exact[: len(values)], rel=1e-7)
    assert max(found.residuals) < 1e-7 and max(found.errors) < 1e-5
    vectors = np.array(
        [np.concatenate(x.getComm().tompi4py().allgather(x.array_r)) for x in found.vectors]
    )
    sizes = np.linalg.svd(vectors / np.linalg.norm(vectors, axis=1)[:, None], compute_uv=False)
    assert sizes[-1] > 1e-3  # independent


def test_all_the_eigenvalues_there_are_of_a_non_symmetric_problem() -> None:
    """The transposed problem is asked for more than there are, which must not fail."""
    from omphys.infrastructure.fenicsx.eigen import SlepcEigenSolver

    few = [1.0 if i < 4 else 0.0 for i in range(SIZE)]
    request = EigenRequest(3, -1e-3, prefix="few_", problem=EigenProblem.NON_SYMMETRIC)
    diagonal = [1.0, 2.0, 3.0, 4.0, *[1.0] * (SIZE - 4)]
    matrix = _diagonal(diagonal)
    found = SlepcEigenSolver().solve(matrix, _diagonal(few), request)
    assert found.values == pytest.approx([1.0, 2.0, 3.0], rel=1e-8)
    assert found.imaginary == (0.0,) * 3 and max(found.errors) < 1e-6
