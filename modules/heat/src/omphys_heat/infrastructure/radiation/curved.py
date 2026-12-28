"""Exchange areas and visibility of curved facets (ADR 0022, note of 2026-12-28).

With ``mesh.geometric_order: 2`` a radiating facet is a quadratic arc (three nodes) or a
quadratic triangle (six nodes). The exchange area of two of them is

``s_ij = ∫_i F(x -> j) dA(x)``,

integrated over the curved outer facet with its own normal and measure at every point.
``F(x -> j)``, the view factor of a differential area, depends only on the *contour* of what
the point sees:

- **2D:** half the difference of the sines of the angles to the ends of the visible part
  of the arc. Its limits (the ends, the points where the line of sight is tangent to the arc and
  those on the horizon of ``x``) are roots of quadratics: exact.
- **3D:** Lambert's contour formula along the facet's edges, each cut into
  ``2**LEVEL`` chords. Two facets share the chords of their common edge, so the sum over a closed
  surface does not depend on ``LEVEL``. What lies below the horizon of ``x`` is
  projected onto it. A facet seen across its limb (a part of it faces away) is
  replaced by its ``4**LEVEL`` flat subtriangles, of which only those that face ``x`` count.

A concave facet **sees itself**. In 2D that view is closed too; in 3D the kernel is integrated
over the facet twice, as for its neighbours on a smooth surface: it is bounded there, and the
contour's chords would pass in front of the points next to them.

Visibility: rays between fixed points of the two facets, as with flat ones. In 2D they are
tested against the arcs themselves; in 3D against the flat subtriangles, with the ends of
the rays on them too (points of the curved facet would lie behind the chords of a
concave one).
"""

from __future__ import annotations

import numpy as np

from omphys_heat.infrastructure.radiation.occlusion import (
    ArcHierarchy,
    BoundingVolumeHierarchy,
    potential_blockers,
    van_der_corput,
)
from omphys_heat.infrastructure.radiation.quadratic import (
    ARC_POINTS,
    ARC_WEIGHTS,
    arc_coefficients,
    arc_points,
    curved_sizes,
    dot,
    triangle_points,
    triangle_rule,
)
from omphys_heat.infrastructure.radiation.surfaces import FloatArray, IntArray, facet_normals
from omphys_heat.infrastructure.radiation.unobstructed import (
    _RULE_RANGES,
    _RULES,
    NEAR_RATIO,
    _subdivide,
)

LEVEL = 2
"""Each edge of a curved triangle is cut into ``2**LEVEL`` chords, the facet into ``4**LEVEL``
flat triangles."""

BLOCKING_DEPTH = 1e-3
"""A part of a curved surface that sticks out less than this fraction of a facet's size blocks
nothing: neighbouring quadratic facets of a smooth surface meet at an angle that is not exactly
zero, and would otherwise all be tested as obstacles."""

_GRAZING = 1e-4
"""Sine of the angle below which a facet edge-on to a point still counts as facing it."""

MORE_RAYS = 16
"""Factor on the rays of a pair none of whose rays joins two points that face each other."""

MAX_DEPTH = 4
"""Largest number of cuts of a curved facet near another, whatever ``max_subdivision``: the
error of a pair at a right angle is about 1e-4 of its exchange, below that of the shape."""

SHALLOW = 0.4
"""Sine of the elevation of a close facet, seen from the middle of the other, below which the
two are integrated directly (:func:`_exchange_directly`)."""

_POINTS_PER_CHUNK = 20_000


def _lattice(level: int) -> tuple[FloatArray, IntArray, IntArray]:
    """Barycentric nodes, subtriangles and contour of a triangle cut ``2**level`` times."""
    m = 2**level
    number = {}
    nodes: list[list[float]] = []
    for i in range(m + 1):
        for j in range(m + 1 - i):
            number[i, j] = len(nodes)
            nodes.append([(m - i - j) / m, i / m, j / m])
    triangles = []
    for i in range(m):
        for j in range(m - i):
            triangles.append([number[i, j], number[i + 1, j], number[i, j + 1]])
            if i + j < m - 1:
                triangles.append([number[i + 1, j], number[i + 1, j + 1], number[i, j + 1]])
    contour = [number[k, 0] for k in range(m)]
    contour += [number[m - k, k] for k in range(m)]
    contour += [number[0, m - k] for k in range(m)]
    return (
        np.array(nodes, dtype=np.float64),
        np.array(triangles, dtype=np.int64),
        np.array(contour, dtype=np.int64),
    )


_NODES, _TRIANGLES, _CONTOUR = _lattice(LEVEL)
_FINE_NODES, _, _FINE_CONTOUR = _lattice(LEVEL + 2)
_RULE_A, _RULE_B = triangle_rule(4), triangle_rule(5)


def _cross2(a: FloatArray, b: FloatArray) -> FloatArray:
    """``a_x b_y - a_y b_x`` over the last axis."""
    return np.asarray(a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0], dtype=np.float64)


# --------------------------------------------------------------------------- 2D


def _roots(a: FloatArray, b: FloatArray, c: FloatArray) -> tuple[FloatArray, FloatArray]:
    """Roots of ``a t^2 + b t + c`` inside (0, 1); 0 where there is none."""
    disc = b * b - 4.0 * a * c
    q = -0.5 * (b + np.copysign(np.sqrt(np.maximum(disc, 0.0)), b))
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        one, two = q / a, c / q
    out = []
    for t in (one, two):
        ok = (disc > 0.0) & (t > 0.0) & (t < 1.0)  # False for nan and inf
        out.append(np.where(ok, t, 0.0))
    return out[0], out[1]


def point_to_arc(x: FloatArray, normal: FloatArray, arc: FloatArray) -> FloatArray:
    """View factor from points to quadratic arcs (per metre of depth), nothing in between.

    Parameters
    ----------
    x, normal : ndarray, shape (m, p, 2)
        Points, m, and the unit normals of the surface there.
    arc : ndarray, shape (m, 3, 2)
        Arc of each row: its two ends and its middle node, m.

    Returns
    -------
    ndarray, shape (m, p)
        Dimensionless view factors.
    """
    a, b, c = (v[:, None, :] for v in arc_coefficients(arc))
    d = a - x
    facing = (_cross2(b, c) + 0.0 * d[..., 0], 2.0 * _cross2(d, c), _cross2(d, b))
    above = (dot(c, normal), dot(b, normal), dot(d, normal))
    zero = np.zeros(d.shape[:-1])
    cuts = np.stack([zero, *_roots(*facing), *_roots(*above), zero + 1.0], axis=-1)
    cuts.sort(axis=-1)
    y = d[..., None, :] + cuts[..., None] * (b[..., None, :] + cuts[..., None] * c[..., None, :])
    tangent = np.stack([normal[..., 1], -normal[..., 0]], axis=-1)
    length = np.sqrt(dot(y, y))
    along = dot(y, tangent[..., None, :])
    sine = np.divide(along, length, out=np.zeros_like(along), where=length > 0.0)
    middle = 0.5 * (cuts[..., 1:] + cuts[..., :-1])
    seen = np.ones(middle.shape, dtype=bool)
    for two, one, none in (facing, above):
        seen &= (two[..., None] * middle + one[..., None]) * middle + none[..., None] > 0.0
    steps = np.abs(np.diff(sine, axis=-1))
    return np.asarray(0.5 * np.where(seen, steps, 0.0).sum(axis=-1), dtype=np.float64)


def exchange_arcs(outer: FloatArray, inner: FloatArray, max_depth: int) -> FloatArray:
    """Unobstructed exchange lengths of pairs of quadratic arcs, m per m of depth.

    Parameters
    ----------
    outer, inner : ndarray, shape (n, 3, 2)
        Ends and middle node of the arcs, m; ``outer`` is integrated by an 8-point Gauss
        rule on pieces halved near ``inner``.
    max_depth : int
        Largest number of halvings.

    Returns
    -------
    ndarray, shape (n,)
    """
    n = outer.shape[0]
    out = np.zeros(n)
    pair = np.arange(n, dtype=np.int64)
    low, size = np.zeros(n), 1.0
    marks = np.linspace(0.0, 1.0, 5)
    polyline = arc_points(inner, np.broadcast_to(marks, (n, 5)))[0] if n else inner
    for depth in range(max_depth + 1):
        if pair.size == 0:
            break
        t = low[:, None] + size * np.array([0.0, 0.5, 1.0])
        ends = arc_points(outer[pair], t)[0]
        length = np.linalg.norm(ends[:, 2] - ends[:, 0], axis=-1)
        near = _distance_to_chain(ends[:, 1], polyline[pair], closed=False)
        done = (near >= length) | (depth == max_depth)
        for start in range(0, pair.size, _POINTS_PER_CHUNK):
            s = np.nonzero(done[start : start + _POINTS_PER_CHUNK])[0] + start
            x, normal, speed = arc_points(outer[pair[s]], low[s, None] + size * ARC_POINTS)
            f = point_to_arc(x, normal, inner[pair[s]])
            out += np.bincount(pair[s], weights=size * ((f * speed) @ ARC_WEIGHTS), minlength=n)
        rest = ~done
        size *= 0.5
        low = np.concatenate([low[rest], low[rest] + size])
        pair = np.tile(pair[rest], 2)
    return out


def arcs_seeing_themselves(arc: FloatArray) -> FloatArray:
    """Exchange length of each quadratic arc with itself, m per m of depth (0 if not concave)."""
    n = arc.shape[0]
    t = np.broadcast_to(ARC_POINTS, (n, ARC_POINTS.size))
    x, normal, speed = arc_points(arc, t)
    tangent = np.stack([normal[..., 1], -normal[..., 0]], axis=-1)
    f = np.zeros(t.shape)
    for end in (0, 1):
        ray = arc[:, None, end] - x
        f += 0.5 * (1.0 - np.abs(dot(ray, tangent)) / np.sqrt(dot(ray, ray)))
    _, b, c = arc_coefficients(arc)
    return np.where(_cross2(b, c) > 0.0, (f * speed) @ ARC_WEIGHTS, 0.0)


# --------------------------------------------------------------------------- 3D


def _distance_to_chain(point: FloatArray, chain: FloatArray, closed: bool) -> FloatArray:
    """Distance from each point ``(m, dim)`` to its chain of segments ``(m, k, dim)``."""
    a = chain if closed else chain[:, :-1]
    e = (np.roll(chain, -1, axis=1) if closed else chain[:, 1:]) - a
    ap = point[:, None, :] - a
    t = np.clip(dot(ap, e) / np.maximum(dot(e, e), 1e-300), 0.0, 1.0)
    return np.asarray(np.linalg.norm(ap - t[..., None] * e, axis=-1).min(axis=1), dtype=np.float64)


def _contour(rel: FloatArray, normal: FloatArray) -> FloatArray:
    """Lambert's formula of closed contours, the part below the horizon projected onto it.

    ``rel`` ``(m, k, 3)`` are the contour's vertices seen from the point, ``normal`` ``(m, 3)``
    the unit normal there. Positive when the contour runs counterclockwise about a surface that
    faces the point.
    """
    height = dot(rel, normal[:, None, :])
    lowest = height.min(axis=1)
    low = lowest < -1e-12 * height.max(axis=1, initial=0.0)  # more than round-off below it
    out = np.empty(rel.shape[0])
    out[~low] = _angles(rel[~low], normal[~low])
    if low.any():
        rel, normal, height = rel[low], normal[low], height[low]
        following = np.roll(height, -1, axis=1)
        crossing = (height < 0.0) != (following < 0.0)
        with np.errstate(divide="ignore", invalid="ignore"):
            t = np.where(crossing, height / (height - following), 0.0)
        cut = rel + t[..., None] * (np.roll(rel, -1, axis=1) - rel)
        both = np.stack([rel, cut], axis=2).reshape(rel.shape[0], -1, 3)
        depth = np.minimum(dot(both, normal[:, None, :]), 0.0)
        depth[:, 1::2] = np.where(crossing, dot(cut, normal[:, None, :]), depth[:, 1::2])
        out[low] = _angles(both - depth[..., None] * normal[:, None, :], normal)
    return out


def _angles(rel: FloatArray, normal: FloatArray) -> FloatArray:
    """``-(1/2π) Σ θ_k n · (R_k x R_k+1) / |R_k x R_k+1|``."""
    x, y, z = rel[..., 0], rel[..., 1], rel[..., 2]
    nxt = [*range(1, rel.shape[1]), 0]
    u, v, w = x[:, nxt], y[:, nxt], z[:, nxt]
    cx, cy, cz = y * w - z * v, z * u - x * w, x * v - y * u
    norm = np.sqrt(cx * cx + cy * cy + cz * cz)
    theta = np.arctan2(norm, x * u + y * v + z * w)
    proj = cx * normal[:, 0, None] + cy * normal[:, 1, None] + cz * normal[:, 2, None]
    term = theta * np.divide(proj, norm, out=np.zeros_like(norm), where=norm > 0.0)
    return np.asarray(-term.sum(axis=-1) / (2.0 * np.pi), dtype=np.float64)


class _Inner:
    """What the curved triangles look like from outside: lattice, contour, subtriangles."""

    def __init__(self, nodes: FloatArray) -> None:
        self.lattice, normal = triangle_points(nodes, _NODES)
        self.normal = normal / np.linalg.norm(normal, axis=-1, keepdims=True)
        self.contour = self.lattice[:, _CONTOUR]
        self.nodes = nodes

    def seen_from(
        self, x: FloatArray, normal: FloatArray, facet: IntArray, near: bool
    ) -> FloatArray:
        """View factor from points ``(m, 3)`` to the facet of each.

        ``near``: the points are close to the contour, which is cut into finer chords so that
        none of them falls between a curved edge and its chord.
        """
        ray = x[:, None, :] - self.lattice[facet]
        distance = np.sqrt(dot(ray, ray))
        cosine = dot(ray, self.normal[facet])
        front = cosine >= -_GRAZING * distance
        whole = front.all(axis=1)
        out = np.zeros(x.shape[0])
        if near:
            fine = triangle_points(self.nodes[facet[whole]], _FINE_NODES[_FINE_CONTOUR])[0]
            out[whole] = _contour(fine - x[whole][:, None, :], normal[whole])
        else:
            # The error of chords falls as their length squared: extrapolate from two lengths.
            chords = -ray[whole][:, _CONTOUR]
            coarse = _contour(chords[:, ::2], normal[whole])
            out[whole] = (4.0 * _contour(chords, normal[whole]) - coarse) / 3.0
        part = np.nonzero(~whole & (cosine > 0.0).any(axis=1))[0]
        if part.size:
            tri = -ray[part][:, _TRIANGLES]
            side = np.cross(tri[:, :, 1] - tri[:, :, 0], tri[:, :, 2] - tri[:, :, 0])
            p, k = np.nonzero(dot(tri[:, :, 0], side) < 0.0)
            f = _contour(tri[p, k], normal[part[p]])
            out[part] = np.bincount(p, weights=np.maximum(f, 0.0), minlength=part.size)
        return np.maximum(out, 0.0)


def _exchange_directly(outer: FloatArray, inner: FloatArray) -> FloatArray:
    """Integrate ``cos θ_i cos θ_j / (π r²)`` over both facets, with different points on each.

    For a facet and itself, or its neighbours on a smooth surface: both cosines vanish as
    ``r``, so the integrand is bounded.
    """
    out = np.zeros(outer.shape[0])
    step = max(1, 20 * _POINTS_PER_CHUNK // (_RULE_A[1].size * _RULE_B[1].size))
    for start in range(0, out.size, step):
        s = slice(start, start + step)
        x, at_x = triangle_points(outer[s], _RULE_A[0])
        y, at_y = triangle_points(inner[s], _RULE_B[0])
        ray = y[:, None, :, :] - x[:, :, None, :]
        r2 = np.maximum(dot(ray, ray), 1e-300)
        cosines = np.maximum(dot(ray, at_x[:, :, None, :]), 0.0)
        cosines *= np.maximum(-dot(ray, at_y[:, None, :, :]), 0.0)
        out[s] = ((cosines / (np.pi * r2 * r2)) @ _RULE_B[1]) @ _RULE_A[1]
    return out


def exchange_curved_triangles(outer: FloatArray, inner: FloatArray, max_depth: int) -> FloatArray:
    """Unobstructed exchange areas of pairs of quadratic triangles, m².

    Parameters
    ----------
    outer, inner : ndarray, shape (n, 6, 3)
        Vertices and middle nodes (of the edges 01, 12, 20), m. ``outer`` is integrated by
        quadrature, on pieces cut in four near the contour of ``inner``; ``inner`` by its
        contour. Close pairs that are nearly edge-on (neighbours on a smooth surface) are
        integrated over both facets instead.
    max_depth : int
        Largest number of cuts.

    Returns
    -------
    ndarray, shape (n,)
    """
    n = outer.shape[0]
    out = np.zeros(n)
    if n == 0:
        return out
    seen = _Inner(inner)
    corners = triangle_points(outer, _NODES)[0]
    centre, normal = triangle_points(outer, np.full((1, 3), 1 / 3))
    ray = seen.lattice - centre
    rise = dot(ray, normal) / np.sqrt(dot(ray, ray) * dot(normal, normal)).clip(1e-300)
    diameter = np.linalg.norm(corners - centre, axis=-1).max(axis=1)
    close = _distance_to_chain(centre[:, 0], seen.contour, closed=True) < 2 * diameter
    smooth = close & (np.abs(rise).max(axis=1) < SHALLOW)
    out[smooth] = _exchange_directly(outer[smooth], inner[smooth])
    pair = np.nonzero(~smooth)[0]
    pieces = np.broadcast_to(np.eye(3), (pair.size, 3, 3)).copy()
    share = 0.5  # area of a piece in the (u, v) plane
    for depth in range(max_depth + 1):
        if pair.size == 0:
            break
        middle = pieces.mean(axis=1, keepdims=True)
        points = triangle_points(outer[pair], np.concatenate([pieces, middle], axis=1))[0]
        diameter = np.linalg.norm(points[:, :3] - points[:, [1, 2, 0]], axis=-1).max(axis=1)
        ratio = _distance_to_chain(points[:, 3], seen.contour[pair], closed=True) / diameter
        done = (ratio >= NEAR_RATIO) | (depth == max_depth)
        for (rule, weights), (low, high) in zip(_RULES, _RULE_RANGES, strict=True):
            chosen = np.nonzero(done & (ratio >= low) & (ratio < high))[0]
            step = max(1, _POINTS_PER_CHUNK // weights.size)
            for start in range(0, chosen.size, step):
                s = chosen[start : start + step]
                x, across = triangle_points(outer[pair[s]], np.matmul(rule[None], pieces[s]))
                size = np.linalg.norm(across, axis=-1)
                unit = (across / size[..., None]).reshape(-1, 3)
                facet = np.repeat(pair[s], weights.size)
                f = seen.seen_from(x.reshape(-1, 3), unit, facet, near=depth > 0)
                total = share * ((f.reshape(size.shape) * size) @ weights)
                out += np.bincount(pair[s], weights=total, minlength=n)
        rest = ~done
        share *= 0.25
        pieces = _subdivide(pieces[rest])
        pair = np.tile(pair[rest], 4)
    return np.maximum(out, 0.0)


# ------------------------------------------------------------------- the surface


def _located(points: FloatArray) -> tuple[IntArray, FloatArray]:
    """Subtriangle of each barycentric point, and its barycentric coordinates there."""
    corners = _NODES[_TRIANGLES]
    local = np.einsum("pk,tkl->tpl", points, np.linalg.inv(corners))
    which = local.min(axis=2).argmax(axis=0)
    return which.astype(np.int64), local[which, np.arange(points.shape[0])]


def ray_ends(n: int, dim: int) -> tuple[FloatArray, FloatArray]:
    """Return fixed barycentric ends of ``n`` rays on the two facets of a pair.

    One Hammersley sequence over both facets at once (2 coordinates on arcs, 4 on triangles), so
    that the fraction seen tends to the exact one as ``n`` grows.
    """
    first = (np.arange(n) + 0.5) / n
    if dim == 2:
        second = van_der_corput(n, 2)
        return np.stack([1.0 - first, first], axis=-1), np.stack([1.0 - second, second], axis=-1)
    ends = []
    for u, v in ((first, van_der_corput(n, 2)), (van_der_corput(n, 3), van_der_corput(n, 5))):
        s = np.sqrt(u)
        ends.append(np.stack([1.0 - s, s * (1.0 - v), s * v], axis=-1))
    return ends[0], ends[1]


class CurvedFacets:
    """Exchange areas and visibility of the curved facets of a surface.

    Parameters
    ----------
    corners : ndarray, shape (n, dim, dim)
        Vertices of each facet, m.
    midpoints : ndarray, shape (n, 1 or 3, dim)
        Middle nodes of its edges (of the arc itself in 2D), m.
    tol : float
        Distance below which a point counts as on a plane, m.
    """

    def __init__(self, corners: FloatArray, midpoints: FloatArray, tol: float) -> None:
        self.nodes = np.concatenate([corners, midpoints], axis=1)
        self.dim = corners.shape[-1]
        self.tol = tol
        self.areas = curved_sizes(self.nodes)
        n = self.nodes.shape[0]
        self._bvh: BoundingVolumeHierarchy | None = None
        if self.dim == 2:
            t = np.broadcast_to([0.0, 1.0, 0.5], (n, 3))
            self._at_nodes = arc_points(self.nodes, t)[1]
        else:
            own = np.concatenate([np.eye(3), 0.5 * (np.eye(3) + np.eye(3)[[1, 2, 0]])])
            normal = triangle_points(self.nodes, own)[1]
            self._at_nodes = normal / np.linalg.norm(normal, axis=-1, keepdims=True)

    def build_blockers(self, method: str) -> bool:
        """Set up what the rays are tested against; return whether there is anything."""
        n = self.nodes.shape[0]
        if self.dim == 2:
            ids = np.arange(n, dtype=np.int64)
            if method == "auto":
                ids = self._blocking_arcs()
            self._bvh = ArcHierarchy(self.nodes[ids], ids) if ids.size else None
            return self._bvh is not None
        flat = triangle_points(self.nodes, _NODES)[0][:, _TRIANGLES]
        self._flat = flat
        across = np.cross(flat[:, :, 1] - flat[:, :, 0], flat[:, :, 2] - flat[:, :, 0])
        self._across = across
        tri = flat.reshape(-1, 3, 3)
        ids = np.arange(tri.shape[0], dtype=np.int64)
        if method == "auto":
            depth = np.repeat(BLOCKING_DEPTH * np.sqrt(self.areas), _TRIANGLES.shape[0])
            ids = potential_blockers(
                tri, facet_normals(tri), np.maximum(depth, self.tol), self.nodes.reshape(-1, 3)
            )
        self._bvh = BoundingVolumeHierarchy(tri[ids], ids) if ids.size else None
        return self._bvh is not None

    def _blocking_arcs(self) -> IntArray:
        """Arcs with a part of the surface behind one of their tangents: only they can block."""
        n = self.nodes.shape[0]
        marks = np.linspace(0.0, 1.0, 5)
        points = arc_points(self.nodes, np.broadcast_to(marks, (n, 5)))[0].reshape(-1, 2)
        a, b, c = arc_coefficients(self.nodes)
        depth = np.maximum(BLOCKING_DEPTH * self.areas, self.tol)
        out = []
        for i in range(n):
            d = a[i] - points
            two, one, none = _cross2(b[i], c[i]), 2.0 * _cross2(d, c[i]), _cross2(d, b[i])
            lowest = np.inf
            for t in marks:
                speed = float(np.linalg.norm(b[i] + 2.0 * t * c[i]))
                lowest = min(lowest, float(((two * t + one) * t + none).min()) / speed)
            if lowest < -depth[i]:
                out.append(i)
        return np.array(out, dtype=np.int64)

    def facing(self, first: IntArray, second: IntArray) -> IntArray:
        """Pairs in which each facet has a node in front of the other's tangent at some node."""
        ok = np.ones(first.size, dtype=bool)
        for one, two in ((first, second), (second, first)):
            some = np.zeros(first.size, dtype=bool)
            for k in range(self.nodes.shape[1]):
                rel = self.nodes[two] - self.nodes[one, k][:, None, :]
                some |= dot(rel, self._at_nodes[one, k][:, None, :]).max(axis=1) > self.tol
            ok &= some
        return np.nonzero(ok)[0]

    def exchange(self, i: IntArray, j: IntArray, max_depth: int) -> FloatArray:
        """Unobstructed exchange areas of pairs, the smaller facet integrated by quadrature."""
        max_depth = min(max_depth, MAX_DEPTH)
        swap = (self.areas[j] < self.areas[i]) | ((self.areas[j] == self.areas[i]) & (j < i))
        outer, inner = np.where(swap, j, i), np.where(swap, i, j)
        if self.dim == 2:
            return exchange_arcs(self.nodes[outer], self.nodes[inner], max_depth)
        out = np.zeros(i.size)
        for start in range(0, i.size, _POINTS_PER_CHUNK):
            s = slice(start, start + _POINTS_PER_CHUNK)
            out[s] = exchange_curved_triangles(
                self.nodes[outer[s]], self.nodes[inner[s]], max_depth
            )
        return out

    def with_itself(self, facets: IntArray) -> FloatArray:
        """Unobstructed exchange area of each facet with itself."""
        if self.dim == 2:
            return arcs_seeing_themselves(self.nodes[facets])
        return _exchange_directly(self.nodes[facets], self.nodes[facets])

    def visibility(self, first: IntArray, second: IntArray, rays: int) -> FloatArray:
        """Kernel-weighted unblocked fraction of the view between pairs of facets.

        Curved facets that see each other only near a limb may have no ray between points that
        face each other: those pairs get :data:`MORE_RAYS` times the rays, and count as seen if
        there is still none.
        """
        out = np.full(first.size, np.nan)
        for count in (rays, MORE_RAYS * rays):
            left = np.nonzero(np.isnan(out))[0]
            step = max(1, 1_000_000 // count)
            for start in range(0, left.size, step):
                s = left[start : start + step]
                out[s] = self._visible(first[s], second[s], count)
        return np.where(np.isnan(out), 1.0, out)

    def _visible(self, first: IntArray, second: IntArray, rays: int) -> FloatArray:
        assert self._bvh is not None
        lo, hi = np.minimum(first, second), np.maximum(first, second)
        ends = []
        for side, facet in ((0, lo), (1, hi)):
            bary = ray_ends(rays, self.dim)[side]
            if self.dim == 2:
                t = np.broadcast_to(bary[:, 1], (facet.size, rays))
                x, normal, speed = arc_points(self.nodes[facet], t)
                ends.append((x, normal * speed[..., None], np.repeat(facet, rays)))
            else:
                which, local = _located(bary)
                x = np.einsum("rk,nrkd->nrd", local, self._flat[facet][:, which])
                own = facet[:, None] * _TRIANGLES.shape[0] + which[None, :]
                ends.append((x, self._across[facet][:, which], own.ravel()))
        (origin, normal_a, own_a), (target, normal_b, own_b) = ends
        d = target - origin
        r2 = np.maximum(dot(d, d), 1e-300)
        weight = np.maximum(dot(d, normal_a), 0.0) * np.maximum(-dot(d, normal_b), 0.0)
        weight /= r2**2 if self.dim == 3 else r2**1.5
        weight = weight.reshape(-1)
        cast = np.nonzero(weight > 0.0)[0]  # the others join points that do not face each other
        blocked = self._bvh.blocked(
            origin.reshape(-1, self.dim)[cast], d.reshape(-1, self.dim)[cast],
            own_a[cast], own_b[cast],
        )  # fmt: skip
        pair = cast // rays
        total = np.bincount(pair, weights=weight[cast], minlength=lo.size)
        weighted = np.bincount(pair, weights=weight[cast] * ~blocked, minlength=lo.size)
        out = np.full(total.shape, np.nan)  # no ray between points that face each other
        some = total > 0.0
        out[some] = weighted[some] / total[some]
        return out
