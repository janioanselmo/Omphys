"""The measures behind an automatic mesh level (ADR 0075), without Gmsh."""

from __future__ import annotations

from typing import Any

import pytest

np = pytest.importorskip("numpy")

from omphys.infrastructure.gmsh.levels import (  # noqa: E402
    _crossings,
    _grown,
    _mean_inverse,
    _thickness,
)


def _box(low: Any, high: Any, first: int = 1) -> tuple[Any, Any]:
    """Triangles of a box, two per face, and the face of each; not oriented alike."""
    low, high = np.asarray(low, float), np.asarray(high, float)
    facets, owner = [], []
    for axis in range(3):
        u, v = (axis + 1) % 3, (axis + 2) % 3
        for end in (low, high):
            corners = np.tile(end, (4, 1))
            for row, (a, b) in enumerate(((low, low), (high, low), (high, high), (low, high))):
                corners[row, u], corners[row, v] = a[u], b[v]
            facets += [corners[[0, 1, 2]], corners[[0, 2, 3]]]
            owner += [first, first]
            first += 1
    return np.array(facets), np.array(owner)


def test_a_line_crosses_the_facets_where_linear_algebra_says() -> None:
    random = np.random.default_rng(1)
    corners = random.random((40, 3, 3))
    start, direction = random.random((30, 3)), random.normal(size=(30, 3))
    found = _crossings(corners, start, direction)
    hits = 0
    for ray in range(30):
        for facet, (a, b, c) in enumerate(corners):
            system = np.column_stack([-direction[ray], b - a, c - a])
            distance, u, v = np.linalg.solve(system, start[ray] - a)
            if u >= 0 and v >= 0 and u + v <= 1:
                hits += 1
                assert found[ray, facet] == pytest.approx(distance, rel=1e-6, abs=1e-9)
            else:
                assert np.isnan(found[ray, facet])
    assert hits > 20


def test_a_plate_is_as_thick_as_it_is_and_a_cavity_does_not_turn_it_inside_out() -> None:
    facets, owner = _box((0, 0, 0), (10, 10, 1))
    thickness = _thickness(facets, owner)
    assert thickness[4 * 2 : 4 * 2 + 4] == pytest.approx(1.0)  # the two large faces
    assert thickness[:8] == pytest.approx(10.0)

    cavity, inner = _box((4, 4, 0.4), (6, 6, 0.6), first=7)
    thickness = _thickness(np.concatenate([facets, cavity]), np.concatenate([owner, inner]))
    of_the_cavity = thickness[len(facets) + 8 :]  # its lower and upper faces: the wall there
    assert of_the_cavity == pytest.approx(0.4)


def test_the_sides_of_a_corner_are_not_a_thin_part() -> None:
    corners = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
    sides = corners[[[0, 1], [1, 2], [2, 0]]]
    assert np.isinf(_thickness(sides, np.array([1, 2, 3]))).all()


@pytest.mark.parametrize(
    "sizes", [(1, 1, 1), (0.01, 0.01, 1), (1, 2, 3, 4), (0.05, 0.05, 0.05, 1)]
)
def test_the_cells_of_a_graded_size_match_a_random_sample(sizes: tuple[float, ...]) -> None:
    random = np.random.default_rng(0)
    places = random.dirichlet(np.ones(len(sizes)), 400_000)
    sampled = float(((places @ np.array(sizes)) ** (1.0 - len(sizes))).mean())
    assert _mean_inverse(np.array([sizes], float))[0] == pytest.approx(sampled, rel=0.02)


def test_a_size_grows_along_the_cells() -> None:
    points = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0], [3, 1, 0]], float)
    cells = np.array([[0, 1, 2], [1, 2, 3], [1, 3, 4]])
    size = np.array([0.1, 9.0, 9.0, 9.0, 0.7])
    # (0) -1-> (1) -1-> (3) -2-> (4), which already asks for less
    assert _grown(points, cells, size, 0.5) == pytest.approx([0.1, 0.6, 0.6, 1.1, 0.7])
    assert size[1] == 9.0
