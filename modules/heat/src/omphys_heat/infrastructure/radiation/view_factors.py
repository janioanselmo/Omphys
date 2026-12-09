"""View factors between patches of a radiating surface (ADR 0022, §2).

:func:`compute_view_factors` handles 3D surfaces (triangles) and 2D planar ones
(segments, per metre of depth); :func:`compute_axisymmetric_view_factors` revolves a 2D
axisymmetric surface into a virtual 3D one and reuses the 3D code (answer 6), computing
only the rows of one azimuthal sector (the others follow by symmetry).

Facet pairs are visited once each (``i < j``) in the canonical order of
:mod:`~omphys_heat.infrastructure.radiation.canonical`, so the exchange areas are
symmetric by construction and the same for any numbering of the input. With occlusion
(the hybrid method) the unobstructed exchange area of each pair is multiplied by the
visibility fraction of :mod:`~omphys_heat.infrastructure.radiation.occlusion`.

The result is the matrix of exchange areas ``S_ab = A_a F_ab`` between patches; the
reciprocity and summation correction is the separate step
:func:`~omphys_heat.infrastructure.radiation.correction.correct_view_factors`.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import numpy as np

from omphys_heat.infrastructure.radiation.canonical import (
    CanonicalSurface,
    cache_key,
    canonicalize,
)
from omphys_heat.infrastructure.radiation.occlusion import (
    BoundingVolumeHierarchy,
    potential_blockers,
    visibility,
)
from omphys_heat.infrastructure.radiation.surfaces import (
    FloatArray,
    IntArray,
    SurfaceMesh,
    facet_normals,
    facet_sizes,
    revolve,
)
from omphys_heat.infrastructure.radiation.unobstructed import (
    exchange_areas_2d,
    exchange_areas_3d,
)

METHODS = ("auto", "unobstructed", "hybrid")
"""``auto``: hybrid, with only the facets that can block in the hierarchy (none, and no
rays, on a convex enclosure); ``unobstructed``: closed form and quadrature only (wrong
where something blocks the view); ``hybrid``: rays for every pair against every facet
(the same factors as ``auto``, slower: a check of the culling)."""

_PAIRS_PER_BLOCK = 500_000
_TOLERANCE = 1e-9
"""Distance, relative to the surface's size, below which a point counts as on a plane."""


@dataclass(frozen=True, slots=True)
class ViewFactorSettings:
    """Numerical settings of the view factor computation (``discretization.surface_to_surface``).

    Parameters
    ----------
    method : str
        One of :data:`METHODS`.
    rays : int
        Rays per facet pair for the visibility fraction (at least 1).
    max_subdivision : int
        Largest depth (0 to 12) of the adaptive subdivision of a facet near another
        (3D). Each level cuts the error of adjacent facets by about 4 and adds about
        ``3 * 2**level`` subtriangles per adjacent pair.
    """

    method: str = "auto"
    rays: int = 16
    max_subdivision: int = 6

    def __post_init__(self) -> None:
        """Check the settings."""
        if self.method not in METHODS:
            raise ValueError(f"method must be one of {', '.join(METHODS)}, not {self.method!r}")
        if self.rays < 1:
            raise ValueError("rays must be at least 1")
        if not 0 <= self.max_subdivision <= 12:
            raise ValueError("max_subdivision must be between 0 and 12")

    def as_dict(self) -> dict[str, Any]:
        """Return the settings as a JSON-serialisable mapping (part of the cache key)."""
        return {"method": self.method, "rays": self.rays, "max_subdivision": self.max_subdivision}


@dataclass(frozen=True, slots=True, eq=False)
class ViewFactors:
    """Exchange areas between the patches of a surface, before correction.

    Attributes
    ----------
    exchange_areas : ndarray, shape (n_patches, n_patches)
        ``S_ab = A_a F_ab``: m² in 3D and axisymmetric models, m (per metre of depth) on
        planar 2D models. Indexed by the patch numbers of the input mesh.
    areas : ndarray, shape (n_patches,)
        Patch areas ``A_a`` (m², or m on planar 2D models; the faceted area of the ring
        on axisymmetric models).
    key : str
        Cache key (:func:`~omphys_heat.infrastructure.radiation.canonical.cache_key`).
    occluded : bool
        Whether rays were cast for the visibility.
    patch_order : ndarray of int, shape (n_patches,)
        Input patch number of each canonical patch (used by the cache).
    """

    exchange_areas: FloatArray
    areas: FloatArray
    key: str
    occluded: bool
    patch_order: IntArray

    @property
    def factors(self) -> FloatArray:
        """View factors ``F_ab = S_ab / A_a`` (dimensionless)."""
        return np.asarray(self.exchange_areas / self.areas[:, None], dtype=np.float64)

    @property
    def row_sums(self) -> FloatArray:
        """``Σ_b F_ab`` for each patch: 1 for a patch inside a closed enclosure."""
        return np.asarray(self.factors.sum(axis=1), dtype=np.float64)


def compute_view_factors(
    mesh: SurfaceMesh, settings: ViewFactorSettings | None = None
) -> ViewFactors:
    """View factors between the patches of a 3D or planar 2D surface.

    Parameters
    ----------
    mesh : SurfaceMesh
        Triangles (3D) or segments (2D planar, infinitely long strips), oriented
        towards the radiating side.
    settings : ViewFactorSettings, optional
        Method and resolution; the defaults of ADR 0022.

    Returns
    -------
    ViewFactors
    """
    settings = settings or ViewFactorSettings()
    canon = canonicalize(mesh)
    exchange, areas, occluded = _exchange(canon, mesh.n_patches, settings, rows=None, weight=1.0)
    key = cache_key(canon, {**settings.as_dict(), "dimension": mesh.dim, "axisymmetric": False})
    return _in_input_order(exchange, areas, canon.patch_order, key, occluded)


def compute_axisymmetric_view_factors(
    mesh: SurfaceMesh, sectors: int = 64, settings: ViewFactorSettings | None = None
) -> ViewFactors:
    """View factors between rings of a 2D axisymmetric surface, by revolution.

    The ``(r, z)`` segments are revolved into ``sectors`` azimuthal sectors
    (:func:`~omphys_heat.infrastructure.radiation.surfaces.revolve`) and the 3D factors
    of the facets of one sector to all the others, times ``sectors``, give the ring
    factors. The faceting error is ``O(sectors**-2)``.

    Parameters
    ----------
    mesh : SurfaceMesh
        2D mesh with coordinates ``(r, z)`` in metres.
    sectors : int
        Azimuthal sectors of the virtual 3D surface.
    settings : ViewFactorSettings, optional
        Method and resolution.

    Returns
    -------
    ViewFactors
        Exchange areas in m² between the rings.
    """
    settings = settings or ViewFactorSettings()
    canon2 = canonicalize(mesh)
    n2 = canon2.coords.shape[0]
    flat = SurfaceMesh(
        canon2.coords.reshape(-1, 2),
        np.arange(2 * n2, dtype=np.int64).reshape(n2, 2),
        canon2.facet_patch,
    )
    revolved = revolve(flat, sectors)
    canon3 = canonicalize(revolved.mesh)
    rows = np.nonzero(revolved.sector[canon3.facet_order] == 0)[0].astype(np.int64)
    exchange3, areas3, occluded = _exchange(
        canon3, mesh.n_patches, settings, rows=rows, weight=float(sectors)
    )
    # canon3's patch numbers -> canon2's patch numbers (the revolved mesh's own).
    exchange = np.empty_like(exchange3)
    exchange[np.ix_(canon3.patch_order, canon3.patch_order)] = exchange3
    areas = np.empty_like(areas3)
    areas[canon3.patch_order] = areas3
    key = cache_key(
        canon2,
        {**settings.as_dict(), "dimension": 2, "axisymmetric": True, "sectors": sectors},
    )
    return _in_input_order(exchange, areas, canon2.patch_order, key, occluded)


def _in_input_order(
    exchange: FloatArray, areas: FloatArray, patch_order: IntArray, key: str, occluded: bool
) -> ViewFactors:
    """Reorder canonical patch arrays to the input's patch numbers."""
    s = np.empty_like(exchange)
    s[np.ix_(patch_order, patch_order)] = exchange
    a = np.empty_like(areas)
    a[patch_order] = areas
    return ViewFactors(s, a, key, occluded, patch_order)


def _pair_blocks(n: int, rows: IntArray | None) -> Iterator[tuple[IntArray, IntArray]]:
    """Facet pairs in a fixed order: ``i < j`` for all rows, or ``rows x all`` (``i != j``)."""
    if rows is None:
        step = max(1, _PAIRS_PER_BLOCK // max(n, 1))
        for begin in range(0, n, step):
            ii = np.arange(begin, min(begin + step, n), dtype=np.int64)
            i, j = np.nonzero(np.arange(n)[None, :] > ii[:, None])
            yield ii[i], j.astype(np.int64)
        return
    step = max(1, _PAIRS_PER_BLOCK // max(n, 1))
    for begin in range(0, rows.size, step):
        ii = rows[begin : begin + step]
        i = np.repeat(ii, n)
        j = np.tile(np.arange(n, dtype=np.int64), ii.size)
        keep = i != j
        yield i[keep], j[keep]


def _ahead(facets: FloatArray, point: FloatArray, normal: FloatArray) -> FloatArray:
    """Largest signed distance of each facet's vertices from a plane, m."""
    rel = facets - point[:, None, :]
    dist = rel[..., 0] * normal[:, 0, None]
    for d in range(1, facets.shape[-1]):
        dist += rel[..., d] * normal[:, d, None]
    return np.asarray(dist.max(axis=1), dtype=np.float64)


def _exchange(
    canon: CanonicalSurface,
    n_patches: int,
    settings: ViewFactorSettings,
    rows: IntArray | None,
    weight: float,
) -> tuple[FloatArray, FloatArray, bool]:
    """Patch exchange areas (canonical order), patch areas and whether rays were cast."""
    coords = canon.coords
    n, _, dim = coords.shape
    areas = facet_sizes(coords)
    normals = facet_normals(coords)
    centroids = coords.mean(axis=1)
    tol = _TOLERANCE * canon.scale
    patch = canon.facet_patch
    bvh = None
    if settings.method == "hybrid":
        bvh = BoundingVolumeHierarchy(coords)
    elif settings.method == "auto":
        blockers = potential_blockers(coords, normals, tol)
        if blockers.size:
            bvh = BoundingVolumeHierarchy(coords[blockers], blockers)
    occluded = bvh is not None
    exchange = np.zeros((n_patches, n_patches))
    for first, second in _pair_blocks(n, rows):
        # Vertices of each facet relative to the other's plane: a pair where either is
        # entirely on or behind the other's plane exchanges nothing (also coplanar ones).
        ahead_2 = _ahead(coords[second], centroids[first], normals[first])
        ahead_1 = _ahead(coords[first], centroids[second], normals[second])
        live = np.nonzero((ahead_1 > tol) & (ahead_2 > tol))[0]
        i, j = first[live], second[live]
        s = np.zeros(first.size)
        if dim == 3:
            swap = (areas[j] < areas[i]) | ((areas[j] == areas[i]) & (j < i))
            outer, inner = np.where(swap, j, i), np.where(swap, i, j)
            s[live] = exchange_areas_3d(
                coords[outer],
                coords[inner],
                normals[outer],
                normals[inner],
                settings.max_subdivision,
                tol,
            )
        else:
            lo, hi = np.minimum(i, j), np.maximum(i, j)
            s[live] = exchange_areas_2d(coords[lo], coords[hi], normals[lo], normals[hi], tol)
        if bvh is not None:
            seen = np.nonzero(s > 0.0)[0]
            s[seen] *= visibility(coords, normals, bvh, first[seen], second[seen], settings.rays)
        if rows is None:
            np.add.at(exchange, (patch[first], patch[second]), s)
            np.add.at(exchange, (patch[second], patch[first]), s)
        else:
            np.add.at(exchange, (patch[first], patch[second]), weight * s)
    patch_areas = np.zeros(n_patches)
    np.add.at(patch_areas, patch, areas)
    return exchange, patch_areas, occluded
