"""Damped modes ``(lambda^2 M + lambda C + K) u = 0`` against a dense solve (ADR 0051).

The matrices are those of a bar of linear elements (steel, 1 m), alone or repeated, with rows
of constrained degrees of freedom as the assembly leaves them: 1 in ``K``, nothing in ``C``
and ``M``. The reference is numpy's, of the reversed problem ``mu = 1 / lambda``, which takes
a singular ``M``.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pytest

from omphys.application.ports.eigen import EigenProblem, EigenRequest

pytestmark = pytest.mark.integration

CELLS = 40
YOUNG, DENSITY = 2e11, 7800.0


def _bar(cells: int = CELLS, *, held: bool = True) -> tuple[Any, Any]:
    h = 1 / cells
    k, m = np.zeros((2, cells + 1, cells + 1))
    for e in range(cells):
        at = np.ix_([e, e + 1], [e, e + 1])
        k[at] += YOUNG / h * np.array([[1, -1], [-1, 1]])
        m[at] += DENSITY * h / 6 * np.array([[2, 1], [1, 2]])
    return (k[1:, 1:], m[1:, 1:]) if held else (k, m)


def _petsc(matrix: Any) -> Any:
    from mpi4py import MPI
    from petsc4py import PETSc

    size = len(matrix)
    out = PETSc.Mat().createAIJ([size, size], nnz=size, comm=MPI.COMM_SELF)
    for i in range(size):
        out.setValue(i, i, matrix[i, i])
        for j in np.flatnonzero(matrix[i]):
            out.setValue(i, int(j), matrix[i, j])
    out.assemble()
    return out


def _constrained(matrix: Any, rows: int, diagonal: float) -> Any:
    out = np.zeros((len(matrix) + rows,) * 2)
    out[:rows, :rows] = diagonal * np.eye(rows)
    out[rows:, rows:] = matrix
    return out


def _solve(k: Any, c: Any, m: Any, modes: int, rows: int = 2) -> Any:
    from omphys.infrastructure.fenicsx.eigen import diagonal_ratio
    from omphys.infrastructure.fenicsx.eigen_quadratic import (
        solve_quadratic,
        stiffness_is_singular,
    )

    kk, cc, mm = (_petsc(_constrained(x, rows, d)) for x, d in ((k, 1.0), (c, 0.0), (m, 0.0)))
    ratio = diagonal_ratio(kk, mm)
    try:
        if stiffness_is_singular(kk, mm, ratio, "test_"):
            return None
        request = EigenRequest(modes, 0.0, prefix="test_", problem=EigenProblem.QUADRATIC)
        return solve_quadratic(kk, cc, mm, ratio, request)
    finally:
        for matrix in (kk, cc, mm):
            matrix.destroy()


def _dense(k: Any, c: Any, m: Any, modes: int) -> Any:
    """Smallest ``|lambda|``, one of each conjugate pair."""
    size, scale = len(k), math.sqrt(np.linalg.norm(k) / np.linalg.norm(m))
    inverse = np.linalg.inv(k)
    zero, one = np.zeros((size, size)), np.eye(size)
    mu = np.linalg.eigvals(
        np.block([[-inverse @ c * scale, -inverse @ m * scale**2], [one, zero]])
    )
    found = scale / mu[abs(mu) > 1e-7 * abs(mu).max()]
    return np.array(sorted(found[found.imag >= 0], key=abs)[:modes])


def _slowest(k: Any, m: Any) -> float:
    return math.sqrt(np.linalg.eigvals(np.linalg.solve(m, k)).real.min())


def _dashpot(k: Any, m: Any) -> Any:
    c = np.zeros_like(k)
    c[-1, -1] = 0.3 * math.sqrt(YOUNG * DENSITY)
    return c


def _half(k: Any, m: Any) -> Any:
    c = 5000 * m
    c[: len(c) // 2] = 0
    c[:, : len(c) // 2] = 0
    return c


DAMPINGS = {
    "none": lambda k, m: 0 * m,
    "rayleigh": lambda k, m: 100 * m + 1e-6 * k,
    "dashpot": _dashpot,
    "half": _half,
    "overdamped first mode": lambda k, m: 3 * _slowest(k, m) * m,
    "overdamped fast modes": lambda k, m: 1e-4 * k,
    "every mode overdamped": lambda k, m: 1e-3 * k,
}


@pytest.mark.parametrize("name", DAMPINGS)
def test_the_modes_are_those_of_a_dense_solve(name: str) -> None:
    k, m = _bar()
    c = DAMPINGS[name](k, m)
    exact = _dense(k, c, m, 6)
    solved = _solve(k, c, m, 6)
    found = np.array([pair.value for pair in solved.pairs])
    off = abs(found - exact) / abs(exact)
    print(f"{name}: {found[:2]}, off by {off.max():.1e}")
    assert off.max() < 1e-7
    assert all(abs(a - b) <= max(p.error, 1e-9 * abs(b)) for a, b, p in
               zip(found, exact, solved.pairs, strict=True))  # fmt: skip
    assert solved.complete and not solved.left_out


@pytest.mark.parametrize("copies", [2, 3])
def test_every_copy_of_a_repeated_mode_is_found(copies: int) -> None:
    k, m = _bar(15)
    for damping in (30 * m + 1e-6 * k, 2.5e4 * m):  # oscillating, and with real eigenvalues
        one = _dense(k, damping, m, 3)
        solved = _solve(*(np.kron(np.eye(copies), x) for x in (k, damping, m)), 2 * copies)
        found = [pair.value for pair in solved.pairs]
        assert found == pytest.approx(np.repeat(one, copies)[: 2 * copies], rel=1e-8)
        for start in (0, copies):
            group = np.array([p.vector for p in solved.pairs[start : start + copies]])
            assert np.linalg.svd(group, compute_uv=False).min() > 0.1  # independent


def test_critical_damping_is_solved_and_said_to_be_ill_conditioned() -> None:
    k, m = _bar()
    slowest = _slowest(k, m)
    solved = _solve(k, 2 * slowest * m, m, 1)
    [pair] = solved.pairs
    assert abs(pair.value + slowest) < 1e-5 * slowest
    assert pair.error > 1e-6 * slowest  # against 1e-10 elsewhere


def test_an_indefinite_stiffness_gives_a_growing_mode() -> None:
    k, m = _bar()
    slowest = _slowest(k, m)
    moved, c = k - 4 * slowest**2 * m, 100 * m
    solved = _solve(moved, c, m, 4)
    found = [pair.value for pair in solved.pairs]
    assert found == pytest.approx(_dense(moved, c, m, 4), rel=1e-8)
    rate = -50 + math.sqrt(50**2 + 3 * slowest**2)
    assert found[0] == pytest.approx(rate, rel=1e-8)


@pytest.mark.parametrize("name", ["none", "of the mass", "of the stiffness"])
@pytest.mark.parametrize("unit", [1.0, 1e-9])
def test_a_free_body_is_recognised_in_any_unit(name: str, unit: float) -> None:
    k, m = _bar(held=False)
    k, m = unit * k, m / unit  # eigenvalues 1e-9 times as large: slower than one an hour
    c = {"none": 0 * m, "of the mass": 100 * m, "of the stiffness": 1e-6 * k}[name]
    assert _solve(k, c, m, 3) is None


@pytest.mark.parametrize("softness", [1e-4, 1e-6, 1e-8, 1e-9])
def test_a_softly_held_body_keeps_its_slow_mode(softness: float) -> None:
    k, m = _bar(held=False)
    spring = softness * k[0, 0]
    k[0, 0] += spring
    mass = DENSITY
    slow = math.sqrt(spring / mass)
    ratio = 0.05
    solved = _solve(k, 2 * ratio * slow * m, m, 3)
    first = solved.pairs[0]
    exact = slow * complex(-ratio, math.sqrt(1 - ratio**2))
    assert len(solved.pairs) == 3
    # the bar is rigid beside the spring but for spring / (E A / L) = 40 softness
    assert abs(first.value - exact) < max(40 * softness, 1e-4) * slow
    assert first.error < 1e-3 * slow


def test_a_small_problem_gives_the_modes_it_has() -> None:
    solved = _solve(np.array([[4.0]]), np.array([[0.4]]), np.array([[1.0]]), 6, rows=1)
    [pair] = solved.pairs
    assert pair.value == pytest.approx(complex(-0.2, math.sqrt(4 - 0.04)), rel=1e-12)
