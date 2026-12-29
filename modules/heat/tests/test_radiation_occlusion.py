"""Occlusion (hybrid view factors) and axisymmetric rings (ADR 0022, PR 2: verification 3, 4).

Exact references: Howell C-11 (parallel rectangles) and C-41 (coaxial disks); concentric
spheres ``F_12 = 1``, ``F_21 = (r_1 / r_2)²``; crossed strings wrapped around a corner
for a concave 2D cavity (Modest, ch. 4).
"""

from __future__ import annotations

import numpy as np
import pytest

from omphys_heat.infrastructure.radiation import (
    SurfaceMesh,
    ViewFactorSettings,
    compute_axisymmetric_view_factors,
    compute_view_factors,
    correct_view_factors,
    revolve,
    view_factor_key,
)
from omphys_heat.infrastructure.radiation.canonical import cache_key, canonicalize
from omphys_heat.infrastructure.radiation.occlusion import (
    BoundingVolumeHierarchy,
    flat_ray_ends,
    potential_blockers,
)
from omphys_heat.infrastructure.radiation.shapes import merge, polyline, rectangle, sphere
from omphys_heat.infrastructure.radiation.surfaces import facet_normals


def parallel_rectangles(a: float, b: float, c: float) -> float:
    """Howell C-11: aligned parallel rectangles a x b at distance c."""
    x, y = a / c, b / c
    return float(
        2
        / (np.pi * x * y)
        * (
            np.log(np.sqrt((1 + x * x) * (1 + y * y) / (1 + x * x + y * y)))
            + x * np.sqrt(1 + y * y) * np.arctan(x / np.sqrt(1 + y * y))
            + y * np.sqrt(1 + x * x) * np.arctan(y / np.sqrt(1 + x * x))
            - x * np.arctan(x)
            - y * np.arctan(y)
        )
    )


def coaxial_disks(r1: float, r2: float, h: float) -> float:
    """Howell C-41: from the disk of radius r1 to the coaxial one of radius r2."""
    big_r1, big_r2 = r1 / h, r2 / h
    x = 1 + (1 + big_r2**2) / big_r1**2
    return float(0.5 * (x - np.sqrt(x * x - 4 * (big_r2 / big_r1) ** 2)))


def _plates() -> tuple[SurfaceMesh, SurfaceMesh]:
    """Plates [-1, 1]² at z = 0 (facing up) and z = 1 (facing down), x = 0 a mesh line."""
    lower = rectangle([-1, -1, 0], [2, 0, 0], [0, 2, 0], 4, 2)
    upper = rectangle([-1, -1, 1], [0, 2, 0], [2, 0, 0], 2, 4)
    return lower, upper


def test_a_plate_between_blocks_the_view_entirely() -> None:
    lower, upper = _plates()
    shield = rectangle([-2, -2, 0.5], [4, 0, 0], [0, 4, 0], 1, 1)  # faces up, blocks both ways
    vf = compute_view_factors(merge(lower, upper, shield))
    assert vf.occluded
    assert vf.factors[0, 1] == 0.0
    assert vf.factors[0, 2] == 0.0  # the lower plate sees only the shield's back
    assert vf.factors[1, 2] > 0.0  # the upper plate sees its front


def test_a_wall_halves_the_view_to_the_closed_form() -> None:
    # A double-sided wall in the plane x = 0 between the plates: each half of a plate sees
    # only the half of the other above it, two aligned 1 x 2 rectangles at distance 1.
    lower, upper = _plates()
    side_a = rectangle([0, -1.5, 0], [0, 3, 0], [0, 0, 1], 2, 2)  # normal -x
    side_b = rectangle([0, -1.5, 0], [0, 0, 1], [0, 3, 0], 2, 2)  # normal +x
    unblocked = compute_view_factors(merge(lower, upper))
    assert unblocked.factors[0, 1] == pytest.approx(parallel_rectangles(2, 2, 1), abs=1e-6)
    blocked = compute_view_factors(merge(lower, upper, side_a, side_b))
    assert blocked.factors[0, 1] == pytest.approx(parallel_rectangles(1, 2, 1), abs=1e-6)
    hybrid = compute_view_factors(
        merge(lower, upper, side_a, side_b), ViewFactorSettings(method="hybrid")
    )
    np.testing.assert_allclose(hybrid.exchange_areas, blocked.exchange_areas, atol=1e-15)
    ignored = compute_view_factors(
        merge(lower, upper, side_a, side_b), ViewFactorSettings(method="unobstructed")
    )
    assert ignored.factors[0, 1] == pytest.approx(unblocked.factors[0, 1], abs=1e-12)
    assert not ignored.occluded


def test_concave_planar_cavity_matches_strings_around_the_corner() -> None:
    # L-shaped cavity, counterclockwise; the corner (1, 1) hides part of the top from the
    # bottom. Strings: crossed |a c| + |b d|, uncrossed |a d| + (|b corner| + |corner c|).
    corners = [[0, 0], [2, 0], [2, 1], [1, 1], [1, 2], [0, 2]]
    a, b, c, d = map(np.array, ([0.0, 0.0], [2.0, 0.0], [1.0, 2.0], [0.0, 2.0]))
    n = np.linalg.norm
    exact = (n(a - c) + n(b - d) - n(a - d) - (n(b - [1, 1]) + n([1, 1] - c))) / 2 / 2
    errors = []
    sums = []
    for divisions in (4, 16):
        mesh = polyline(corners, divisions, closed=True)
        vf = compute_view_factors(mesh)
        assert vf.occluded
        errors.append(abs(vf.factors[0, 4] - exact))
        sums.append(np.abs(vf.row_sums - 1).max())
    assert errors[1] < errors[0] and errors[1] < 2e-3
    assert sums[1] < sums[0] and sums[1] < 5e-3  # occlusion closes the enclosure
    blind = compute_view_factors(
        polyline(corners, 4, closed=True), ViewFactorSettings(method="unobstructed")
    )
    assert blind.row_sums.max() > 1.05  # seeing through the corner overcounts
    corrected = correct_view_factors(blind, closed=False)
    assert corrected.negative_ambient  # the correction reports it


def test_concentric_spheres_in_3d() -> None:
    inner, outer = sphere(0.5, 1), sphere(1.0, 1, inward=True)
    vf = compute_view_factors(merge(inner, outer))
    f = vf.factors
    assert vf.occluded
    assert f[0, 0] == 0.0  # a convex surface does not see itself
    assert f[0, 1] == pytest.approx(1.0, abs=1e-5)
    # F_21 = A_1 / A_2 by reciprocity; (r1/r2)² = 0.25 up to the faceting.
    assert f[1, 0] == pytest.approx(vf.areas[0] / vf.areas[1], abs=1e-6)
    assert f[1, 0] == pytest.approx(0.25, abs=1e-6)
    # 16 rays per pair estimate the partial visibility of the outer facets to each
    # other; the closure error is what the correction removes (and reports).
    assert f[1].sum() == pytest.approx(1.0, abs=2e-3)


def _semicircle(radius: float, n: int, outward: bool) -> np.ndarray:
    """Points of a meridian, ordered so the radiating side is outward or inward."""
    ang = np.linspace(-np.pi / 2, np.pi / 2, n + 1)
    pts = np.stack([radius * np.cos(ang), radius * np.sin(ang)], axis=1)
    return pts[::-1] if outward else pts


def _two_polylines(p: np.ndarray, q: np.ndarray) -> SurfaceMesh:
    n, m = len(p) - 1, len(q) - 1
    seg = [[i, i + 1] for i in range(n)] + [[n + 1 + i, n + 2 + i] for i in range(m)]
    return SurfaceMesh(np.concatenate([p, q]), np.array(seg), np.array([0] * n + [1] * m))


def test_axisymmetric_concentric_spheres_match_the_closed_forms() -> None:
    mesh = _two_polylines(_semicircle(0.5, 8, True), _semicircle(1.0, 8, False))
    vf = compute_axisymmetric_view_factors(mesh, sectors=16)
    f = vf.factors
    assert vf.occluded
    assert f[0, 1] == pytest.approx(1.0, abs=1e-4)
    assert f[1, 0] == pytest.approx(0.25, abs=1e-3)  # faceting of the meridian and sectors
    assert f[1].sum() == pytest.approx(1.0, abs=2e-3)
    # Rows of one sector: reciprocity holds to the quadrature (the correction symmetrises).
    np.testing.assert_allclose(vf.exchange_areas, vf.exchange_areas.T, rtol=1e-4)


def test_axisymmetric_coaxial_disks_converge_with_the_sectors() -> None:
    lower = [[0.0, 0.0], [0.25, 0.0], [0.5, 0.0]]  # normal +z (left of +r)
    upper = [[0.8, 0.6], [0.4, 0.6], [0.0, 0.6]]  # normal -z
    mesh = _two_polylines(np.array(lower), np.array(upper))
    exact = coaxial_disks(0.5, 0.8, 0.6)
    errors = [
        abs(compute_axisymmetric_view_factors(mesh, sectors=m).factors[0, 1] - exact)
        for m in (8, 16, 32)
    ]
    assert errors[0] > errors[1] > errors[2]
    assert errors[1] / errors[2] == pytest.approx(4.0, rel=0.2)  # O(sectors**-2)
    assert errors[2] < 2e-3


def test_axisymmetric_factors_equal_the_full_3d_revolution() -> None:
    # Rows of one sector times the sectors equal the full 3D computation.
    mesh = _two_polylines(np.array([[0.0, 0.0], [0.5, 0.0]]), np.array([[0.6, 0.4], [0.0, 0.4]]))
    axi = compute_axisymmetric_view_factors(mesh, sectors=12)
    full = compute_view_factors(revolve(mesh, 12).mesh)
    np.testing.assert_allclose(axi.factors, full.factors, rtol=1e-9, atol=1e-12)
    np.testing.assert_allclose(axi.areas, full.areas, rtol=1e-12)


def test_revolve_checks_and_orients() -> None:
    mesh = SurfaceMesh(np.array([[0.0, 0.0], [1.0, 0.0]]), np.array([[0, 1]]), np.array([0]))
    rev = revolve(mesh, 8)
    assert rev.mesh.n_facets == 8  # one triangle per sector where an end is on the axis
    np.testing.assert_allclose(rev.mesh.facet_normals, [[0, 0, 1]] * 8, atol=1e-12)
    assert rev.mesh.patch_areas[0] == pytest.approx(8 / 2 * np.sin(2 * np.pi / 8))
    with pytest.raises(ValueError, match="negative"):
        revolve(SurfaceMesh(np.array([[-1.0, 0], [1, 0]]), np.array([[0, 1]]), np.array([0])), 8)
    with pytest.raises(ValueError, match="on the axis"):
        revolve(SurfaceMesh(np.array([[0.0, 0], [0, 1]]), np.array([[0, 1]]), np.array([0])), 8)


def test_occluded_factors_are_bitwise_identical_in_any_numbering() -> None:
    lower, upper = _plates()
    side = rectangle([0, -1.5, 0.2], [0, 3, 0], [0, 0, 0.6], 1, 1)
    mesh = merge(lower, upper, side, lumped=False)
    vf = compute_view_factors(mesh)
    rng = np.random.default_rng(11)
    f_perm, p_perm = rng.permutation(mesh.n_facets), rng.permutation(mesh.n_patches)
    other = SurfaceMesh(
        mesh.vertices, mesh.facets[f_perm][:, [1, 2, 0]], p_perm[mesh.patches[f_perm]]
    )
    vf2 = compute_view_factors(other)
    assert vf2.key == vf.key
    np.testing.assert_array_equal(vf2.exchange_areas[np.ix_(p_perm, p_perm)], vf.exchange_areas)


def test_the_hierarchy_agrees_with_brute_force() -> None:
    rng = np.random.default_rng(5)
    tris = rng.uniform(0, 1, size=(60, 3, 3))
    bvh = BoundingVolumeHierarchy(tris)
    origin = rng.uniform(-0.2, 1.2, size=(500, 3))
    direction = rng.uniform(-1, 1, size=(500, 3))
    none = np.full(500, -1)
    got = bvh.blocked(origin, direction, none, none)
    # brute force: Möller-Trumbore against every triangle
    expected = np.zeros(500, dtype=bool)
    for t in tris:
        e1, e2 = t[1] - t[0], t[2] - t[0]
        p = np.cross(direction, e2)
        det = p @ e1
        s = origin - t[0]
        u = np.einsum("nd,nd->n", s, p) / det
        q = np.cross(s, e1)
        v = (direction * q).sum(1) / det
        tt = q @ e2 / det
        expected |= (u >= 0) & (v >= 0) & (u + v <= 1) & (tt > 1e-7) & (tt < 1 - 1e-7)
    np.testing.assert_array_equal(got, expected)
    assert 0 < got.sum() < 500


def test_only_facets_with_something_behind_them_can_block() -> None:
    inner, outer = sphere(0.5, 0), sphere(1.0, 0, inward=True)
    mesh = merge(inner, outer, lumped=False)
    coords = mesh.facet_coordinates
    blockers = potential_blockers(coords, facet_normals(coords), 1e-9)
    np.testing.assert_array_equal(blockers, np.arange(inner.n_facets))  # the inner sphere
    assert potential_blockers(outer.facet_coordinates, outer.facet_normals, 1e-9).size == 0


def _circle(radius: float, n: int, outward: bool) -> np.ndarray:
    """Points of a closed polygon, ordered so the radiating side is outward or inward."""
    ang = 2 * np.pi * np.arange(n + 1) / n
    pts = np.stack([radius * np.cos(ang), radius * np.sin(ang)], axis=1)
    return pts[::-1] if outward else pts


@pytest.mark.parametrize("dim", [2, 3])
def test_the_ends_of_the_rays_fill_the_pair_of_facets(dim: int) -> None:
    # The mean of a product of one function on each facet tends to the product of the means.
    # Two sequences that depend on one another keep a covariance whatever their length.
    for n, tolerance in ((256, 1e-2), (4096, 1e-3)):
        first, second = flat_ray_ends(n, dim)
        for ends in (first, second):
            np.testing.assert_allclose(ends.sum(axis=1), 1.0, atol=1e-14)
            np.testing.assert_allclose(ends.mean(axis=0), 1 / dim, atol=tolerance)
        covariance = first.T @ second / n - np.outer(first.mean(axis=0), second.mean(axis=0))
        assert np.abs(covariance).max() < tolerance / 4


def _facet_by_facet(mesh: SurfaceMesh) -> SurfaceMesh:
    return SurfaceMesh(mesh.vertices, mesh.facets, np.arange(mesh.n_facets))


def _closure_error(case: str, rays: int) -> float:
    """Root mean square of ``Σ_b F_ab - 1`` over the outer facets, past a convex body inside.

    The cavity is closed, so the exact sum is 1 for the polygons and polyhedra themselves.
    """
    settings = ViewFactorSettings(rays=rays)
    if case == "3d":
        mesh = _facet_by_facet(merge(sphere(0.5, 1), sphere(1.0, 1, inward=True)))
        vf = compute_view_factors(mesh, settings)
    elif case == "2d":
        mesh = _facet_by_facet(_two_polylines(_circle(0.5, 16, True), _circle(1.0, 16, False)))
        vf = compute_view_factors(mesh, settings)
    else:
        mesh = _facet_by_facet(
            _two_polylines(_semicircle(0.5, 6, True), _semicircle(1.0, 6, False))
        )
        vf = compute_axisymmetric_view_factors(mesh, 16, settings)
    outer = vf.row_sums[vf.row_sums.size // 2 :]  # as many facets as the inner one
    return float(np.sqrt(np.mean((outer - 1.0) ** 2)))


@pytest.mark.parametrize("case", ["2d", "3d", "axisymmetric"])
def test_more_rays_converge_to_the_exact_view(case: str) -> None:
    errors = [_closure_error(case, rays) for rays in (16, 256)]
    assert errors[0] < 3e-3
    assert errors[1] < 1.2e-3
    assert errors[1] < errors[0] / 2


def test_a_shield_between_two_strips_converges_to_the_exact_view() -> None:
    # Strips y = 0 and y = 1, 0 < x < 1, and a double-sided shield at y = 1/2 between
    # x = 0.33 and 0.71. From the point t, it hides the top between 0.66 - t and 1.42 - t.
    t = (np.arange(200_000) + 0.5) / 200_000

    def sine(x: np.ndarray | float) -> np.ndarray:
        return np.asarray((x - t) / np.hypot(x - t, 1.0))

    hidden = sine(np.clip(1.42 - t, 0.0, 1.0)) - sine(np.clip(0.66 - t, 0.0, 1.0))
    exact = float(0.5 * (sine(1.0) - sine(0.0) - hidden).mean())
    points = np.array(
        [[0, 0], [0.5, 0], [1, 0], [1, 1], [0.5, 1], [0, 1], [0.33, 0.5], [0.71, 0.5]]
    )
    facets = np.array([[0, 1], [1, 2], [3, 4], [4, 5], [6, 7], [7, 6]])
    mesh = SurfaceMesh(points, facets, np.array([0, 0, 1, 1, 2, 3]))
    errors = [
        abs(compute_view_factors(mesh, ViewFactorSettings(rays=n)).factors[0, 1] / exact - 1.0)
        for n in (64, 1024, 16384)
    ]
    assert errors[1] < 1e-2
    assert errors[2] < 1e-3


def test_factors_cached_before_the_rays_were_corrected_are_not_read() -> None:
    mesh = _two_polylines(_circle(0.5, 4, True), _circle(1.0, 4, False))
    canon = canonicalize(mesh)

    def old_key(settings: ViewFactorSettings, **extra: object) -> str:
        return cache_key(canon, {**settings.as_dict(), "dimension": 2, **extra})

    for method in ("auto", "hybrid"):
        cast = ViewFactorSettings(method=method)
        assert view_factor_key(mesh, cast) != old_key(cast, axisymmetric=False)
        assert view_factor_key(mesh, cast, 64) != old_key(cast, axisymmetric=True, sectors=64)
    blind = ViewFactorSettings(method="unobstructed")  # casts no rays: still valid
    assert view_factor_key(mesh, blind) == old_key(blind, axisymmetric=False)
