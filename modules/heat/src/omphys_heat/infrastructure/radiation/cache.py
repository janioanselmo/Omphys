"""Storage of computed view factors (ADR 0022, §2 "Caching"; answer 8).

View factors depend only on the radiating geometry, the patches and the method
settings, which the cache key covers. They are stored as ``.npz`` in **canonical patch
order**, so a later run with the same geometry numbered differently (another mesh
numbering, another MPI partition) reads them back in its own order. By default the file
lives next to the results, ``results/<name>/cache/`` + :func:`cache_file_name`; choosing
the directory is the caller's (the heat formulation's enclosures, ADR 0022 PR 4).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from omphys_heat.infrastructure.radiation.canonical import ALGORITHM_VERSION, canonicalize
from omphys_heat.infrastructure.radiation.surfaces import SurfaceMesh
from omphys_heat.infrastructure.radiation.view_factors import ViewFactors


def cache_file_name(key: str) -> str:
    """File name of the cache entry with ``key``: ``view_factors-<key>.npz``."""
    return f"view_factors-{key}.npz"


def save_view_factors(path: Path, view_factors: ViewFactors) -> None:
    """Write view factors to an ``.npz`` file, in canonical patch order.

    Parameters
    ----------
    path : Path
        File to write (its directory is created).
    view_factors : ViewFactors
        The computed factors.
    """
    order = view_factors.patch_order
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as stream:
        np.savez(
            stream,
            key=np.array(view_factors.key),
            algorithm_version=np.array(ALGORITHM_VERSION),
            exchange_areas=view_factors.exchange_areas[np.ix_(order, order)],
            areas=view_factors.areas[order],
            occluded=np.array(view_factors.occluded),
        )


def load_view_factors(path: Path, mesh: SurfaceMesh, key: str) -> ViewFactors | None:
    """Read view factors for ``mesh`` if the file holds the entry with ``key``.

    Parameters
    ----------
    path : Path
        The cache file.
    mesh : SurfaceMesh
        The surface the factors are wanted for (the 2D mesh on axisymmetric models),
        numbered as the caller numbers it.
    key : str
        Expected key (``ViewFactors.key`` of a computation with the same settings, or
        :func:`~omphys_heat.infrastructure.radiation.canonical.cache_key`).

    Returns
    -------
    ViewFactors or None
        The factors in ``mesh``'s patch numbering, or ``None`` when the file does not
        exist or holds another key or algorithm version (a miss).
    """
    if not path.is_file():
        return None
    with np.load(path, allow_pickle=False) as data:
        if str(data["key"]) != key or int(data["algorithm_version"]) != ALGORITHM_VERSION:
            return None
        exchange_c = np.asarray(data["exchange_areas"], dtype=np.float64)
        areas_c = np.asarray(data["areas"], dtype=np.float64)
        occluded = bool(data["occluded"])
    order = canonicalize(mesh).patch_order
    if order.size != areas_c.size:
        return None
    exchange = np.empty_like(exchange_c)
    exchange[np.ix_(order, order)] = exchange_c
    areas = np.empty_like(areas_c)
    areas[order] = areas_c
    return ViewFactors(exchange, areas, key, occluded, order)
