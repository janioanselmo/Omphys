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

Curved facets (``SurfaceMesh.midpoints``) have their own exchange areas, view of themselves and
visibility (:mod:`~omphys_heat.infrastructure.radiation.curved`); the rest is the same.

The result is the matrix of exchange areas ``S_ab = A_a F_ab`` between patches; the
reciprocity and summation correction is the separate step
:func:`~omphys_heat.infrastructure.radiation.correction.correct_view_factors`.

**Distributed rows** (ADR 0022 §4 (b)). Given a communicator (``rank``, ``size`` and
``allgather``, as mpi4py's), the facets (rows) are split among the processes in whole
blocks of the canonical order, the same blocks for any number of processes; each
process computes the exchange areas of its facets with every facet (both ``i -> j``
and ``j -> i``: twice the pairs of the serial path, but in parallel), summed into
patches per facet, and the rows are gathered and summed into patches in canonical facet
order. The geometry is replicated, so every process can
compute any row, and the result is the same, bit for bit, on any number of processes.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np

from omphys_heat.infrastructure.radiation.canonical import (
    CanonicalSurface,
    cache_key,
    canonicalize,
)
from omphys_heat.infrastructure.radiation.curved import CurvedFacets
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

CURVED_VERSION = 1
"""Version of the algorithms for curved facets, in the cache key of those surfaces only."""

FLAT_RAYS_VERSION = 2
"""Version of the visibility of flat facets, in the cache key of the methods that may cast rays.

2 (2026-12-28): the ends of the rays from one sequence, and the kernel of strips in planar 2D."""

AXISYMMETRIC_SECTORS = 64
"""Azimuthal sectors of the revolved surface of an axisymmetric model, by default."""

CURVED_SECTORS = 32
"""The same for a surface with curved facets: its sectors follow the circle of revolution."""


class Communicator(Protocol):
    """What the distributed computation needs of a communicator (mpi4py's has it)."""

    @property
    def rank(self) -> int:
        """Number of this process."""
        ...

    @property
    def size(self) -> int:
        """Number of processes."""
        ...

    def allgather(self, sendobj: Any) -> list[Any]:
        """Gather one object from every process, in rank order, on every process."""
        ...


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


def view_factor_key(
    mesh: SurfaceMesh, settings: ViewFactorSettings, sectors: int | None = None
) -> str:
    """Cache key of the view factors of ``mesh`` (before computing them).

    Parameters
    ----------
    mesh : SurfaceMesh
        The surface (the 2D ``(r, z)`` one on axisymmetric models).
    settings : ViewFactorSettings
        Method and resolution.
    sectors : int or None
        Sectors of revolution on an axisymmetric model; ``None`` otherwise.

    Returns
    -------
    str
        The key :func:`compute_view_factors` or :func:`compute_axisymmetric_view_factors`
        gives the result.
    """
    canon = canonicalize(mesh)
    if sectors is None:
        extra: dict[str, Any] = {"dimension": mesh.dim, "axisymmetric": False}
    else:
        extra = {"dimension": 2, "axisymmetric": True, "sectors": sectors}
    if canon.midpoints is not None:
        extra["curved"] = CURVED_VERSION
    elif settings.method != "unobstructed":
        extra["flat_rays"] = FLAT_RAYS_VERSION
    return cache_key(canon, {**settings.as_dict(), **extra})


def compute_view_factors(
    mesh: SurfaceMesh,
    settings: ViewFactorSettings | None = None,
    comm: Communicator | None = None,
) -> ViewFactors:
    """View factors between the patches of a 3D or planar 2D surface.

    Parameters
    ----------
    mesh : SurfaceMesh
        Triangles (3D) or segments (2D planar, infinitely long strips), oriented
        towards the radiating side. With ``comm``, the same on every process.
    settings : ViewFactorSettings, optional
        Method and resolution; the defaults of ADR 0022.
    comm : Communicator, optional
        Distribute the rows among the processes (see the module docstring); every
        process gets the whole result. ``None``: the serial path (each pair once).

    Returns
    -------
    ViewFactors
    """
    settings = settings or ViewFactorSettings()
    canon = canonicalize(mesh)
    exchange, areas, occluded = _exchange(
        canon, mesh.n_patches, settings, rows=None, weight=1.0, comm=comm
    )
    key = view_factor_key(mesh, settings)
    return _in_input_order(exchange, areas, canon.patch_order, key, occluded)


def compute_axisymmetric_view_factors(
    mesh: SurfaceMesh,
    sectors: int = AXISYMMETRIC_SECTORS,
    settings: ViewFactorSettings | None = None,
    comm: Communicator | None = None,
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
    comm : Communicator, optional
        Distribute the rows of sector 0 among the processes (see the module docstring).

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
        canon2.midpoints,
    )
    revolved = revolve(flat, sectors)
    canon3 = canonicalize(revolved.mesh)
    rows = np.nonzero(revolved.sector[canon3.facet_order] == 0)[0].astype(np.int64)
    exchange3, areas3, occluded = _exchange(
        canon3, mesh.n_patches, settings, rows=rows, weight=float(sectors), comm=comm
    )
    # canon3's patch numbers -> canon2's patch numbers (the revolved mesh's own).
    exchange = np.empty_like(exchange3)
    exchange[np.ix_(canon3.patch_order, canon3.patch_order)] = exchange3
    areas = np.empty_like(areas3)
    areas[canon3.patch_order] = areas3
    key = view_factor_key(mesh, settings, sectors)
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


def _pair_blocks(
    n: int, rows: IntArray | None, themselves: bool = False
) -> Iterator[tuple[IntArray, IntArray]]:
    """Facet pairs in a fixed order: ``i < j`` for all rows, or ``rows x all`` (``i != j``).

    ``themselves`` adds the pairs ``i, i``.
    """
    if rows is None:
        step = max(1, _PAIRS_PER_BLOCK // max(n, 1))
        for begin in range(0, n, step):
            ii = np.arange(begin, min(begin + step, n), dtype=np.int64)
            i, j = np.nonzero(np.arange(n)[None, :] > ii[:, None] - int(themselves))
            yield ii[i], j.astype(np.int64)
        return
    step = max(1, _PAIRS_PER_BLOCK // max(n, 1))
    for begin in range(0, rows.size, step):
        ii = rows[begin : begin + step]
        i = np.repeat(ii, n)
        j = np.tile(np.arange(n, dtype=np.int64), ii.size)
        keep = (i != j) | themselves
        yield i[keep], j[keep]


def _curved_exchange(
    facets: CurvedFacets,
    first: IntArray,
    second: IntArray,
    settings: ViewFactorSettings,
    occluded: bool,
) -> FloatArray:
    """Exchange areas of pairs of curved facets, with what blocks the view between them."""
    s = np.zeros(first.size)
    same = first == second
    own = np.nonzero(same)[0]
    s[own] = facets.with_itself(first[own])
    others = np.nonzero(~same)[0]
    live = others[facets.facing(first[others], second[others])]
    s[live] = facets.exchange(first[live], second[live], settings.max_subdivision)
    if occluded:
        seen = np.nonzero(s > 0.0)[0]
        s[seen] *= facets.visibility(first[seen], second[seen], settings.rays)
    return s


def _ahead(facets: FloatArray, point: FloatArray, normal: FloatArray) -> FloatArray:
    """Largest signed distance of each facet's vertices from a plane, m."""
    rel = facets - point[:, None, :]
    dist = rel[..., 0] * normal[:, 0, None]
    for d in range(1, facets.shape[-1]):
        dist += rel[..., d] * normal[:, d, None]
    return np.asarray(dist.max(axis=1), dtype=np.float64)


def _flat_exchange(
    coords: FloatArray,
    areas: FloatArray,
    normals: FloatArray,
    centroids: FloatArray,
    bvh: BoundingVolumeHierarchy | None,
    first: IntArray,
    second: IntArray,
    settings: ViewFactorSettings,
    tol: float,
) -> FloatArray:
    """Exchange areas of pairs of flat facets, with what blocks the view between them."""
    # Vertices of each facet relative to the other's plane: a pair where either is
    # entirely on or behind the other's plane exchanges nothing (also coplanar ones).
    ahead_2 = _ahead(coords[second], centroids[first], normals[first])
    ahead_1 = _ahead(coords[first], centroids[second], normals[second])
    live = np.nonzero((ahead_1 > tol) & (ahead_2 > tol))[0]
    i, j = first[live], second[live]
    s = np.zeros(first.size)
    if coords.shape[-1] == 3:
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
    return s


def _exchange(
    canon: CanonicalSurface,
    n_patches: int,
    settings: ViewFactorSettings,
    rows: IntArray | None,
    weight: float,
    comm: Communicator | None = None,
) -> tuple[FloatArray, FloatArray, bool]:
    """Patch exchange areas (canonical order), patch areas and whether rays were cast.

    With ``comm``, the rows (every facet, or ``rows``) are split among the processes and
    gathered (see the module docstring).
    """
    coords = canon.coords
    n = coords.shape[0]
    tol = _TOLERANCE * canon.scale
    curved = None if canon.midpoints is None else CurvedFacets(coords, canon.midpoints, tol)
    areas = facet_sizes(coords) if curved is None else curved.areas
    normals = facet_normals(coords)
    centroids = coords.mean(axis=1)
    patch = canon.facet_patch
    bvh = None
    if curved is not None:
        occluded = settings.method != "unobstructed" and curved.build_blockers(settings.method)
    elif settings.method == "hybrid":
        bvh = BoundingVolumeHierarchy(coords)
    elif settings.method == "auto":
        blockers = potential_blockers(coords, normals, tol)
        if blockers.size:
            bvh = BoundingVolumeHierarchy(coords[blockers], blockers)
    if curved is None:
        occluded = bvh is not None
    every = np.arange(n, dtype=np.int64) if rows is None else rows
    if comm is not None:
        # Whole blocks of _pair_blocks per process: the blocks (and so the order of every
        # sum inside the quadrature) are the same on any number of processes.
        step = max(1, _PAIRS_PER_BLOCK // max(n, 1))
        blocks = -(-every.size // step)
        begin = step * ((blocks * comm.rank) // comm.size)
        end = step * ((blocks * (comm.rank + 1)) // comm.size)
        mine = every[begin:end]
        where = np.full(n, -1, dtype=np.int64)
        where[mine] = np.arange(mine.size)
        partial = np.zeros((mine.size, n_patches))
        rows = mine
    exchange = np.zeros((n_patches, n_patches))
    for first, second in _pair_blocks(n, rows, themselves=curved is not None):
        if curved is not None:
            s = _curved_exchange(curved, first, second, settings, occluded)
        else:
            s = _flat_exchange(
                coords, areas, normals, centroids, bvh, first, second, settings, tol
            )
        if comm is not None:
            np.add.at(partial, (where[first], patch[second]), s)
        elif rows is None:
            np.add.at(exchange, (patch[first], patch[second]), s)
            np.add.at(exchange, (patch[second], patch[first]), np.where(first == second, 0.0, s))
        else:
            np.add.at(exchange, (patch[first], patch[second]), weight * s)
    if comm is not None:
        gathered = np.concatenate(comm.allgather(partial), axis=0)
        np.add.at(exchange, patch[every], weight * gathered)
    patch_areas = np.zeros(n_patches)
    np.add.at(patch_areas, patch, areas)
    return exchange, patch_areas, occluded
