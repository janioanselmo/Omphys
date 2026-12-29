"""View factors of curved facets (``mesh.geometric_order: 2``, ADR 0022 note of 2026-12-28).

Closed forms, m and dimensionless: two parallel cylinders side by side (crossed strings), a half
circle and a half sphere that see themselves (1 - 2/pi and 1/2), finite coaxial cylinders (Howell's
catalogue, C-91) and concentric circles and spheres (F12 = 1, F21 = A1/A2). Flat facets approach
the shapes as h^2; quadratic ones must do better than h^3.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from omphys_heat.infrastructure.radiation import (
    SurfaceMesh,
    ViewFactors,
    ViewFactorSettings,
    compute_axisymmetric_view_factors,
    compute_view_factors,
    correct_view_factors,
    load_view_factors,
    save_view_factors,
    view_factor_key,
)
from omphys_heat.infrastructure.radiation.canonical import cache_key, canonicalize
from omphys_heat.infrastructure.radiation.curved import CurvedFacets

Part = tuple[np.ndarray, np.ndarray]


def _arcs(
    radius: float, n: int, inwards: bool, x: float = 0.0, start: float = 0.0, end: float = 2.0
) -> Part:
    """Ends and middles of ``n`` arcs of a circle from ``start`` to ``end`` (times pi)."""
    angle = math.pi * np.linspace(start, end, 2 * n + 1)
    points = np.stack([x + radius * np.cos(angle), radius * np.sin(angle)], axis=-1)
    points[np.abs(points) < 1e-15] = 0.0
    ends = np.stack([points[:-1:2], points[2::2]], axis=1)
    return ends if inwards else ends[:, ::-1], points[1::2, None]


def _sphere(radius: float, level: int, inwards: bool, *, half: bool = False) -> Part:
    """Vertices and middles of a triangulated sphere (or the half z > 0) about the origin."""

    def unit(v: np.ndarray) -> np.ndarray:
        return np.asarray(v / np.linalg.norm(v, axis=-1, keepdims=True))

    corners = np.array([[1, 0, 0], [0, 1, 0], [-1, 0, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1.0]])
    faces = [[0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4]]
    if not half:
        faces += [[1, 0, 5], [2, 1, 5], [3, 2, 5], [0, 3, 5]]
    tri = corners[np.array(faces)]
    for _ in range(level):
        a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
        ab, bc, ca = unit(a + b), unit(b + c), unit(c + a)
        pieces = ((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca))
        tri = np.concatenate([np.stack(p, axis=1) for p in pieces])
    if inwards:
        tri = tri[:, [0, 2, 1]]
    return radius * tri, radius * unit(tri + tri[:, [1, 2, 0]])


def _surface(parts: list[Part], *, curved: bool = True, by_facet: bool = False) -> SurfaceMesh:
    corners = np.concatenate([p[0] for p in parts])
    n, k, dim = corners.shape
    patch = np.repeat(np.arange(len(parts)), [len(p[0]) for p in parts])
    return SurfaceMesh(
        corners.reshape(-1, dim),
        np.arange(n * k).reshape(n, k),
        np.arange(n) if by_facet else patch,
        np.concatenate([p[1] for p in parts]) if curved else None,
    )


def _order(errors: list[float]) -> float:
    """Mean order of convergence of errors at halved sizes."""
    return math.log2(abs(errors[0] / errors[-1])) / (len(errors) - 1)


@pytest.mark.parametrize("gap", [0.05, 1.0])
def test_two_cylinders_side_by_side(gap: float) -> None:
    x = 1.0 + gap / 2.0
    exact = (math.sqrt(x * x - 1.0) + math.asin(1.0 / x) - x) / math.pi
    settings = ViewFactorSettings(method="unobstructed")
    errors: dict[bool, list[float]] = {False: [], True: []}
    for curved, found in errors.items():
        for n in (8, 16, 32):
            parts = [_arcs(1.0, n, False), _arcs(1.0, n, False, x=2.0 + gap)]
            f = compute_view_factors(_surface(parts, curved=curved), settings).factors
            found.append(f[0, 1] / exact - 1.0)
    assert abs(errors[True][0]) < 1e-3
    assert abs(errors[True][-1]) < 2e-6
    assert _order(errors[True]) > 3.5
    assert _order(errors[False]) < 2.5
    assert abs(errors[False][-1]) > 1000 * abs(errors[True][-1])


def test_a_half_circle_sees_itself() -> None:
    errors = []
    for n in (1, 2, 4, 8):
        raw = compute_view_factors(_surface([_arcs(1.0, n, True, end=1.0)]))
        assert not raw.occluded
        # what it does not see of itself leaves through the diameter, 2 m, whatever the arcs
        assert raw.areas[0] * (1.0 - raw.factors[0, 0]) == pytest.approx(2.0, rel=1e-7)
        errors.append(raw.factors[0, 0] - (1.0 - 2.0 / math.pi))
    assert abs(errors[-1]) < 2e-5
    assert _order(errors[1:]) > 3.5


def test_a_half_sphere_sees_itself() -> None:
    errors: dict[bool, list[float]] = {False: [], True: []}
    for curved, found in errors.items():
        for level in (0, 1, 2):
            raw = compute_view_factors(
                _surface([_sphere(1.0, level, True, half=True)], curved=curved)
            )
            found.append(raw.factors[0, 0] - 0.5)
    assert abs(errors[True][-1]) < 5e-4
    assert _order(errors[True]) > 3.0
    assert abs(errors[False][-1]) > 20 * abs(errors[True][-1])


def test_every_facet_of_a_sphere_sees_the_whole_of_it() -> None:
    """Reciprocity and summation before any correction, a facet's view of itself included."""
    raw = compute_view_factors(_surface([_sphere(1.0, 1, True)], by_facet=True))
    assert not raw.occluded  # a cavity without obstacles: no rays
    assert np.array_equal(raw.exchange_areas, raw.exchange_areas.T)
    assert np.all(np.diag(raw.exchange_areas) > 0.0)
    assert np.abs(raw.row_sums - 1.0).max() < 3e-3


def test_concentric_circles() -> None:
    mesh = _surface([_arcs(0.5, 16, False), _arcs(1.0, 16, True)])
    errors = []
    for rays in (16, 256):
        raw = compute_view_factors(mesh, ViewFactorSettings(rays=rays))
        assert raw.occluded  # the outer circle, behind the inner one
        assert raw.factors[0, 0] == 0.0
        assert raw.factors[0, 1] == pytest.approx(1.0, abs=1e-12)
        assert raw.factors[1, 0] == pytest.approx(0.5, abs=1e-12)
        errors.append(abs(raw.factors[1, 1] - 0.5))
    assert errors[0] < 0.02  # what the inner circle hides, found by the rays
    assert errors[1] < 0.003
    assert raw.areas == pytest.approx([math.pi, 2.0 * math.pi], rel=3e-5)
    fixed = correct_view_factors(raw)
    assert np.abs(fixed.factors.sum(axis=1) - 1.0).max() < 1e-12
    assert np.abs(fixed.exchange_areas - fixed.exchange_areas.T).max() < 1e-14


def test_concentric_spheres() -> None:
    raw = compute_view_factors(_surface([_sphere(0.5, 1, False), _sphere(1.0, 1, True)]))
    assert raw.occluded
    assert raw.factors[0, 0] == 0.0
    assert raw.factors[0, 1] == pytest.approx(1.0, abs=2e-3)
    assert raw.factors[1, 0] == pytest.approx(0.25, abs=1e-3)
    assert raw.factors[1, 1] == pytest.approx(0.75, abs=0.02)


def _coaxial(r1: float, r2: float, h: float) -> float:
    """Outer to inner coaxial cylinder of the same length (Howell, C-91)."""
    r, z = r2 / r1, h / r1
    a, b = z * z + r * r - 1.0, z * z - r * r + 1.0
    root = math.sqrt((a + 2.0) ** 2 - (2.0 * r) ** 2)
    rest = root * math.acos(b / (r * a)) + b * math.asin(1.0 / r) - math.pi * a / 2.0
    return 1.0 / r - (math.acos(b / a) - rest / (2.0 * z)) / (math.pi * r)


def test_coaxial_cylinders_by_revolution() -> None:
    z = np.linspace(0.0, 1.0, 5)
    low, high = z[:-1], z[1:]
    inner = np.stack([np.stack([0 * z[1:] + 0.5, e], axis=-1) for e in (high, low)], axis=1)
    outer = np.stack([np.stack([0 * z[1:] + 1.0, e], axis=-1) for e in (low, high)], axis=1)
    parts = [(c, c.mean(axis=1, keepdims=True)) for c in (inner, outer)]
    exact = _coaxial(0.5, 1.0, 1.0)
    flat = compute_axisymmetric_view_factors(_surface(parts, curved=False), 32)
    curved = compute_axisymmetric_view_factors(_surface(parts), 32)
    assert abs(curved.factors[1, 0] / exact - 1.0) < 5e-5
    assert abs(flat.factors[1, 0] / exact - 1.0) > 5e-4
    assert curved.areas == pytest.approx([math.pi, 2.0 * math.pi], rel=3e-6)


def test_concentric_spheres_by_revolution_reach_the_axis() -> None:
    parts = [_arcs(r, 4, not out, start=-0.5, end=0.5) for r, out in ((0.5, True), (1.0, False))]
    raw = compute_axisymmetric_view_factors(_surface(parts), 32)
    assert raw.areas == pytest.approx([math.pi, 4.0 * math.pi], rel=2e-3)
    assert raw.factors[0, 1] == pytest.approx(1.0, abs=1e-3)
    assert raw.factors[1, 0] == pytest.approx(0.25, abs=1e-3)
    assert raw.factors[1, 1] == pytest.approx(0.75, abs=0.01)


def test_an_arc_blocks_where_its_chord_does_not() -> None:
    """The rays meet the arcs: a cap bulging into the gap between two others hides them."""
    left = np.array([[[-1.0, 0.1], [-1.0, -0.1]], [[1.0, -0.1], [1.0, 0.1]]])
    cap = np.array([[[1e-3, -0.5], [-1e-3, -0.5]]])
    corners = np.concatenate([left, cap])
    middles = corners.mean(axis=1, keepdims=True)
    middles[2, 0] = [0.0, 0.5]
    facets = CurvedFacets(corners, middles, 1e-9)
    assert facets.build_blockers("hybrid")
    one, two = np.array([0]), np.array([1])
    assert facets.visibility(one, two, 64)[0] == 0.0
    middles[2, 0] = [0.0, -0.4]
    lower = CurvedFacets(corners, middles, 1e-9)
    lower.build_blockers("hybrid")
    assert lower.visibility(one, two, 64)[0] == 1.0


def _same(one: ViewFactors, two: ViewFactors) -> bool:
    return np.array_equal(one.exchange_areas, two.exchange_areas)


@pytest.mark.parametrize("dim", [2, 3])
def test_numbering_and_cache(dim: int, tmp_path: Path) -> None:
    make: Callable[[], list[Part]] = {
        2: lambda: [_arcs(0.5, 6, False), _arcs(1.0, 6, True)],
        3: lambda: [_sphere(0.5, 0, False), _sphere(1.0, 0, True)],
    }[dim]
    mesh = _surface(make())
    raw = compute_view_factors(mesh)
    order = np.random.default_rng(1).permutation(mesh.n_facets)
    corners, middles = mesh.facet_coordinates[order], mesh.midpoints
    assert middles is not None
    middles = middles[order]
    if dim == 3:  # another first vertex too
        corners, middles = corners[:, [1, 2, 0]], middles[:, [1, 2, 0]]
    other = SurfaceMesh(corners.reshape(-1, dim), mesh.facets, mesh.patches[order], middles)
    again = compute_view_factors(other)
    assert again.key == raw.key
    assert _same(raw, again)
    flat = compute_view_factors(_surface(make(), curved=False))
    assert flat.key != raw.key
    path = tmp_path / "vf.npz"
    save_view_factors(path, raw)
    loaded = load_view_factors(path, other, raw.key)
    assert loaded is not None
    assert _same(raw, loaded)


def test_the_cache_of_curved_facets_did_not_change_with_the_rays_of_flat_ones() -> None:
    mesh = _surface([_arcs(0.5, 6, False), _arcs(1.0, 6, True)])
    settings = ViewFactorSettings()
    parts = {**settings.as_dict(), "dimension": 2, "axisymmetric": False, "curved": 1}
    assert view_factor_key(mesh, settings) == cache_key(canonicalize(mesh), parts)


def test_middle_nodes_are_checked() -> None:
    corners, middles = _arcs(1.0, 4, True)
    with pytest.raises(ValueError, match="one node per edge"):
        SurfaceMesh(corners.reshape(-1, 2), np.arange(8).reshape(4, 2), np.arange(4), middles[:3])
    bad = middles.copy()
    bad[0, 0, 0] = np.nan
    with pytest.raises(ValueError, match="finite"):
        SurfaceMesh(corners.reshape(-1, 2), np.arange(8).reshape(4, 2), np.arange(4), bad)
