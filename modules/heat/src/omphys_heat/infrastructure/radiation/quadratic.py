"""Quadratic facets: arcs of three nodes and triangles of six (ADR 0022, note of 2026-12-28).

Nodes come corners first, then the middle nodes: ``v0, v1, m01`` for an arc and ``v0, v1, v2,
m01, m12, m20`` for a triangle. Coordinates are in metres.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]

_GAUSS_X, _GAUSS_W = np.polynomial.legendre.leggauss(8)
ARC_POINTS = np.asarray(0.5 * (_GAUSS_X + 1.0), dtype=np.float64)
"""Points in (0, 1) of the 8-point Gauss rule arcs are integrated with."""
ARC_WEIGHTS = np.asarray(0.5 * _GAUSS_W, dtype=np.float64)
"""Its weights, summing to one."""


def dot(a: FloatArray, b: FloatArray) -> FloatArray:
    """Scalar product over the last axis."""
    out = a[..., 0] * b[..., 0]
    for d in range(1, a.shape[-1]):
        out = out + a[..., d] * b[..., d]
    return np.asarray(out, dtype=np.float64)


def arc_coefficients(arc: FloatArray) -> tuple[FloatArray, FloatArray, FloatArray]:
    """Return ``a, b, c`` of ``y(t) = a + b t + c t^2``, 0 <= t <= 1, for arcs ``(n, 3, 2)``."""
    first, last, middle = arc[:, 0], arc[:, 1], arc[:, 2]
    return first, 4.0 * middle - 3.0 * first - last, 2.0 * (first + last - 2.0 * middle)


def arc_points(arc: FloatArray, t: FloatArray) -> tuple[FloatArray, FloatArray, FloatArray]:
    """Points, unit normals and ``|dy/dt|`` of arcs ``(m, 3, 2)`` at parameters ``(m, p)``."""
    a, b, c = (v[:, None, :] for v in arc_coefficients(arc))
    s = t[..., None]
    slope = b + 2.0 * s * c
    speed = np.sqrt(dot(slope, slope))
    normal = np.stack([-slope[..., 1], slope[..., 0]], axis=-1)
    normal /= np.maximum(speed, 1e-300)[..., None]
    return a + s * (b + s * c), normal, speed


def _basis(bary: FloatArray) -> tuple[FloatArray, FloatArray, FloatArray]:
    """Quadratic basis ``(..., 6)`` at barycentric points, and its slopes in ``u`` and ``v``."""
    p, q, r = bary[..., 0], bary[..., 1], bary[..., 2]  # 1 - u - v, u, v
    zero = np.zeros_like(p)
    value = [p * (2 * p - 1), q * (2 * q - 1), r * (2 * r - 1), 4 * p * q, 4 * q * r, 4 * r * p]
    du = [1 - 4 * p, 4 * q - 1, zero, 4 * (p - q), 4 * r, -4 * r]
    dv = [1 - 4 * p, zero, 4 * r - 1, -4 * q, 4 * q, 4 * (p - r)]
    return np.stack(value, axis=-1), np.stack(du, axis=-1), np.stack(dv, axis=-1)


def triangle_points(nodes: FloatArray, bary: FloatArray) -> tuple[FloatArray, FloatArray]:
    """Points and normals of length ``dA/(du dv)`` of facets ``(m, 6, 3)``.

    ``bary`` are barycentric points, ``(p, 3)`` (the same on every facet) or ``(m, p, 3)``.
    """
    value, du, dv = _basis(bary)
    return (
        np.asarray(np.matmul(value, nodes), dtype=np.float64),
        np.asarray(np.cross(np.matmul(du, nodes), np.matmul(dv, nodes)), dtype=np.float64),
    )


def curved_sizes(nodes: FloatArray) -> FloatArray:
    """Lengths of arcs ``(n, 3, 2)``, m, or areas of triangles ``(n, 6, 3)``, m²."""
    if nodes.shape[-1] == 2:
        t = np.broadcast_to(ARC_POINTS, (nodes.shape[0], ARC_POINTS.size))
        return np.asarray(arc_points(nodes, t)[2] @ ARC_WEIGHTS, dtype=np.float64)
    bary, weight = triangle_rule(8)
    normal = triangle_points(nodes, bary)[1]
    return np.asarray(np.linalg.norm(normal, axis=-1) @ weight, dtype=np.float64)


def triangle_rule(n: int) -> tuple[FloatArray, FloatArray]:
    """Barycentric points and weights (summing to 1/2) of the ``n * n`` collapsed Gauss rule."""
    x, w = np.polynomial.legendre.leggauss(n)
    x, w = 0.5 * (x + 1.0), 0.5 * w
    u, v = np.meshgrid(x, x, indexing="ij")
    v = v * (1.0 - u)
    bary = np.stack([1.0 - u - v, u, v], axis=-1).reshape(-1, 3)
    return np.asarray(bary, dtype=np.float64), np.outer(w * (1.0 - x), w).ravel()
