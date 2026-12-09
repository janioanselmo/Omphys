"""Facets grouped into patches of a target size (ADR 0022 §1 (b), ``patches: {size: ...}``).

Within each named boundary (a *group*), the facets are split recursively in two at the
median of their centroids along the direction of largest extent, while a set is larger
than the target size or its normals spread by more than :data:`MAX_NORMAL_ANGLE` from
their mean (so a patch on a curved or bent surface stays nearly flat). The result
depends only on the geometry: facets are ordered by quantised centroid and normal before
splitting, and patches are numbered in that order, so any numbering or partition of the
same facets gives the same patches.
"""

from __future__ import annotations

import math

import numpy as np

from omphys_heat.infrastructure.radiation.surfaces import FloatArray, IntArray

MAX_NORMAL_ANGLE = 30.0
"""Largest angle, in degrees, between a facet's normal and the mean normal of its patch."""

_QUANTUM = 2.0**-32
"""Relative grid the centroids are rounded to for the ordering (as in ``canonical``)."""


def facet_normals(coords: FloatArray) -> FloatArray:
    """Return unit normals of segments (left of ``v0 -> v1``) or triangles (right hand)."""
    if coords.shape[-1] == 2:
        tangent = coords[:, 1] - coords[:, 0]
        normal = np.stack([-tangent[:, 1], tangent[:, 0]], axis=-1)
    else:
        normal = np.cross(coords[:, 1] - coords[:, 0], coords[:, 2] - coords[:, 0])
    length = np.linalg.norm(normal, axis=1)
    return np.asarray(normal / length[:, None], dtype=np.float64)


def agglomerate(coords: FloatArray, groups: IntArray, size: float) -> IntArray:
    """Group the facets of each group into patches of about ``size``.

    Parameters
    ----------
    coords : ndarray, shape (n_facets, k, dim)
        Vertices of each facet, oriented towards the radiating side (segments in 2D,
        triangles in 3D), m.
    groups : ndarray of int, shape (n_facets,)
        Group (named boundary) of each facet; patches never cross groups.
    size : float
        Largest extent of a patch along any coordinate direction, m (positive).

    Returns
    -------
    ndarray of int, shape (n_facets,)
        Patch of each facet, numbered ``0 .. n_patches - 1``: by group, then in the
        order of the recursive splitting.

    Raises
    ------
    ValueError
        If ``size`` is not positive or the shapes do not match.
    """
    if not size > 0:
        raise ValueError(f"the patch size must be positive, got {size}")
    coords = np.asarray(coords, dtype=np.float64)
    groups = np.asarray(groups, dtype=np.int64)
    if coords.ndim != 3 or groups.shape != (coords.shape[0],):
        raise ValueError("coords must have shape (n, k, dim) and groups shape (n,)")
    n = coords.shape[0]
    centroids = coords.mean(axis=1)
    normals = facet_normals(coords)
    low, high = coords.min(axis=1), coords.max(axis=1)
    scale = max(float(np.abs(coords).max(initial=0.0)), 1e-300)
    keys = np.round(np.concatenate([centroids, normals * scale], axis=1) / (scale * _QUANTUM))
    order = np.lexsort(keys.T[::-1])  # by quantised centroid, then normal
    rank = np.empty(n, dtype=np.int64)
    rank[order] = np.arange(n)
    cos_limit = math.cos(math.radians(MAX_NORMAL_ANGLE))
    patches = np.full(n, -1, dtype=np.int64)
    count = 0
    for group in np.unique(groups):
        members = order[groups[order] == group]
        stack = [members]
        while stack:
            facets = stack.pop()
            extent = high[facets].max(axis=0) - low[facets].min(axis=0)
            mean = normals[facets].sum(axis=0)
            length = float(np.linalg.norm(mean))
            flat = length > 0 and float((normals[facets] @ mean).min()) >= cos_limit * length
            if facets.size == 1 or (float(extent.max()) <= size and flat):
                patches[facets] = count
                count += 1
                continue
            spread = centroids[facets].max(axis=0) - centroids[facets].min(axis=0)
            axis = int(np.argmax(spread))
            sort = np.lexsort((rank[facets], centroids[facets, axis]))
            half = facets.size // 2
            # second half pushed first: the first half is numbered first
            stack.append(facets[sort[half:]])
            stack.append(facets[sort[:half]])
    return patches
