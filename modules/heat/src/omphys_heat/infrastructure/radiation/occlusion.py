"""Visibility between facets: a bounding-volume hierarchy and deterministic rays.

The hybrid method of ADR 0022 (§2 option d) multiplies the unobstructed exchange area of
a pair of facets by the fraction of the pair's view that no other facet blocks. The
fraction is estimated with ``rays`` segments between fixed quasi-random points of the
two facets, each weighted by the point-to-point kernel: ``cos θ_i cos θ_j / r²`` in 3D,
``cos θ_i cos θ_j / r`` between the infinite strips of a planar 2D model. The two ends
come from one fixed low-discrepancy sequence over the pair (:func:`flat_ray_ends`), so the
fraction tends to the exact one as ``rays`` grows and the same pair always gets the same
rays: no random seed, the same answer on any number of processes.

The blocking facets are found with a bounding-volume hierarchy (BVH) of axis-aligned
boxes, traversed breadth first for all rays at once (pure numpy). Triangles are tested
with the Möller-Trumbore algorithm (1997), segments by a 2D line intersection.
"""

from __future__ import annotations

import numpy as np

from omphys_heat.infrastructure.radiation.surfaces import BoolArray, FloatArray, IntArray

_LEAF_SIZE = 4
_RAY_EPS = 1e-7
"""Fraction of a ray's length cut at each end, so a ray does not hit its own facets."""
_OWN_ARC_EPS = 1e-6
"""The same on the arc a ray starts or ends on, which it may leave almost along the tangent."""
_RAYS_PER_CHUNK = 200_000
_GOLDEN = 0.5 * (5.0**0.5 - 1.0)


def van_der_corput(n: int, base: int) -> FloatArray:
    """First ``n`` terms of the van der Corput sequence in ``base``, offset by one."""
    out = np.zeros(n)
    k = np.arange(1, n + 1)
    denom = 1.0
    while np.any(k > 0):
        denom *= base
        out += (k % base) / denom
        k //= base
    return out


_SOBOL = ((1,), (1,), (1, 3))
"""First direction numbers of three Sobol' sequences; the others follow by recurrence."""


def _sobol(n: int) -> FloatArray:
    """First ``n`` points of the 3D Sobol' sequence (Gray code order), centred in their cells.

    Direction numbers of Joe and Kuo (2008): primitive polynomials 1, ``x + 1`` and
    ``x² + x + 1``.
    """
    bits = max(1, int(n - 1).bit_length())
    k = np.arange(n, dtype=np.int64)
    gray = k ^ (k >> 1)
    out = np.empty((n, 3))
    for axis, start in enumerate(_SOBOL):
        m = list(start)
        for _ in range(len(m), bits):
            if axis == 0:
                m.append(1)
            elif axis == 1:
                m.append((2 * m[-1]) ^ m[-1])
            else:
                m.append((2 * m[-1]) ^ (4 * m[-2]) ^ m[-2])
        x = np.zeros(n, dtype=np.int64)
        for bit in range(bits):
            x ^= np.where((gray >> bit) & 1, m[bit] << (bits - 1 - bit), 0)
        out[:, axis] = (x + 0.5) / 2**bits
    return out


def flat_ray_ends(n: int, dim: int) -> tuple[FloatArray, FloatArray]:
    """Return fixed barycentric ends of ``n`` rays on the two flat facets of a pair.

    The ends must fill the *product* of the two facets. Two sequences that are each uniform but
    depend on one another fill only a part of it, and the fraction seen then tends to a wrong
    value as ``n`` grows. Here one sequence covers the pair, its first coordinate
    ``(k + 1/2) / n``:

    - segments (2 coordinates): the other is ``(k + 1/2) φ mod 1``, with ``φ`` the golden
      ratio. On evenly divided surfaces the edge of a shadow often joins corners of the
      facets, a diagonal of the square of the two coordinates; sequences in base 2 put about
      ``sqrt(n)`` of their points on it and converge slowly there.
    - triangles (4 coordinates): the other three are a Sobol' sequence.

    Parameters
    ----------
    n : int
        Number of rays.
    dim : int
        3 for triangles, 2 for segments.

    Returns
    -------
    tuple of ndarray, each of shape (n, dim)
        Barycentric coordinates (rows sum to one) on the first and on the second facet.
    """
    middle = np.arange(n) + 0.5
    first = middle / n
    if dim == 2:
        second = (middle * _GOLDEN) % 1.0
        return np.stack([1.0 - first, first], axis=-1), np.stack([1.0 - second, second], axis=-1)
    x = _sobol(n)
    ends = []
    for u, v in ((first, x[:, 0]), (x[:, 1], x[:, 2])):
        s = np.sqrt(u)
        ends.append(np.stack([1.0 - s, s * (1.0 - v), s * v], axis=-1))
    return ends[0], ends[1]


class BoundingVolumeHierarchy:
    """Axis-aligned box hierarchy over facets, for "does this segment hit anything" queries.

    Parameters
    ----------
    coords : ndarray, shape (n, dim, dim)
        Triangles (dim 3) or segments (dim 2), m; at least one.
    ids : ndarray of int, shape (n,), optional
        Number of each facet in the caller's numbering (the one the ``skip`` arguments of
        :meth:`blocked` use); by default ``0 .. n - 1``.
    """

    __slots__ = (
        "_coords", "_count", "_hi", "_ids", "_left", "_lo", "_order", "_right", "_start",
    )  # fmt: skip

    def __init__(self, coords: FloatArray, ids: IntArray | None = None) -> None:
        if coords.shape[0] == 0:
            raise ValueError("a bounding-volume hierarchy needs at least one facet")
        self._coords = coords
        self._ids = np.arange(coords.shape[0], dtype=np.int64) if ids is None else ids
        lo_f, hi_f = coords.min(axis=1), coords.max(axis=1)
        centre = 0.5 * (lo_f + hi_f)
        order = np.arange(coords.shape[0], dtype=np.int64)
        lo: list[FloatArray] = []
        hi: list[FloatArray] = []
        left: list[int] = []
        right: list[int] = []
        start: list[int] = []
        count: list[int] = []
        stack = [(0, coords.shape[0], -1, False)]
        while stack:
            begin, end, parent, is_right = stack.pop()
            node = len(lo)
            if parent >= 0:
                (right if is_right else left)[parent] = node
            items = order[begin:end]
            lo.append(lo_f[items].min(axis=0))
            hi.append(hi_f[items].max(axis=0))
            left.append(-1)
            right.append(-1)
            if end - begin <= _LEAF_SIZE:
                start.append(begin)
                count.append(end - begin)
                continue
            start.append(0)
            count.append(0)
            c = centre[items]
            axis = int(np.argmax(c.max(axis=0) - c.min(axis=0)))
            mid = (end - begin) // 2
            order[begin:end] = items[np.argsort(c[:, axis], kind="stable")]
            stack.append((begin + mid, end, node, True))
            stack.append((begin, begin + mid, node, False))
        self._order = order
        self._lo = np.array(lo)
        self._hi = np.array(hi)
        self._left = np.array(left, dtype=np.int64)
        self._right = np.array(right, dtype=np.int64)
        self._start = np.array(start, dtype=np.int64)
        self._count = np.array(count, dtype=np.int64)

    def blocked(
        self, origin: FloatArray, direction: FloatArray, skip_a: IntArray, skip_b: IntArray
    ) -> BoolArray:
        """Whether each segment ``origin + t direction``, ``0 < t < 1``, hits a facet.

        Parameters
        ----------
        origin, direction : ndarray, shape (r, dim)
            Start and end-minus-start of each segment, m.
        skip_a, skip_b : ndarray of int, shape (r,)
            Facets to ignore for each segment (its two ends).

        Returns
        -------
        ndarray of bool, shape (r,)
        """
        out = np.zeros(origin.shape[0], dtype=bool)
        for begin in range(0, origin.shape[0], _RAYS_PER_CHUNK):
            sl = slice(begin, begin + _RAYS_PER_CHUNK)
            out[sl] = self._blocked(origin[sl], direction[sl], skip_a[sl], skip_b[sl])
        return out

    def _blocked(
        self, origin: FloatArray, direction: FloatArray, skip_a: IntArray, skip_b: IntArray
    ) -> BoolArray:
        hit = np.zeros(origin.shape[0], dtype=bool)
        tiny = 1e-300
        safe = np.where(np.abs(direction) < tiny, np.copysign(tiny, direction), direction)
        inv = 1.0 / safe
        ray = np.arange(origin.shape[0], dtype=np.int64)
        node = np.zeros_like(ray)
        while ray.size:
            keep = ~hit[ray]
            ray, node = ray[keep], node[keep]
            t0 = (self._lo[node] - origin[ray]) * inv[ray]
            t1 = (self._hi[node] - origin[ray]) * inv[ray]
            t_near = np.minimum(t0, t1).max(axis=1)
            t_far = np.maximum(t0, t1).min(axis=1)
            ok = (t_far >= np.maximum(t_near, 0.0)) & (t_near <= 1.0)
            ray, node = ray[ok], node[ok]
            leaf = self._count[node] > 0
            lr, ln = ray[leaf], node[leaf]
            if lr.size:
                reps = self._count[ln]
                pr = np.repeat(lr, reps)
                offset = np.arange(pr.size) - np.repeat(np.cumsum(reps) - reps, reps)
                prim = self._order[np.repeat(self._start[ln], reps) + offset]
                gid = self._ids[prim]
                h = self._hits(origin, direction, pr, prim, gid == skip_a[pr], gid == skip_b[pr])
                hit[h] = True
            inner = ~leaf
            ir, inode = ray[inner], node[inner]
            ray = np.concatenate([ir, ir])
            node = np.concatenate([self._left[inode], self._right[inode]])
        return hit

    def _hits(
        self,
        origin: FloatArray,
        direction: FloatArray,
        ray: IntArray,
        prim: IntArray,
        at_start: BoolArray,
        at_end: BoolArray,
    ) -> IntArray:
        """Rays that hit the facet tested, of those that neither start nor end on it."""
        test = ~(at_start | at_end)
        ray, prim = ray[test], prim[test]
        if not ray.size:
            return ray
        return ray[self._intersects(origin[ray], direction[ray], prim)]

    def _intersects(self, origin: FloatArray, direction: FloatArray, prim: IntArray) -> BoolArray:
        f = self._coords[prim]
        if f.shape[-1] == 2:
            e = f[:, 1] - f[:, 0]
            w = f[:, 0] - origin
            denom = direction[:, 0] * e[:, 1] - direction[:, 1] * e[:, 0]
            ok = np.abs(denom) > 1e-14 * np.linalg.norm(direction, axis=1) * np.linalg.norm(
                e, axis=1
            )
            d = np.where(ok, denom, 1.0)
            t = (w[:, 0] * e[:, 1] - w[:, 1] * e[:, 0]) / d
            u = (w[:, 0] * direction[:, 1] - w[:, 1] * direction[:, 0]) / d
            return np.asarray(
                ok & (u >= 0.0) & (u <= 1.0) & (t > _RAY_EPS) & (t < 1.0 - _RAY_EPS), dtype=bool
            )
        e1 = f[:, 1] - f[:, 0]
        e2 = f[:, 2] - f[:, 0]
        p = np.cross(direction, e2)
        det = np.einsum("nd,nd->n", e1, p)
        ok = np.abs(det) > 1e-14 * np.linalg.norm(e1, axis=1) * np.linalg.norm(p, axis=1)
        inv = 1.0 / np.where(ok, det, 1.0)
        s = origin - f[:, 0]
        u = np.einsum("nd,nd->n", s, p) * inv
        q = np.cross(s, e1)
        v = np.einsum("nd,nd->n", direction, q) * inv
        t = np.einsum("nd,nd->n", e2, q) * inv
        return np.asarray(
            ok & (u >= 0.0) & (v >= 0.0) & (u + v <= 1.0) & (t > _RAY_EPS) & (t < 1.0 - _RAY_EPS),
            dtype=bool,
        )


class ArcHierarchy(BoundingVolumeHierarchy):
    """The hierarchy over quadratic arcs of the plane, hit where the ray crosses the arc itself.

    A ray may cross the arc it starts or ends on a second time (a deep cup): only its own end
    is left out.

    Parameters
    ----------
    arcs : ndarray, shape (n, 3, 2)
        Ends and middle node of each arc, m; at least one.
    ids : ndarray of int, shape (n,)
        Number of each arc in the caller's numbering.
    """

    __slots__ = ()

    def __init__(self, arcs: FloatArray, ids: IntArray) -> None:
        # An arc lies inside the triangle of its ends and its Bezier control point.
        control = 2.0 * arcs[:, 2] - 0.5 * (arcs[:, 0] + arcs[:, 1])
        super().__init__(np.stack([arcs[:, 0], control, arcs[:, 1]], axis=1), ids)

    def _hits(
        self,
        origin: FloatArray,
        direction: FloatArray,
        ray: IntArray,
        prim: IntArray,
        at_start: BoolArray,
        at_end: BoolArray,
    ) -> IntArray:
        first, control, last = (self._coords[prim, k] for k in range(3))
        o, d = origin[ray], direction[ray]
        a, b, c = first - o, 2.0 * (control - first), first - 2.0 * control + last

        def across(v: FloatArray) -> FloatArray:
            return np.asarray(v[:, 0] * d[:, 1] - v[:, 1] * d[:, 0], dtype=np.float64)

        two, one, none = across(c), across(b), across(a)
        disc = one * one - 4.0 * two * none
        q = -0.5 * (one + np.copysign(np.sqrt(np.maximum(disc, 0.0)), one))
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            t = np.stack([q / two, none / q])
        real = (disc >= 0.0) & np.isfinite(t)
        t = np.where(real, t, 0.0)
        length2 = np.einsum("nd,nd->n", d, d)
        along = np.stack(
            [np.einsum("nd,nd->n", a + s[:, None] * (b + s[:, None] * c), d) for s in t]
        ) / np.maximum(length2, 1e-300)
        cut = np.where(at_start | at_end, _OWN_ARC_EPS, _RAY_EPS)
        inside = real & (t >= 0.0) & (t <= 1.0) & (along > cut) & (along < 1.0 - cut)
        for own, end in ((at_start, 0.0), (at_end, 1.0)):
            nearest = np.where(real, np.abs(along - end), np.inf).argmin(axis=0)
            inside[nearest[own], np.nonzero(own)[0]] = False
        return np.asarray(ray[inside.any(axis=0)], dtype=np.int64)


def visibility(
    coords: FloatArray,
    normals: FloatArray,
    bvh: BoundingVolumeHierarchy,
    first: IntArray,
    second: IntArray,
    rays: int,
) -> FloatArray:
    """Kernel-weighted unblocked fraction of the view between pairs of facets.

    Parameters
    ----------
    coords : ndarray, shape (n_facets, dim, dim)
        All facets, m (the same ones the BVH was built on).
    normals : ndarray, shape (n_facets, dim)
        Their unit normals.
    bvh : BoundingVolumeHierarchy
        Hierarchy of the facets that can block.
    first, second : ndarray of int, shape (n,)
        The pairs; the rays always go from ``min`` to ``max`` index, so the fraction is
        symmetric in the pair.
    rays : int
        Rays per pair.

    Returns
    -------
    ndarray, shape (n,)
        Fraction in [0, 1].
    """
    lo, hi = np.minimum(first, second), np.maximum(first, second)
    dim = coords.shape[-1]
    pa, pb = flat_ray_ends(rays, dim)
    origin = np.einsum("rk,nkd->nrd", pa, coords[lo])
    target = np.einsum("rk,nkd->nrd", pb, coords[hi])
    d = target - origin
    r2 = np.maximum(np.einsum("nrd,nrd->nr", d, d), 1e-300)
    cos_a = np.einsum("nrd,nd->nr", d, normals[lo])
    cos_b = -np.einsum("nrd,nd->nr", d, normals[hi])
    weight = np.maximum(cos_a, 0.0) * np.maximum(cos_b, 0.0)
    weight /= r2**2 if dim == 3 else r2**1.5  # the cosines above carry a factor r each
    blocked = bvh.blocked(
        origin.reshape(-1, dim),
        d.reshape(-1, dim),
        np.repeat(lo, rays),
        np.repeat(hi, rays),
    ).reshape(-1, rays)
    seen = ~blocked
    total = weight.sum(axis=1)
    weighted = np.where(seen, weight, 0.0).sum(axis=1)
    plain = seen.mean(axis=1)
    frac = np.where(total > 0.0, weighted / np.where(total > 0.0, total, 1.0), plain)
    return np.asarray(frac, dtype=np.float64)


def potential_blockers(
    coords: FloatArray,
    normals: FloatArray,
    tol: float | FloatArray,
    points: FloatArray | None = None,
) -> IntArray:
    """Facets that can block the view between two others.

    A facet with every vertex of the surface on or in front of its plane can block
    nothing: the segment between two points in front of a plane does not cross it. Only
    the other facets (with some vertex behind their plane by more than ``tol``) go into
    the hierarchy; on a convex enclosure there are none and the rays are skipped.

    Parameters
    ----------
    coords : ndarray, shape (n_facets, dim, dim)
        Facets, m.
    normals : ndarray, shape (n_facets, dim)
        Unit normals.
    tol : float or ndarray, shape (n_facets,)
        Distance behind a plane still taken as on it, m.
    points : ndarray, shape (k, dim), optional
        Points that stand for the surface, m; by default the facets' vertices.

    Returns
    -------
    ndarray of int
        Indices of the facets that can block, increasing.
    """
    if points is None:
        points = coords.reshape(-1, coords.shape[-1])
    points = np.unique(points, axis=0)
    limit = np.broadcast_to(np.asarray(tol, dtype=np.float64), normals.shape[:1])
    offset = np.einsum("nd,nd->n", coords[:, 0], normals)
    behind = np.zeros(normals.shape[0], dtype=bool)
    step = max(1, 4_000_000 // max(points.shape[0], 1))
    for begin in range(0, normals.shape[0], step):
        sl = slice(begin, begin + step)
        behind[sl] = (points @ normals[sl].T - offset[sl]).min(axis=0) < -limit[sl]
    return np.nonzero(behind)[0].astype(np.int64)
