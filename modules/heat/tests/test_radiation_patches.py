"""Agglomerated patches and the radiosity solver of many patches (ADR 0022, PR 5)."""

from __future__ import annotations

import math

import pytest

np = pytest.importorskip("numpy")

from omphys_heat.infrastructure.radiation import (  # noqa: E402
    RadiositySolver,
    SurfaceMesh,
    agglomerate,
    compute_view_factors,
    correct_view_factors,
    irradiation,
)
from omphys_heat.infrastructure.radiation.radiosity import gmres  # noqa: E402


def _square_grid(n: int, side: float = 1.0) -> np.ndarray:
    """Triangles of the square ``[0, side]^2`` at z = 0, normal +z: shape (2 n², 3, 3)."""
    h = side / n
    tris = []
    for i in range(n):
        for j in range(n):
            a = (i * h, j * h, 0.0)
            b = ((i + 1) * h, j * h, 0.0)
            c = ((i + 1) * h, (j + 1) * h, 0.0)
            d = (i * h, (j + 1) * h, 0.0)
            tris += [(a, b, c), (a, c, d)]
    return np.array(tris)


def _circle(n: int, radius: float = 1.0) -> np.ndarray:
    """Segments of a circle, listed counterclockwise (normal inwards in 2D)."""
    t = np.linspace(0.0, 2 * math.pi, n + 1)
    p = radius * np.stack([np.cos(t), np.sin(t)], axis=1)
    return np.stack([p[:-1], p[1:]], axis=1)


def test_patches_are_no_larger_than_the_size_and_cover_every_facet() -> None:
    coords = _square_grid(8)
    patches = agglomerate(coords, np.zeros(len(coords), dtype=np.int64), 0.25)
    assert sorted(set(patches.tolist())) == list(range(patches.max() + 1))
    for p in range(patches.max() + 1):
        members = coords[patches == p]
        assert np.ptp(members.reshape(-1, 3), axis=0).max() <= 0.25 + 1e-12
    assert patches.max() + 1 == 16  # 4 x 4 squares of side 0.25


def test_patches_never_cross_groups_and_one_large_size_gives_one_patch_per_group() -> None:
    shifted = _square_grid(4) + np.array([0.0, 0.0, 1.0])
    coords = np.concatenate([_square_grid(4), shifted])
    groups = np.repeat([0, 1], len(coords) // 2)
    patches = agglomerate(coords, groups, 10.0)
    assert set(patches[groups == 0].tolist()) == {0}
    assert set(patches[groups == 1].tolist()) == {1}


def test_a_curved_surface_is_split_by_the_spread_of_its_normals() -> None:
    patches = agglomerate(_circle(48), np.zeros(48, dtype=np.int64), 100.0)
    # a large size alone would give one patch; 30 degrees around the mean normal: at
    # least 360 / 60 = 6 patches
    assert patches.max() + 1 >= 6
    assert patches.max() + 1 <= 16


def test_patches_do_not_depend_on_the_numbering_of_the_facets() -> None:
    coords = _square_grid(6)
    groups = (coords.mean(axis=1)[:, 0] > 0.5).astype(np.int64)
    first = agglomerate(coords, groups, 0.3)
    rng = np.random.default_rng(3)
    order = rng.permutation(len(coords))
    second = agglomerate(coords[order], groups[order], 0.3)
    assert np.array_equal(second, first[order])


def test_agglomerate_refuses_a_size_that_is_not_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        agglomerate(_square_grid(2), np.zeros(8, dtype=np.int64), 0.0)


def _enclosure(n: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Corrected factors, ambient factors and areas of a circle of ``n`` segments, open."""
    coords = _circle(n)
    mesh = SurfaceMesh(coords.reshape(-1, 2), np.arange(2 * n).reshape(n, 2), np.arange(n))
    corrected = correct_view_factors(compute_view_factors(mesh), closed=True)
    return corrected.factors, corrected.ambient_factors, corrected.areas


@pytest.mark.parametrize("direct", [True, False])
def test_the_solver_matches_the_dense_balance_and_its_derivative(direct: bool) -> None:
    factors, ambient, areas = _enclosure(40)
    n = areas.size
    rng = np.random.default_rng(7)
    eps = rng.uniform(0.1, 0.9, n)
    ambient = np.full(n, 0.05)  # partly open, to exercise the ambient term
    factors = factors * 0.95
    e_amb = np.full(n, 400.0)
    solver = RadiositySolver(factors, ambient, eps, areas, e_amb, direct=direct)
    assert solver.direct is direct
    emitted = rng.uniform(1e3, 5e4, n)
    expected = irradiation(factors, ambient, eps, emitted, e_amb)
    assert np.allclose(solver.irradiation(emitted), expected, rtol=1e-11, atol=1e-9)
    # K = -M^-1 F diag(1/A), and its transpose
    m = np.eye(n) - factors * (1 - eps)[None, :]
    k = -np.linalg.solve(m, factors) / areas[None, :]
    y = rng.normal(size=n)
    assert np.allclose(solver.coupling(y), k @ y, rtol=1e-10, atol=1e-12)
    assert np.allclose(solver.coupling(y, transpose=True), k.T @ y, rtol=1e-10, atol=1e-12)
    if not direct:
        assert solver.iterations > 0


def test_gmres_solves_a_nonsymmetric_system_and_reports_failure() -> None:
    rng = np.random.default_rng(5)
    a = np.eye(60) + 0.3 * rng.normal(size=(60, 60)) / math.sqrt(60)
    b = rng.normal(size=60)
    x, iterations = gmres(lambda v: a @ v, b, 1e-12, restart=10)
    assert np.linalg.norm(a @ x - b) < 1e-11 * np.linalg.norm(b)
    assert iterations > 10  # restarted
    with pytest.raises(np.linalg.LinAlgError, match="did not converge"):
        gmres(lambda v: a @ v, b, 1e-12, restart=2, max_iterations=3)
    zero, none = gmres(lambda v: a @ v, np.zeros(60), 1e-12)
    assert none == 0 and not zero.any()
