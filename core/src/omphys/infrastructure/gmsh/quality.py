"""Quality of the cells of a Gmsh mesh (RF-04): SICN and gamma, per region and overall.

``gmsh.model.mesh.getElementQualities`` gives, per element:

- ``minSICN``: the minimum of the signed inverse condition number of the
  Jacobian, in [-1, 1]; 1 for the equilateral simplex, near 0 for a flat
  (degenerate) one, negative for an inverted one;
- ``gamma``: the ratio of the inscribed to the circumscribed radius, scaled
  to 1 for the equilateral simplex; near 0 for a flat or needle-like one.

On second-order cells Gmsh takes the minimum of SICN over the curved cell, and
gamma of the straight cell with the same vertices.

Cells of dimension 1 (segments) are always ideal: an interval mesh gets no
report. Gmsh and numpy are imported by the caller or inside the functions
(infrastructure rule).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from omphys.application.ports.simulation import MESH_QUALITY_WARNING
from omphys.infrastructure.gmsh.curved import cell_centroid

MEASURES = {"sicn": "minSICN", "gamma": "gamma"}
"""Name in the report and Gmsh's name of each quality measure."""

PERCENTILES = (1, 5, 50)
WORST = 5
"""Number of worst elements (lowest SICN) listed, with their centroids."""


def _statistics(values: Any) -> dict[str, float]:
    """Minimum, mean and percentiles (``p1``, ``p5``, ``p50``) of a non-empty array."""
    import numpy as np

    entry = {"min": float(np.min(values)), "mean": float(np.mean(values))}
    for p in PERCENTILES:
        entry[f"p{p}"] = float(np.percentile(values, p))
    return entry


def _summary(sicn: Any, gamma: Any, threshold: float) -> dict[str, Any]:
    import numpy as np

    return {
        "elements": int(sicn.size),
        "sicn": _statistics(sicn),
        "gamma": _statistics(gamma),
        "below_threshold": int(np.count_nonzero(sicn < threshold)),
        "inverted": int(np.count_nonzero(sicn <= 0.0)),
    }


def mesh_quality(
    gmsh: Any,
    dimension: int,
    region_tags: Mapping[str, int],
    *,
    scale: float = 1.0,
    threshold: float = MESH_QUALITY_WARNING,
    optimized: bool | None = None,
) -> dict[str, Any]:
    """Quality report of the cells of the meshed regions of the current Gmsh model.

    Parameters
    ----------
    gmsh : module
        The initialised ``gmsh`` module, with a mesh of dimension ``dimension``.
    dimension : int
        Dimension of the regions' cells.
    region_tags : mapping of str to int
        Physical tag of each region.
    scale : float, optional
        Factor that takes the mesh coordinates to metres (for the centroids).
    threshold : float, optional
        SICN under which a cell counts in ``below_threshold`` (default
        :data:`MESH_QUALITY_WARNING`).
    optimized : bool, optional
        Whether ``mesh.optimize`` was on, for the report; ``None`` where it does not apply.

    Returns
    -------
    dict
        Empty for a 1D mesh or one without region cells. Otherwise
        ``elements``, ``sicn`` and ``gamma`` (``min``, ``mean``, ``p1``, ``p5``,
        ``p50``), ``below_threshold`` and ``inverted`` (SICN <= 0) counts, the
        same per region under ``regions``, ``threshold`` and ``worst``: the
        :data:`WORST` cells of lowest SICN with ``element`` (Gmsh tag),
        ``region``, ``sicn``, ``gamma`` and ``centroid`` (m); and ``optimized``, if given.
    """
    import numpy as np

    if dimension < 2:
        return {}
    tags: list[Any] = []
    owners: list[Any] = []
    for index, physical in enumerate(region_tags.values()):
        found = [
            np.asarray(element_tags, dtype=np.int64)
            for entity in gmsh.model.getEntitiesForPhysicalGroup(dimension, physical)
            for element_tags in gmsh.model.mesh.getElements(dimension, int(entity))[1]
        ]
        if not found:
            continue
        region = np.concatenate(found)
        tags.append(region)
        owners.append(np.full(region.size, index))
    if not tags:
        return {}
    every = np.concatenate(tags)
    owner = np.concatenate(owners)
    region_names = list(region_tags)
    values = {
        key: np.asarray(gmsh.model.mesh.getElementQualities(every.tolist(), gmsh_name))
        for key, gmsh_name in MEASURES.items()
    }
    report = quality_report(
        values["sicn"],
        values["gamma"],
        owner,
        region_names,
        every,
        lambda i: cell_centroid(gmsh, int(every[i]), scale),
        threshold,
    )
    return report if optimized is None else {**report, "optimized": optimized}


def quality_report(
    sicn: Any,
    gamma: Any,
    owner: Any,
    region_names: Sequence[str],
    numbers: Any,
    centroid: Callable[[int], Any],
    threshold: float = MESH_QUALITY_WARNING,
) -> dict[str, Any]:
    """Report of :func:`mesh_quality` from the measures of each cell.

    Parameters
    ----------
    sicn, gamma : numpy.ndarray
        The measures of the cells.
    owner : numpy.ndarray
        Index in ``region_names`` of the region of each cell.
    region_names : sequence of str
        Names of the regions.
    numbers : numpy.ndarray
        Number of each cell, for ``worst``.
    centroid : callable
        Centroid (m) of the cell at an index.
    threshold : float, optional
        As in :func:`mesh_quality`.
    """
    import numpy as np

    report: dict[str, Any] = {"threshold": threshold, **_summary(sicn, gamma, threshold)}
    report["regions"] = {
        region_names[index]: _summary(sicn[owner == index], gamma[owner == index], threshold)
        for index in sorted(set(owner.tolist()))
    }
    worst = np.argsort(sicn, kind="stable")[:WORST]
    report["worst"] = [
        {
            "element": int(numbers[i]),
            "region": region_names[int(owner[i])],
            "sicn": float(sicn[i]),
            "gamma": float(gamma[i]),
            "centroid": centroid(int(i)),
        }
        for i in worst
    ]
    return report


def safe_mesh_quality(
    gmsh: Any,
    dimension: int,
    region_tags: Mapping[str, int],
    *,
    scale: float = 1.0,
    optimized: bool | None = None,
) -> dict[str, Any]:
    """:func:`mesh_quality`, or ``{"error": ...}`` when Gmsh cannot measure: never stops a run."""
    try:
        return mesh_quality(gmsh, dimension, region_tags, scale=scale, optimized=optimized)
    except Exception as error:  # noqa: BLE001 - Gmsh raises plain Exception; quality is a report
        return {"error": f"mesh quality not measured: {error}"}
