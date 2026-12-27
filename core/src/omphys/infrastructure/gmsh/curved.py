"""Second-order (curved) cells: ``mesh.geometric_order: 2``.

The straight mesh Gmsh generated is raised to second order: each edge gets a
node in its middle, placed on the curve or surface of the geometry it lies on
(Gmsh's ``setOrder``). A cell between a curved boundary and another one close
to it may then fold over itself (its Jacobian changes sign), when the bulge of
one side crosses the other. Such cells are repaired by moving the nodes inside
the geometry, as an elastic body whose surface is held (Gmsh's
``HighOrderElastic``); if some remain, the mesh is refused, since integrals
over them would be wrong without any other sign.

Gmsh's other optimiser, ``HighOrder``, is not used: when it cannot reach its
target it ends the whole process (an uncaught C++ exception, seen with 4.15 on
a spherical shell) instead of raising an error.

Gmsh and numpy are imported by the caller or inside the functions
(infrastructure rule).
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable
from typing import Any

from omphys.application.ports.documents import Location
from omphys.application.ports.simulation import SimulationError

OPTIMISER = "HighOrderElastic"
"""Gmsh's method that repairs folded cells."""

SHOWN = 3
"""Folded cells whose position the error gives."""


def region_cells(gmsh: Any, dimension: int, tags: Iterable[int]) -> Any:
    """Gmsh tags of the cells of the regions with these physical tags, as an array."""
    import numpy as np

    found = [
        np.asarray(elements, dtype=np.int64)
        for tag in tags
        for entity in gmsh.model.getEntitiesForPhysicalGroup(dimension, tag)
        for elements in gmsh.model.mesh.getElements(dimension, int(entity))[1]
    ]
    return np.concatenate(found) if found else np.zeros(0, dtype=np.int64)


def folded_cells(gmsh: Any, dimension: int, cells: Any) -> Any:
    """Return those of the cells whose Jacobian determinant is not of one sign.

    Gmsh bounds the determinant over the whole cell, not only at its nodes. A
    tetrahedron numbered the other way round (negative everywhere, as some
    mesh files have) is not folded.
    """
    import numpy as np

    if dimension < 2 or not len(cells):
        return cells[:0]
    elements = cells.tolist()
    low = np.asarray(gmsh.model.mesh.getElementQualities(elements, "minDetJac"))
    high = np.asarray(gmsh.model.mesh.getElementQualities(elements, "maxDetJac"))
    return cells[(low <= 0.0) & (high >= 0.0)]


def cell_centroid(gmsh: Any, element: int, scale: float = 1.0) -> list[float]:
    """Mean of the vertices of a simplex, in m (``scale`` takes the mesh's unit to metres).

    The first nodes of a cell are its vertices; the nodes of its edges, on a
    second-order cell, are left out.
    """
    _, nodes, dimension, _ = gmsh.model.mesh.getElement(element)
    points = [gmsh.model.mesh.getNode(int(n))[0] for n in nodes[: dimension + 1]]
    return [scale * sum(float(p[i]) for p in points) / len(points) for i in range(3)]


def raise_order(gmsh: Any, dimension: int, tags: Iterable[int], location: Location) -> int:
    """Turn the straight mesh into a second-order one; return the number of cells repaired.

    Raises
    ------
    SimulationError
        If cells of the regions stay folded after the repair.
    """
    cells = region_cells(gmsh, dimension, tags)
    gmsh.model.mesh.setOrder(2)
    folded = folded_cells(gmsh, dimension, cells)
    if len(folded):
        gmsh.model.mesh.optimize(OPTIMISER)
        advice = (
            "; Gmsh could not repair them: use smaller cells there (mesh.max_size, "
            "mesh.refinements) or geometric_order: 1"
        )
        refuse_folded(gmsh, dimension, cells, location, advice)
    return len(folded)


def refuse_folded(
    gmsh: Any,
    dimension: int,
    cells: Any,
    location: Location,
    advice: str = "",
    scale: float = 1.0,
) -> None:
    """Raise a :class:`SimulationError` with the places of the folded cells, if there are any."""
    folded = folded_cells(gmsh, dimension, cells)
    if not len(folded):
        return
    places = [
        "(" + ", ".join(f"{c:.4g}" for c in cell_centroid(gmsh, int(cell), scale)) + ") m"
        for cell in folded[:SHOWN]
    ]
    more = ", ..." if len(folded) > SHOWN else ""
    msg = (
        f"{len(folded)} of {len(cells)} second-order cell(s) are folded over (their Jacobian "
        f"changes sign), near {', '.join(places)}{more}{advice}"
    )
    raise SimulationError(msg, location)


CURVED_TOLERANCE = 1e-6
"""Curvature times the size of the side above which a side counts as curved."""


def curved_sides(gmsh: Any, dimension: int) -> int:
    """Count the curves (2D) or surfaces (3D) of the geometry that are not straight or flat."""
    if dimension < 2:
        return 0
    return sum(is_curved(gmsh, dim, tag) for dim, tag in gmsh.model.getEntities(dimension - 1))


def is_curved(gmsh: Any, dim: int, tag: int) -> bool:
    """Whether a curve or surface of the geometry is not straight or flat.

    From the curvature at some of its points, so a spline that is a straight
    line is not. A mesh file or an STL surface has only its facets
    ("discrete" entities), which say nothing about the shape they stand for:
    they do not count either.
    """
    kind = gmsh.model.getType(dim, tag)
    if kind in ("Line", "Plane") or kind.startswith("Discrete"):
        return False
    low, high = gmsh.model.getParametrizationBounds(dim, tag)
    points = [
        low[axis] + part * (high[axis] - low[axis])
        for place in itertools.product((0.13, 0.37, 0.5, 0.71, 0.93), repeat=dim)
        for axis, part in enumerate(place)
    ]
    box = gmsh.model.getBoundingBox(dim, tag)
    curvature = max(map(abs, gmsh.model.getCurvature(dim, tag, points)))
    return bool(curvature * math.dist(box[:3], box[3:]) > CURVED_TOLERANCE)
