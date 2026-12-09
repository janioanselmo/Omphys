"""Unobstructed exchange areas between pairs of facets (ADR 0022, §2 option a).

The exchange area of two facets is ``s_ij = A_i F_ij = A_j F_ji`` (m² in 3D; m per metre
of depth on a planar 2D model). Both functions here take batches of pairs and return one
exchange area per pair, ignoring anything that could block the view.

- **3D** (:func:`exchange_areas_3d`): each facet is first clipped to the half-space in
  front of the other (the part behind cannot see it). The integral over the second
  ("inner") facet is done in closed form, by Lambert's contour formula for a
  differential area and a polygon (Modest, ch. 4; the scheme of CalculiX's
  ``radmatrix``). The integral over the first ("outer") facet is done by a degree-5
  Gauss rule on subtriangles, refined **adaptively**: a subtriangle closer to the inner
  facet than :data:`NEAR_RATIO` times its own size is cut in four, up to a maximum
  depth. Where the integrand is singular (the shared edge or vertex of adjacent facets)
  the refinement concentrates along that edge or vertex (graded subdivision), so the
  cost grows like ``2**depth`` per adjacent pair instead of ``4**depth``.
- **2D planar** (:func:`exchange_areas_2d`): Hottel's crossed strings, exact.
"""

from __future__ import annotations

import numpy as np

from omphys_heat.infrastructure.radiation.surfaces import FloatArray, IntArray, facet_sizes

# Degree-5, 7-point rule on a triangle (Dunavant 1985), barycentric coordinates.
_A1, _B1, _W1 = 0.059715871789770, 0.470142064105115, 0.132394152788506
_A2, _B2, _W2 = 0.797426985353087, 0.101286507323456, 0.125939180544827
BARYCENTRIC = np.array(
    [
        [1 / 3, 1 / 3, 1 / 3],
        [_A1, _B1, _B1],
        [_B1, _A1, _B1],
        [_B1, _B1, _A1],
        [_A2, _B2, _B2],
        [_B2, _A2, _B2],
        [_B2, _B2, _A2],
    ]
)
"""Points of the degree-5 rule (Dunavant 1985) in barycentric coordinates."""
WEIGHTS = np.array([0.225, _W1, _W1, _W1, _W2, _W2, _W2])
"""Weights of the degree-5 rule, summing to one."""

NEAR_RATIO = 2.0
"""A subtriangle whose centroid is closer to the inner facet than this many times its
diameter is subdivided (until the maximum depth)."""

FAR_RATIOS = (5.0, 12.0)
"""Beyond these distances (in diameters of the piece) the 3-point (degree 2) and the
1-point (centroid) rules replace the 7-point rule: Lambert's formula is smooth there."""

_RULES = (
    (BARYCENTRIC, WEIGHTS),
    (np.array([[2 / 3, 1 / 6, 1 / 6], [1 / 6, 2 / 3, 1 / 6], [1 / 6, 1 / 6, 2 / 3]]),
     np.full(3, 1 / 3)),
    (np.full((1, 3), 1 / 3), np.ones(1)),
)  # fmt: skip
_RULE_RANGES = ((-np.inf, FAR_RATIOS[0]), (FAR_RATIOS[0], FAR_RATIOS[1]), (FAR_RATIOS[1], np.inf))
_PIECES_PER_CHUNK = 4_000


def clip_triangles(
    tri: FloatArray, point: FloatArray, normal: FloatArray, tol: float
) -> tuple[FloatArray, IntArray]:
    """Clip triangles to the half-spaces ``(x - point) · normal >= -tol``.

    Parameters
    ----------
    tri : ndarray, shape (n, 3, 3)
        Triangles, m.
    point, normal : ndarray, shape (n, 3)
        A point of each clipping plane (m) and its normal (towards the kept side).
    tol : float
        Distance below which a vertex counts as on the plane (kept), m.

    Returns
    -------
    polygons : ndarray, shape (n, 4, 3)
        Clipped polygons in the original vertex order, padded by repeating the last
        vertex (zeros when nothing is left).
    count : ndarray of int, shape (n,)
        Number of vertices of each polygon (0, 3 or 4).
    """
    dist = np.einsum("nkd,nd->nk", tri - point[:, None, :], normal)
    inside = dist >= -tol
    nxt = [1, 2, 0]
    d0, d1 = dist, dist[:, nxt]
    crossing = inside != inside[:, nxt]
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(crossing, d0 / (d0 - d1), 0.0)
    cut = tri + t[..., None] * (tri[:, nxt] - tri)
    candidates = np.stack([tri, cut], axis=2).reshape(-1, 6, 3)
    valid = np.stack([inside, crossing], axis=2).reshape(-1, 6)
    order = np.argsort(~valid, axis=1, kind="stable")[:, :4]
    count = np.minimum(valid.sum(axis=1), 4).astype(np.int64)
    take = np.minimum(np.arange(4)[None, :], np.maximum(count - 1, 0)[:, None])
    idx = np.take_along_axis(order, take, axis=1)
    polygons = np.take_along_axis(candidates, idx[..., None], axis=1)
    polygons[count == 0] = 0.0
    return np.asarray(polygons, dtype=np.float64), count


def _clip_if_needed(
    tri: FloatArray, point: FloatArray, normal: FloatArray, tol: float
) -> tuple[FloatArray, IntArray]:
    """:func:`clip_triangles`, run only on the triangles that cross the plane."""
    rel = tri - point[:, None, :]
    dist = rel[..., 0] * normal[:, 0, None] + rel[..., 1] * normal[:, 1, None]
    dist += rel[..., 2] * normal[:, 2, None]
    polygons = np.concatenate([tri, tri[:, 2:]], axis=1)
    count = np.full(tri.shape[0], 3, dtype=np.int64)
    cut = np.nonzero(dist.min(axis=1) < -tol)[0]
    if cut.size:
        polygons[cut], count[cut] = clip_triangles(tri[cut], point[cut], normal[cut], tol)
    return polygons, count


def point_to_polygon(x: FloatArray, polygon: FloatArray, normal: FloatArray) -> FloatArray:
    """View factor from differential areas to polygons, by Lambert's contour formula.

    ``F = -(1/2π) Σ_k θ_k n · (R_k x R_k+1) / |R_k x R_k+1|``, with ``R_k`` from the point
    to the polygon's vertices (counterclockwise about the polygon's normal) and ``θ_k``
    the angle they subtend. Valid when the polygon is in front of the differential area
    and faces it (the callers clip first).

    Parameters
    ----------
    x : ndarray, shape (m, p, 3)
        ``p`` points for each of ``m`` pairs, m.
    polygon : ndarray, shape (m, q, 3)
        Polygon of each pair (repeated vertices allowed), m.
    normal : ndarray, shape (m, 3)
        Unit normal of the differential areas of each pair.

    Returns
    -------
    ndarray, shape (m, p)
        Dimensionless view factors.
    """
    q = polygon.shape[1]
    nxt = [*range(1, q), 0]
    rx = polygon[:, None, :, 0] - x[:, :, None, 0]
    ry = polygon[:, None, :, 1] - x[:, :, None, 1]
    rz = polygon[:, None, :, 2] - x[:, :, None, 2]
    sx, sy, sz = rx[..., nxt], ry[..., nxt], rz[..., nxt]
    cx = ry * sz - rz * sy
    cy = rz * sx - rx * sz
    cz = rx * sy - ry * sx
    norm = np.sqrt(cx * cx + cy * cy + cz * cz)
    theta = np.arctan2(norm, rx * sx + ry * sy + rz * sz)
    proj = (
        cx * normal[:, 0, None, None]
        + cy * normal[:, 1, None, None]
        + cz * normal[:, 2, None, None]
    )
    # Repeated vertices give a zero cross product (no edge); a point on an edge's line
    # outside the edge gives theta = 0.
    term = theta * np.divide(proj, norm, out=np.zeros_like(norm), where=norm > 0.0)
    return np.asarray(-term.sum(axis=-1) / (2.0 * np.pi), dtype=np.float64)


def distance_to_polygon(point: FloatArray, polygon: FloatArray, normal: FloatArray) -> FloatArray:
    """Distance from points to planar convex polygons, m.

    Parameters
    ----------
    point : ndarray, shape (m, 3)
        Points, m.
    polygon : ndarray, shape (m, q, 3)
        Convex polygons, counterclockwise about ``normal`` (repeated vertices allowed).
    normal : ndarray, shape (m, 3)
        Unit normals of the polygons.

    Returns
    -------
    ndarray, shape (m,)
    """
    a = polygon
    e = np.roll(polygon, -1, axis=1) - a
    ap = point[:, None, :] - a
    ee = np.einsum("mkd,mkd->mk", e, e)
    t = np.clip(np.einsum("mkd,mkd->mk", ap, e) / np.maximum(ee, 1e-300), 0.0, 1.0)
    to_edge = np.linalg.norm(ap - t[..., None] * e, axis=-1).min(axis=1)
    side = np.einsum("mkd,md->mk", np.cross(e, ap), normal)
    inside = np.all(side >= 0.0, axis=1)
    to_plane = np.abs(np.einsum("md,md->m", ap[:, 0], normal))
    return np.asarray(np.where(inside, to_plane, to_edge), dtype=np.float64)


def _subdivide(tri: FloatArray) -> FloatArray:
    """Cut triangles ``(m, 3, 3)`` in four at their edge midpoints, ``(4m, 3, 3)``."""
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    ab, bc, ca = (a + b) / 2, (b + c) / 2, (c + a) / 2
    return np.concatenate(
        [
            np.stack([a, ab, ca], axis=1),
            np.stack([ab, b, bc], axis=1),
            np.stack([ca, bc, c], axis=1),
            np.stack([bc, ca, ab], axis=1),
        ]
    )


def _integrate(
    pieces: FloatArray,
    polygon: FloatArray,
    normal: FloatArray,
    pair: IntArray,
    rule: int,
    n: int,
) -> FloatArray:
    """Quadrature of Lambert's formula over pieces of the outer facets, summed per pair."""
    bary, weights = _RULES[rule]
    x = np.matmul(bary[None, :, :], pieces)
    f = point_to_polygon(x, polygon, normal)
    return np.bincount(pair, weights=facet_sizes(pieces) * (f @ weights), minlength=n)


def exchange_areas_3d(
    outer: FloatArray,
    inner: FloatArray,
    outer_normal: FloatArray,
    inner_normal: FloatArray,
    max_depth: int,
    tol: float,
) -> FloatArray:
    """Unobstructed exchange areas of pairs of triangles, m².

    Parameters
    ----------
    outer, inner : ndarray, shape (n, 3, 3)
        The two triangles of each pair; ``outer`` is integrated by quadrature (the
        smaller one gives the smaller error), ``inner`` in closed form.
    outer_normal, inner_normal : ndarray, shape (n, 3)
        Their unit normals, towards the radiating side.
    max_depth : int
        Largest number of subdivisions of the outer triangle near the inner one.
    tol : float
        Distance below which a vertex counts as on a plane, m.

    Returns
    -------
    ndarray, shape (n,)
        ``A_outer F_outer→inner`` for each pair (0 for pairs that face away).
    """
    n = outer.shape[0]
    out = np.zeros(n)
    if n == 0:
        return out
    poly_o, count_o = _clip_if_needed(outer, inner[:, 0], inner_normal, tol)
    poly_i, count_i = _clip_if_needed(inner, outer[:, 0], outer_normal, tol)
    live = (count_o >= 3) & (count_i >= 3)
    # The clipped outer polygon (3 or 4 vertices) as a fan of one or two triangles.
    first = np.nonzero(live)[0]
    second = np.nonzero(live & (count_o == 4))[0]
    pair = np.concatenate([first, second])
    pieces = np.concatenate([poly_o[first][:, [0, 1, 2]], poly_o[second][:, [0, 2, 3]]])
    for depth in range(max_depth + 1):
        if pair.size == 0:
            break
        diameter = np.linalg.norm(pieces - pieces[:, [1, 2, 0]], axis=-1).max(axis=1)
        dist = distance_to_polygon(pieces.mean(axis=1), poly_i[pair], inner_normal[pair])
        ratio = dist / diameter
        done = (ratio >= NEAR_RATIO) | (depth == max_depth)
        for rule, (low, high) in enumerate(_RULE_RANGES):
            for vertices in (3, 4):
                sel = np.nonzero(
                    done & (ratio >= low) & (ratio < high) & (count_i[pair] == vertices)
                )[0]
                for start in range(0, sel.size, _PIECES_PER_CHUNK):
                    s = sel[start : start + _PIECES_PER_CHUNK]
                    out += _integrate(
                        pieces[s],
                        poly_i[pair[s], :vertices],
                        outer_normal[pair[s]],
                        pair[s],
                        rule,
                        n,
                    )
        rest = np.nonzero(~done)[0]
        pieces = _subdivide(pieces[rest])
        pair = np.tile(pair[rest], 4)
    return np.maximum(out, 0.0)


def _clip_segments(
    seg: FloatArray, point: FloatArray, normal: FloatArray, tol: float
) -> FloatArray:
    """Clip segments ``(n, 2, 2)`` to the half-planes ``(x - point) · normal >= -tol``."""
    dist = np.einsum("nkd,nd->nk", seg - point[:, None, :], normal)
    out = seg.copy()
    for end, other in ((0, 1), (1, 0)):
        cut = dist[:, end] < -tol
        with np.errstate(divide="ignore", invalid="ignore"):
            t = dist[:, end] / (dist[:, end] - dist[:, other])
        out[cut, end] = seg[cut, end] + t[cut, None] * (seg[cut, other] - seg[cut, end])
    return out


def exchange_areas_2d(
    first: FloatArray,
    second: FloatArray,
    first_normal: FloatArray,
    second_normal: FloatArray,
    tol: float,
) -> FloatArray:
    """Unobstructed exchange lengths of pairs of segments (2D planar), m per m of depth.

    Hottel's crossed strings, ``L_1 F_12 = (crossed - uncrossed) / 2``, after clipping each
    segment to the half-plane in front of the other.

    Parameters
    ----------
    first, second : ndarray, shape (n, 2, 2)
        The two segments of each pair, m.
    first_normal, second_normal : ndarray, shape (n, 2)
        Their unit normals, towards the radiating side.
    tol : float
        Distance below which an end counts as on a line, m.

    Returns
    -------
    ndarray, shape (n,)
        ``L_1 F_12`` for each pair.
    """
    a = _clip_segments(first, second[:, 0], second_normal, tol)
    b = _clip_segments(second, first[:, 0], first_normal, tol)

    def dist(p: FloatArray, q: FloatArray) -> FloatArray:
        return np.asarray(np.linalg.norm(p - q, axis=-1), dtype=np.float64)

    one = dist(a[:, 0], b[:, 0]) + dist(a[:, 1], b[:, 1])
    two = dist(a[:, 0], b[:, 1]) + dist(a[:, 1], b[:, 0])
    return np.asarray(0.5 * np.abs(one - two), dtype=np.float64)
