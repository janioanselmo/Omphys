"""Canonical order of a radiating surface and the view factor cache key (ADR 0022, §2).

The same geometry may reach the view factor code with its facets, vertices and patches
in any order (another mesh numbering, another MPI partition). The computation is done
in a **canonical order** that depends only on the geometry, so the factors come out
bitwise identical, and the same order gives a key for the cache:

- coordinates are quantised to ``2**-32`` of the surface's size (integers, free of
  round-off) only to *sort*; the computation uses the original coordinates;
- each triangle is rotated (cyclically, keeping its orientation) to start at its
  smallest vertex in lexicographic order;
- facets are sorted lexicographically by their quantised vertices; patches by their
  smallest facet; facets of a patch stay together, in facet order.

The cache key is the SHA-256 of the algorithm version, the settings and the canonical
coordinates and grouping (ADR 0022 sorts patches by rounded centroid first; sorting by
quantised vertices gives the same independence from the numbering, with integers).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

import numpy as np

from omphys_heat.infrastructure.radiation.surfaces import FloatArray, IntArray, SurfaceMesh

ALGORITHM_VERSION = 1
"""Version of the view factor algorithms; bumping it invalidates every cache entry."""

_QUANTUM = 2.0**-32


@dataclass(frozen=True, slots=True, eq=False)
class CanonicalSurface:
    """A surface mesh in canonical order.

    Attributes
    ----------
    coords : ndarray, shape (n_facets, k, dim)
        Facet coordinates in canonical facet order (triangles rotated), m.
    facet_patch : ndarray of int, shape (n_facets,)
        Canonical patch index of each canonical facet (non-decreasing).
    facet_order : ndarray of int, shape (n_facets,)
        Index in the original mesh of each canonical facet.
    patch_order : ndarray of int, shape (n_patches,)
        Original patch index of each canonical patch.
    scale : float
        Largest extent of the surface's bounding box, m.
    digest_bytes : bytes
        Geometry part of the cache key.
    midpoints : ndarray, shape (n_facets, 1 or 3, dim), or None
        Middle nodes of curved facets, in the order of ``coords``, m.
    """

    coords: FloatArray
    facet_patch: IntArray
    facet_order: IntArray
    patch_order: IntArray
    scale: float
    digest_bytes: bytes
    midpoints: FloatArray | None = None


def canonicalize(mesh: SurfaceMesh) -> CanonicalSurface:
    """Put a surface mesh in canonical order.

    Parameters
    ----------
    mesh : SurfaceMesh
        Facets and patches in any order.

    Returns
    -------
    CanonicalSurface
    """
    coords = mesh.facet_coordinates
    n, k, dim = coords.shape
    low = coords.reshape(-1, dim).min(axis=0)
    scale = float((coords.reshape(-1, dim).max(axis=0) - low).max())
    quantum = max(scale, 1e-300) * _QUANTUM
    quant = np.rint((coords - low) / quantum).astype(np.int64)
    mids = mesh.midpoints
    if k == 3:
        flat = quant.reshape(-1, dim)
        order = np.lexsort(flat.T[::-1])
        rank = np.empty(n * k, dtype=np.int64)
        rank[order] = np.arange(n * k)
        first = np.argmin(rank.reshape(n, k), axis=1)
        rot = (first[:, None] + np.arange(k)[None, :]) % k
        coords = np.take_along_axis(coords, rot[..., None], axis=1)
        quant = np.take_along_axis(quant, rot[..., None], axis=1)
        if mids is not None:
            mids = np.take_along_axis(mids, rot[..., None], axis=1)
    keys = quant.reshape(n, -1)
    by_key = np.lexsort(keys.T[::-1])
    facet_rank = np.empty(n, dtype=np.int64)
    facet_rank[by_key] = np.arange(n)
    first_rank = np.full(mesh.n_patches, n, dtype=np.int64)
    np.minimum.at(first_rank, mesh.patches, facet_rank)
    patch_order = np.argsort(first_rank, kind="stable").astype(np.int64)
    canon_of_patch = np.empty_like(patch_order)
    canon_of_patch[patch_order] = np.arange(patch_order.size)
    patch_c = canon_of_patch[mesh.patches]
    facet_order = np.lexsort((facet_rank, patch_c)).astype(np.int64)
    facet_patch = patch_c[facet_order]
    digest = hashlib.sha256()
    digest.update(np.ascontiguousarray(quant[facet_order]).astype("<i8").tobytes())
    digest.update(np.bincount(facet_patch).astype("<i8").tobytes())
    digest.update(np.asarray([quantum, *low], dtype="<f8").tobytes())
    if mids is not None:
        mids = np.ascontiguousarray(mids[facet_order])
        digest.update(np.rint((mids - low) / quantum).astype("<i8").tobytes())
    return CanonicalSurface(
        coords=np.ascontiguousarray(coords[facet_order]),
        facet_patch=facet_patch,
        facet_order=facet_order,
        patch_order=patch_order,
        scale=scale,
        digest_bytes=digest.digest(),
        midpoints=mids,
    )


def cache_key(canon: CanonicalSurface, settings: dict[str, Any]) -> str:
    """SHA-256 key of a view factor computation.

    Parameters
    ----------
    canon : CanonicalSurface
        The surface in canonical order.
    settings : dict
        Everything else the factors depend on (method and its parameters, the model's
        dimension, sectors of revolution), JSON-serialisable.

    Returns
    -------
    str
        64 hexadecimal digits.
    """
    digest = hashlib.sha256()
    header = {"algorithm_version": ALGORITHM_VERSION, **settings}
    digest.update(json.dumps(header, sort_keys=True).encode())
    digest.update(canon.digest_bytes)
    return digest.hexdigest()
