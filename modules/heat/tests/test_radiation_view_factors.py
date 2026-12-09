"""Unobstructed view factors, correction and cache (ADR 0022, PR 1: verification 1, 2, 5).

Closed forms from Howell's catalogue (http://www.thermalradiation.net/indexCat.html):
C-11 parallel aligned rectangles, C-14 perpendicular rectangles with a common edge,
C-41 parallel coaxial disks; 2D strips by crossed strings (Modest, ch. 4).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from omphys_heat.infrastructure.radiation import (
    OpenEnclosureError,
    SurfaceMesh,
    ViewFactorSettings,
    cache_file_name,
    compute_view_factors,
    correct_view_factors,
    load_view_factors,
    save_view_factors,
)
from omphys_heat.infrastructure.radiation.shapes import (
    box,
    disk,
    merge,
    polyline,
    rectangle,
    sphere,
)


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


def perpendicular_rectangles(h: float, w: float, length: float) -> float:
    """Howell C-14: from the w x l rectangle to the h x l one, common edge of length l."""
    hh, ww = h / length, w / length
    s = hh * hh + ww * ww
    a = (1 + ww * ww) * (1 + hh * hh) / (1 + s)
    b = (ww * ww * (1 + s) / ((1 + ww * ww) * s)) ** (ww * ww)
    c = (hh * hh * (1 + s) / ((1 + hh * hh) * s)) ** (hh * hh)
    return float(
        (
            ww * np.arctan(1 / ww)
            + hh * np.arctan(1 / hh)
            - np.sqrt(s) * np.arctan(1 / np.sqrt(s))
            + 0.25 * np.log(a * b * c)
        )
        / (np.pi * ww)
    )


def coaxial_disks(r1: float, r2: float, h: float) -> float:
    """Howell C-41: from the disk of radius r1 to the coaxial one of radius r2."""
    big_r1, big_r2 = r1 / h, r2 / h
    x = 1 + (1 + big_r2**2) / big_r1**2
    return float(0.5 * (x - np.sqrt(x * x - 4 * (big_r2 / big_r1) ** 2)))


def test_parallel_aligned_rectangles_match_the_closed_form() -> None:
    # Non-matching meshes on the two plates; the second faces down.
    bottom = rectangle([0, 0, 0], [1, 0, 0], [0, 2, 0], 3, 5)
    top = rectangle([0, 0, 0.5], [0, 2, 0], [1, 0, 0], 4, 2)
    vf = compute_view_factors(merge(bottom, top))
    exact = parallel_rectangles(1.0, 2.0, 0.5)
    assert vf.factors[0, 1] == pytest.approx(exact, abs=1e-6)
    assert vf.factors[1, 0] == pytest.approx(exact, abs=1e-6)  # equal areas
    assert not vf.occluded  # two plates facing each other: nothing can block


def test_perpendicular_rectangles_with_a_common_edge_match_the_closed_form() -> None:
    # Common edge along x (length 1); floor of width 0.7 in y, wall of height 1.3 in z.
    floor = rectangle([0, 0, 0], [1, 0, 0], [0, 0.7, 0], 4, 3)  # normal +z
    wall = rectangle([0, 0, 0], [0, 0, 1.3], [1, 0, 0], 5, 4)  # normal +y
    vf = compute_view_factors(merge(floor, wall))
    assert vf.factors[0, 1] == pytest.approx(perpendicular_rectangles(1.3, 0.7, 1.0), abs=1e-6)
    assert vf.factors[1, 0] == pytest.approx(perpendicular_rectangles(0.7, 1.3, 1.0), abs=1e-6)


def test_cube_faces_sum_to_one() -> None:
    vf = compute_view_factors(box([1, 1, 1], 2))
    f = vf.factors
    opposite, adjacent = parallel_rectangles(1, 1, 1), perpendicular_rectangles(1, 1, 1)
    assert opposite == pytest.approx(0.19982, abs=1e-5)  # the tabulated values
    assert adjacent == pytest.approx(0.20004, abs=1e-5)
    for a, b in [(0, 1), (2, 3), (4, 5)]:
        assert f[a, b] == pytest.approx(opposite, abs=1e-6)
    assert f[0, 2] == pytest.approx(adjacent, abs=1e-6)
    assert f[5, 1] == pytest.approx(adjacent, abs=1e-6)
    np.testing.assert_allclose(vf.row_sums, 1.0, atol=1e-6)
    assert np.all(np.diag(f) == 0.0)  # flat faces do not see themselves


def test_coaxial_disks_converge_with_the_faceting() -> None:
    exact = coaxial_disks(0.5, 0.8, 0.6)
    errors = []
    for sides in (12, 24, 48):
        lower = disk([0, 0, 0], 0.5, sides, 2)
        upper = disk([0, 0, 0.6], 0.8, sides, 2, facing_up=False)
        errors.append(abs(compute_view_factors(merge(lower, upper)).factors[0, 1] - exact))
    # Polygonal disks: the error is the faceting's, O(sides**-2).
    assert errors[0] > errors[1] > errors[2]
    assert errors[1] / errors[2] == pytest.approx(4.0, rel=0.15)
    assert errors[2] < 2e-3


def test_refinement_does_not_change_flat_plates() -> None:
    # The pairwise factors are exact up to quadrature, so refining flat plates converges.
    exact = perpendicular_rectangles(1.0, 1.0, 1.0)
    for cells in (1, 3):
        floor = rectangle([0, 0, 0], [1, 0, 0], [0, 1, 0], cells, cells)
        wall = rectangle([0, 0, 0], [0, 0, 1], [1, 0, 0], cells, cells)
        f = compute_view_factors(merge(floor, wall), ViewFactorSettings(max_subdivision=8))
        assert f.factors[0, 1] == pytest.approx(exact, abs=1e-7)


def test_adjacent_facets_converge_with_the_subdivision_depth() -> None:
    floor = rectangle([0, 0, 0], [1, 0, 0], [0, 1, 0], 1, 1)
    wall = rectangle([0, 0, 0], [0, 0, 1], [1, 0, 0], 1, 1)
    mesh = merge(floor, wall, lumped=False)
    reference = compute_view_factors(mesh, ViewFactorSettings(max_subdivision=12)).factors
    errors = [
        np.abs(compute_view_factors(mesh, ViewFactorSettings(max_subdivision=d)).factors
               - reference).max()
        for d in (2, 4, 6)
    ]  # fmt: skip
    assert errors[0] > 8 * errors[1] > 64 * errors[2]  # about 4 per level
    assert errors[2] < 1e-6


def test_planar_strips_match_crossed_strings_exactly() -> None:
    h = 0.5
    bottom = polyline([[0, 0], [1, 0]], 4)  # normal +y (left of the direction)
    top = polyline([[1, h], [0, h]], 3)  # normal -y
    wall = polyline([[0, h], [0, 0]], 2)  # normal +x
    vf = compute_view_factors(merge(bottom, top, wall))
    assert vf.factors[0, 1] == pytest.approx(np.sqrt(1 + h * h) - h, abs=1e-12)
    assert vf.factors[0, 2] == pytest.approx(0.5 * (1 + h - np.sqrt(1 + h * h)), abs=1e-12)
    # Units: lengths per metre of depth.
    np.testing.assert_allclose(vf.areas, [1.0, 1.0, h])


def test_strips_partly_behind_each_other_are_clipped() -> None:
    # The second strip crosses the line of the first: only its part above sees it.
    first = polyline([[0, 0], [1, 0]], 1)
    second = polyline([[2, -1], [2, 1]], 1)  # normal -x; the half below y = 0 is unseen
    vf = compute_view_factors(merge(first, second))
    upper = polyline([[2, 0], [2, 1]], 1)
    expected = compute_view_factors(merge(first, upper)).factors[0, 1]
    assert vf.factors[0, 1] == pytest.approx(expected, abs=1e-14)
    # crossed strings for the upper half: (crossed - uncrossed) / 2
    a, b, c, d = np.array([0, 0]), np.array([1, 0]), np.array([2, 0]), np.array([2, 1])
    n = np.linalg.norm
    assert expected == pytest.approx(0.5 * (n(a - c) + n(b - d) - n(a - d) - n(b - c)))
    assert expected > 0.08


def test_triangles_partly_behind_a_plane_are_clipped() -> None:
    # A wall that crosses the plane of a floor: only its part above the floor sees it.
    floor = rectangle([0, 0, 0], [1, 0, 0], [0, 1, 0], 2, 2)
    wall = rectangle([0, 1.2, -1], [1, 0, 0], [0, 0, 2], 3, 3)  # normal -y, z in [-1, 1]
    upper = rectangle([0, 1.2, 0], [1, 0, 0], [0, 0, 1], 2, 2)
    clipped = compute_view_factors(merge(floor, wall)).factors[0, 1]
    assert clipped == pytest.approx(compute_view_factors(merge(floor, upper)).factors[0, 1],
                                    abs=1e-7)  # fmt: skip


def test_correction_closes_a_closed_enclosure() -> None:
    raw = compute_view_factors(sphere(1.0, 1, inward=True), ViewFactorSettings(max_subdivision=2))
    assert np.abs(raw.row_sums - 1).max() > 1e-12  # quadrature leaves a small residual
    vf = correct_view_factors(raw, closed=True)
    np.testing.assert_allclose(vf.factors.sum(axis=1), 1.0, atol=1e-13)
    s = vf.exchange_areas
    np.testing.assert_allclose(s, s.T, atol=1e-15)  # reciprocity A_a F_ab = A_b F_ba
    assert vf.closure_residual == pytest.approx(np.abs(raw.row_sums - 1).max())
    assert 0 < vf.summation_correction < 1e-4
    assert vf.reciprocity_correction == 0.0  # pairs are computed once: symmetric already
    np.testing.assert_array_equal(vf.ambient_factors, 0.0)
    assert vf.negative_ambient == ()


def test_inside_a_sphere_a_facet_sees_a_region_by_its_area() -> None:
    # Inside a sphere F(dA -> region) = A_region / A; the inscribed polyhedron is close.
    mesh = sphere(1.0, 2, inward=True)
    vf = compute_view_factors(mesh)
    np.testing.assert_allclose(vf.row_sums, 1.0, atol=1e-5)
    z = mesh.facet_coordinates.mean(axis=1)[:, 2]
    top, south = np.nonzero(z > 0.9)[0], z < 0.0
    seen = vf.factors[np.ix_(top, np.nonzero(south)[0])].sum(axis=1)
    np.testing.assert_allclose(seen, vf.areas[south].sum() / vf.areas.sum(), rtol=0.01)


def test_open_plates_get_an_ambient_factor() -> None:
    plates = merge(
        rectangle([0, 0, 0], [1, 0, 0], [0, 1, 0], 2, 2),
        rectangle([0, 0, 1], [0, 1, 0], [1, 0, 0], 2, 2),
    )
    raw = compute_view_factors(plates)
    with pytest.raises(OpenEnclosureError, match=r"patch 0 sees 80\.0% outside"):
        correct_view_factors(raw, closed=True)
    vf = correct_view_factors(raw, closed=False)
    exact = parallel_rectangles(1, 1, 1)
    np.testing.assert_allclose(vf.ambient_factors, 1 - exact, atol=1e-6)
    np.testing.assert_allclose(vf.factors, raw.factors)  # open: only symmetrised


def test_mixed_closed_and_open_patches() -> None:
    # A box whose top is open to the ambient: the other faces stay closed.
    raw = compute_view_factors(box([1, 1, 1], 1))
    closed = np.array([True, True, True, True, True, False])
    vf = correct_view_factors(raw, closed=closed)
    sums = vf.factors.sum(axis=1)
    np.testing.assert_allclose(sums[:5], 1.0, atol=1e-13)
    assert vf.ambient_factors[5] == max(0.0, 1 - sums[5])  # clipped at zero
    assert vf.ambient_factors[5] == pytest.approx(0.0, abs=1e-6)  # it does see the box


def test_patches_group_facets() -> None:
    fine = box([1, 2, 3], 2)
    per_facet = compute_view_factors(_per_facet(fine))
    lumped = compute_view_factors(fine)
    s = per_facet.exchange_areas
    groups = fine.patches
    summed = np.zeros((6, 6))
    np.add.at(summed, (groups[:, None], groups[None, :]), s)
    np.testing.assert_allclose(lumped.exchange_areas, summed, rtol=1e-12, atol=1e-15)


def _per_facet(mesh: SurfaceMesh) -> SurfaceMesh:
    return SurfaceMesh(mesh.vertices, mesh.facets, np.arange(mesh.n_facets))


def _shuffled(mesh: SurfaceMesh, seed: int) -> tuple[SurfaceMesh, np.ndarray]:
    """The same geometry renumbered: vertices, facets (rotated) and patches."""
    rng = np.random.default_rng(seed)
    v_perm = rng.permutation(mesh.vertices.shape[0])
    inverse = np.argsort(v_perm)
    f_perm = rng.permutation(mesh.n_facets)
    facets = inverse[mesh.facets[f_perm]]
    # Triangles may start at any vertex; segments keep their direction (it is the normal).
    rot = rng.integers(0, facets.shape[1] if facets.shape[1] == 3 else 1, size=facets.shape[0])
    facets = np.stack([np.roll(f, -r) for f, r in zip(facets, rot, strict=True)])
    p_perm = rng.permutation(mesh.n_patches)
    return SurfaceMesh(mesh.vertices[v_perm], facets, p_perm[mesh.patches[f_perm]]), p_perm


@pytest.mark.parametrize("dim", [2, 3])
def test_factors_are_bitwise_identical_in_any_numbering(dim: int) -> None:
    if dim == 3:
        mesh = _per_facet(box([1, 1, 2], 2))
    else:
        mesh = polyline([[0, 0], [2, 0], [2, 1], [0, 1]], 3, closed=True)
    vf = compute_view_factors(mesh)
    other, p_perm = _shuffled(mesh, 7)
    vf2 = compute_view_factors(other)
    assert vf2.key == vf.key
    # Patch a of the first numbering is patch p_perm[a] of the second.
    np.testing.assert_array_equal(vf2.exchange_areas[np.ix_(p_perm, p_perm)], vf.exchange_areas)
    np.testing.assert_array_equal(vf2.areas[p_perm], vf.areas)


def test_the_key_follows_geometry_and_settings() -> None:
    mesh = box([1, 1, 1], 1)
    base = compute_view_factors(mesh).key
    assert len(base) == 64
    assert compute_view_factors(mesh, ViewFactorSettings(max_subdivision=4)).key != base
    assert compute_view_factors(box([1, 1, 1.001], 1)).key != base
    assert compute_view_factors(_per_facet(mesh)).key != base  # other patches


def test_cache_round_trip_in_another_numbering(tmp_path: Path) -> None:
    mesh = _per_facet(box([1, 1, 1], 1))
    vf = compute_view_factors(mesh)
    path = tmp_path / "cache" / cache_file_name(vf.key)
    assert load_view_factors(path, mesh, vf.key) is None  # miss: no file
    save_view_factors(path, vf)
    other, p_perm = _shuffled(mesh, 3)
    hit = load_view_factors(path, other, vf.key)
    assert hit is not None
    np.testing.assert_array_equal(hit.exchange_areas[np.ix_(p_perm, p_perm)], vf.exchange_areas)
    assert hit.key == vf.key and hit.occluded == vf.occluded
    assert load_view_factors(path, other, "0" * 64) is None  # another key: a miss


def test_settings_are_checked() -> None:
    with pytest.raises(ValueError, match="method must be one of"):
        ViewFactorSettings(method="hemicube")
    with pytest.raises(ValueError, match="rays"):
        ViewFactorSettings(rays=0)
    with pytest.raises(ValueError, match="max_subdivision"):
        ViewFactorSettings(max_subdivision=13)


def test_meshes_are_checked() -> None:
    with pytest.raises(ValueError, match="zero size"):
        SurfaceMesh(np.array([[0.0, 0, 0], [1, 0, 0], [2, 0, 0]]), np.array([[0, 1, 2]]),
                    np.array([0]))  # fmt: skip
    with pytest.raises(ValueError, match="patch indices"):
        SurfaceMesh(np.eye(3), np.array([[0, 1, 2]]), np.array([1]))
    with pytest.raises(ValueError, match="does not exist"):
        SurfaceMesh(np.eye(3), np.array([[0, 1, 3]]), np.array([0]))
    quads = SurfaceMesh.from_facets([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], [[0, 1, 2, 3]])
    assert quads.n_facets == 2 and quads.n_patches == 1
    assert quads.patch_areas[0] == pytest.approx(1.0)
    with pytest.raises(ValueError):
        quads.vertices[0, 0] = 5.0  # frozen
