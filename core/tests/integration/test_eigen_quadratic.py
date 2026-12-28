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
from omphys.application.ports.simulation import SimulationError, SolveResult
from omphys.infrastructure.fenicsx.direct import direct_solves

pytest.importorskip("slepc4py")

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
    out = PETSc.Mat().createAIJ([size, size], nnz=size, comm=MPI.COMM_WORLD)
    for i in range(*out.getOwnershipRange()):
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


def _solve(k: Any, c: Any, m: Any, modes: int, rows: int = 2, around: float = 0.0) -> Any:
    from omphys.infrastructure.fenicsx.eigen import diagonal_ratio
    from omphys.infrastructure.fenicsx.eigen_quadratic import solve_quadratic

    kk, cc, mm = (_petsc(_constrained(x, rows, d)) for x, d in ((k, 1.0), (c, 0.0), (m, 0.0)))
    ratio = diagonal_ratio(kk, mm)
    try:
        request = EigenRequest(modes, around, prefix="test_", problem=EigenProblem.QUADRATIC)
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


def _check_copies(solved: Any, exact: Any, copies: int) -> None:
    """Two eigenvalues, every copy of each, with orthogonal vectors that solve the problem."""
    from mpi4py import MPI

    found = [pair.value for pair in solved.pairs]
    assert found == pytest.approx(np.repeat(exact, copies), rel=1e-8)
    assert max(pair.residual for pair in solved.pairs) < 1e-7
    for start in (0, copies):
        group = np.array([p.vector for p in solved.pairs[start : start + copies]])
        products = MPI.COMM_WORLD.allreduce(group.conj() @ group.T)
        assert abs(products - np.eye(copies)).max() < 1e-10


@pytest.mark.parametrize("seed", [1, 7, 20])
@pytest.mark.parametrize("copies", [2, 3])
def test_every_copy_of_a_repeated_mode_is_found(
    copies: int, seed: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("omphys.infrastructure.fenicsx.eigen_quadratic.SEED", seed)
    k, m = _bar(15)
    for damping in (30 * m + 1e-6 * k, 2.5e4 * m):  # oscillating, and with real eigenvalues
        solved = _solve(*(np.kron(np.eye(copies), x) for x in (k, damping, m)), 2 * copies)
        _check_copies(solved, _dense(k, damping, m, 3)[:2], copies)


def test_a_field_with_small_coefficients() -> None:
    """The 1 of the constrained rows is then the largest entry of ``K``."""
    k, m = _bar()
    c = _dashpot(k, m)
    solved = _solve(1e-18 * k, 1e-9 * c, m, 6)
    exact = 1e-9 * _dense(k, c, m, 6)
    assert [p.value for p in solved.pairs] == pytest.approx(exact, rel=1e-8, abs=0)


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


def _nearest(k: Any, c: Any, m: Any, around: float, modes: int) -> Any:
    """Return the eigenvalues closest to ``i around``, one of each pair, by ``|lambda|``."""
    everything = _dense(k, c, m, 2 * len(k))
    chosen = sorted(everything, key=lambda value: abs(value - 1j * around))[:modes]
    return np.array(sorted(chosen, key=abs))


@pytest.mark.parametrize("name", DAMPINGS)
@pytest.mark.parametrize("place", [0.5, 2.9, 10.2])
def test_the_modes_around_a_frequency(name: str, place: float) -> None:
    k, m = _bar()
    c = DAMPINGS[name](k, m)
    around = place * math.pi * math.sqrt(YOUNG / DENSITY)
    exact = _nearest(k, c, m, around, 4)
    solved = _solve(k, c, m, 4, around=around)
    found = np.array([pair.value for pair in solved.pairs])
    if name.startswith("overdamped fast") or name.startswith("every"):
        # real eigenvalues crowd at -1 / b_K there: what is given is true to its error
        everything = _dense(k, c, m, 2 * len(k))
        for pair in solved.pairs:
            off = abs(everything - pair.value).min()
            assert off <= max(pair.error, 1e-7 * abs(pair.value))
        return
    off = abs(found - exact) / abs(exact)
    print(f"{name} around {place}: {found[:2]}, off by {off.max():.1e}")
    assert off.max() < 1e-7
    assert solved.complete and not solved.left_out


def test_a_part_without_mass_around_a_frequency() -> None:
    k, m = _bar()
    half = len(k) // 2
    m[:half], m[:, :half] = 0, 0
    c = 100 * m
    around = 5.0 * math.pi * math.sqrt(YOUNG / DENSITY)
    exact = _nearest(k, c, m, around, 3)
    solved = _solve(k, c, m, 3, around=around)
    assert [pair.value for pair in solved.pairs] == pytest.approx(exact, rel=1e-7)


def test_copies_around_a_frequency_are_found() -> None:
    k, m = _bar(15)
    c = 30 * m + 1e-6 * k
    around = 2.4 * math.pi * math.sqrt(YOUNG / DENSITY)
    one = _nearest(k, c, m, around, 2)
    solved = _solve(*(np.kron(np.eye(3), x) for x in (k, c, m)), 6, around=around)
    _check_copies(solved, one, 3)


def test_the_factorisation_around_a_frequency_is_repeated() -> None:
    """With an estimate of the memory that is too small (``direct``)."""
    from petsc4py import PETSc

    k, m = _bar(60)
    c = 30 * m
    around = 2.4 * math.pi * math.sqrt(YOUNG / DENSITY)
    exact = [pair.value for pair in _solve(k, c, m, 2, around=around).pairs]
    found: list[complex] = []

    def solve() -> SolveResult:
        found.extend(pair.value for pair in _solve(k, c, m, 2, around=around).pairs)
        return SolveResult((), (), {})

    option = "test_shift_mat_mumps_icntl_14"
    PETSc.Options().setValue(option, -70)
    try:
        [note] = direct_solves(solve).info["notes"]
    finally:
        PETSc.Options().delValue(option)
    assert "needed more memory than estimated" in note
    assert found == pytest.approx(exact, rel=1e-8)


@pytest.mark.parametrize("failures", [1, 3])
def test_a_search_that_fails_in_lapack_starts_again(failures: int) -> None:
    """Seen once in 20 seeds with three equal bars on two processes."""
    from petsc4py import PETSc

    from omphys.infrastructure.fenicsx.eigen_quadratic import _search

    class Solver:
        solves = 0

        def setInitialSpace(self, start: Any) -> None:  # noqa: N802 - the name in SLEPc
            self.start = start

        def solve(self) -> None:
            self.solves += 1
            if self.solves <= failures:
                raise PETSc.Error(76)

    solver, start = Solver(), PETSc.Vec().createMPI(4)
    random = PETSc.Random().create()
    if failures < 3:
        _search(solver, start, random)
        assert solver.solves == failures + 1
    else:
        with pytest.raises(PETSc.Error):
            _search(solver, start, random)
    del solver.start
    start.destroy()
    random.destroy()


class _FailsOnce:
    """A SLEPc solver that reports a LAPACK error (76) after some of its solves."""

    def __init__(self, solver: Any, failing: int) -> None:
        self.solver, self.failing, self.solves = solver, failing, 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self.solver, name)

    def solve(self) -> None:
        from petsc4py import PETSc

        self.solver.solve()
        self.solves += 1
        if self.solves == self.failing:
            raise PETSc.Error(76)


@pytest.mark.parametrize("around", [0.0, 1.5])
def test_the_modes_after_a_failure_in_lapack(
    around: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same solver starts again from another vector: three equal bars, no copy lost."""
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx import eigen_quadratic

    search, failed = eigen_quadratic._search, []

    def failing(solver: Any, start: Any, random: Any) -> None:
        failed.append(_FailsOnce(solver, 1))
        search(failed[-1], start, random)

    k, m = _bar()
    target = around * math.pi / 2 * math.sqrt(YOUNG / DENSITY)
    copies = [np.kron(np.eye(3), x) for x in (k, 60 * m, m)]
    exact = [pair.value for pair in _solve(*copies, 3, around=target).pairs]
    monkeypatch.setattr(eigen_quadratic, "_search", failing)
    solved = _solve(*copies, 3, around=target)
    assert failed and all(solver.solves == 2 for solver in failed)
    assert solved.complete
    assert [pair.value for pair in solved.pairs] == pytest.approx(exact, rel=1e-10)
    vectors = np.array([pair.vector for pair in solved.pairs])
    products = MPI.COMM_WORLD.allreduce(vectors.conj() @ vectors.T)
    assert abs(products - np.eye(3)).max() < 1e-10


@pytest.mark.parametrize("failing", [1, 2])
def test_a_failure_without_symmetry_stops_the_run(
    failing: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """There is no second start there, and no mode is given: the search of copies counts too."""
    from collections.abc import Iterator
    from contextlib import contextmanager

    from omphys.infrastructure.fenicsx import eigen_nonsymmetric

    configured = eigen_nonsymmetric.configured

    @contextmanager
    def fails(*given: Any) -> Iterator[Any]:
        with configured(*given) as eps:
            yield _FailsOnce(eps, failing)

    k, m = _bar()
    a, b = _petsc(k), _petsc(m)
    monkeypatch.setattr(eigen_nonsymmetric, "configured", fails)
    try:
        with pytest.raises(SimulationError, match=r"eigensolver failed \(PETSc error 76\)"):
            eigen_nonsymmetric.solve_nonsymmetric(a, b, EigenRequest(2, -1.0))
    finally:
        a.destroy()
        b.destroy()


FREE = {
    "none": lambda k, m: 0 * m,
    "of the mass": lambda k, m: 100 * m,
    "of the stiffness": lambda k, m: 1e-6 * k,
    "dashpot": _dashpot,
    "half": _half,
}


def _moving(k: Any, c: Any, m: Any, still: float) -> list[complex]:
    """Return the eigenvalues above ``still``, one of each pair, where ``K`` may be singular."""
    size, inverse = len(k), np.linalg.inv(m)
    scale = math.sqrt(np.linalg.norm(k) / np.linalg.norm(m))
    zero, one = np.zeros((size, size)), np.eye(size)
    first = np.block([[zero, one], [-inverse @ k / scale**2, -inverse @ c / scale]])
    values = scale * np.linalg.eigvals(first)
    return sorted((v for v in values if v.imag >= 0 and abs(v) > still), key=abs)


@pytest.mark.parametrize("name", FREE)
@pytest.mark.parametrize("unit", [1.0, 1e-9])
@pytest.mark.parametrize("bodies", [1, 2])
def test_a_free_body(name: str, unit: float, bodies: int) -> None:
    """One zero for each body, and none of the pairs that rounding makes of a double one."""
    k, m = _bar(20, held=False)
    c = unit * FREE[name](k, m)  # with every lambda 1e-9 times as large: slower than one an hour
    k = unit**2 * k
    fastest = math.sqrt(abs(np.linalg.eigvals(np.linalg.solve(m, k))).max())
    exact = _moving(k, c, m, 1e-6 * fastest)[:4]
    solved = _solve(*(np.kron(np.eye(bodies), x) for x in (k, c, m)), 5 * bodies)
    found = [pair.value for pair in solved.pairs]
    print(f"{name}, {bodies}: {found}")
    assert found[:bodies] == [0] * bodies and all(found[bodies:])
    assert found[bodies:] == pytest.approx(np.repeat(exact, bodies), rel=1e-6, abs=0)
    assert solved.complete


def test_a_free_body_with_hardly_any_damping_is_refused() -> None:
    k, m = _bar(held=False)
    with pytest.raises(SimulationError, match="too slowly to tell"):
        _solve(k, 1e-3 * m, m, 3)


@pytest.mark.parametrize("seed", [1, 7, 20])
def test_a_free_body_slowly_damped_has_its_decay(
    seed: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``-2`` and ``-1 +- i w`` with ``w`` = 15900: the decay is 1e-7 of the fastest frequency."""
    monkeypatch.setattr("omphys.infrastructure.fenicsx.eigen_quadratic.SEED", seed)
    k, m = _bar(held=False)
    solved = _solve(k, 2 * m, m, 3)
    rigid, decay, first = solved.pairs
    squares = np.sort(np.linalg.eigvals(np.linalg.solve(m, k)).real)
    exact = complex(-1, math.sqrt(squares[1] - 1))
    assert rigid.value == 0
    assert abs(decay.value + 2) <= decay.error < 1e-3
    # what is reported covers the error, and stays near the rounding of K, about 1e-10 of it
    assert abs(first.value - exact) <= first.error < 1e-9 * abs(exact)
    # the rounding of K moves the frequency only: the decay has more digits
    assert first.value.real == pytest.approx(-1, abs=1e-8)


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
