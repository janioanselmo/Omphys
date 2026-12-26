"""Name the facets of a ready-made mesh by their place: ``plane``, ``line`` or ``box`` (ADR 0060).

A CAD file has whole faces to select; a mesh has only facets. A selector takes the facets
with all their nodes (those in the middle of the edges too) in its plane, line or box, within
:data:`TOLERANCE` times the diagonal of the mesh. As in a CAD file (ADR 0014):

- a boundary takes outer facets, those of one cell. Facets between two regions in its plane
  are an error, since they belong to an interface; facets inside one region are ignored, for
  a CAD file has no face there;
- an interface takes the facets between its two regions, and ignores the others.

A box with some depth is what a stepped or curved surface needs, and it also holds pieces of
the interfaces that reach the surface. There the boundary takes the outer facets, and the
report says how many facets between regions it left out.

Gmsh is given by the caller; numpy is imported inside the functions (infrastructure rule).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

TOLERANCE = 1e-6
"""Slack of the selectors, as a fraction of the diagonal of the mesh's bounding box."""

NEARLY = 1e-4
"""Distance to a plane, as a fraction of the diagonal, at which a facet left out gets a note."""

Limits = tuple[tuple[float, ...], tuple[float, ...]]
"""Lowest and highest coordinates of a selector, in m."""


@dataclass(frozen=True, slots=True)
class Facets:
    """Every facet of the cells of a mesh, once each; the arrays have one row per facet.

    Parameters
    ----------
    nodes : ndarray of int
        Gmsh tags of its nodes, in Gmsh's order: the vertices, then those of the edges.
    keys : ndarray of int
        Tags of its vertices, sorted.
    regions : ndarray of int
        Number of the region of the cell on each side, the lowest first; 0 where there is
        no cell.
    low, high : ndarray of float
        Lowest and highest coordinates of its nodes, in m.
    vertices : ndarray of float
        Coordinates of its vertices, in m.
    extent : tuple of (tuple of float, tuple of float)
        Lowest and highest coordinates of the mesh, in m.
    """

    nodes: Any
    keys: Any
    regions: Any
    low: Any
    high: Any
    vertices: Any
    extent: Limits

    @property
    def diagonal(self) -> float:
        """Diagonal of the bounding box of the mesh, in m."""
        return float(sum((b - a) ** 2 for a, b in zip(*self.extent, strict=True)) ** 0.5)

    @property
    def outer(self) -> Any:
        """Whether each facet is of one cell only."""
        return self.regions[:, 0] == 0

    @property
    def between(self) -> Any:
        """Whether each facet is between two regions."""
        return ~self.outer & (self.regions[:, 0] != self.regions[:, 1])

    def inside(self, limits: Limits, slack: float = TOLERANCE) -> Any:
        """Whether each facet has all its nodes within the limits, with the slack around them."""
        import numpy as np

        room = slack * self.diagonal
        low, high = (np.asarray(side) for side in limits)
        return ((self.low >= low - room) & (self.high <= high + room)).all(axis=1)

    def nearly(self, limits: Limits, taken: Any) -> int:
        """Count the outer facets that lie along a plane, close to it, and were not taken.

        They tell a flat side whose nodes are not quite in the plane. Zero for a box with depth.
        """
        import numpy as np

        axis = flat_axis(limits)
        if axis is None:
            return 0
        rows = np.flatnonzero(self.outer & self.inside(limits, NEARLY) & ~taken)
        corners = self.vertices[rows]
        side = corners[:, 1] - corners[:, 0]
        if corners.shape[1] == 2:
            normal = np.stack([side[:, 1], -side[:, 0]], axis=1)
        else:
            normal = np.cross(side, corners[:, 2] - corners[:, 0])
        size = np.linalg.norm(normal, axis=1)
        return int(np.count_nonzero(np.abs(normal[:, axis]) > 0.9 * size))


def flat_axis(limits: Limits) -> int | None:
    """Axis along which a selector has no depth: that of a plane, a line or a flat box."""
    flat = [i for i, (a, b) in enumerate(zip(*limits, strict=True)) if a == b]
    return flat[0] if flat else None


def mesh_facets(
    gmsh: Any, dimension: int, regions: Sequence[Sequence[int]], scale: float
) -> Facets:
    """Find the facets of the cells of the current Gmsh model.

    Parameters
    ----------
    gmsh : module
        Gmsh, with the mesh in its current model.
    dimension : int
        Dimension of the cells, simplices of one order: 2 or 3.
    regions : sequence of sequence of int
        Entities of each region; the regions are numbered from 1, in this order.
    scale : float
        Factor that takes the coordinates of the mesh to metres.
    """
    import numpy as np

    listed, owners = [], []
    for number, entities in enumerate(regions, start=1):
        for entity in entities:
            for kind in gmsh.model.mesh.getElementTypes(dimension, entity):
                order = gmsh.model.mesh.getElementProperties(kind)[2]
                if dimension == 3:
                    flat = gmsh.model.mesh.getElementFaceNodes(kind, 3, entity)
                    width = 3 * order
                else:
                    flat = gmsh.model.mesh.getElementEdgeNodes(kind, entity)
                    width = 1 + order
                found = np.asarray(flat, dtype=np.int64).reshape(-1, width)
                listed.append(found)
                owners.append(np.full(len(found), number, dtype=np.int64))
    nodes, owner = np.concatenate(listed), np.concatenate(owners)
    keys = np.sort(nodes[:, :dimension], axis=1)
    order_of = np.lexsort(keys.T[::-1])
    keys = keys[order_of]
    starts = np.flatnonzero(np.r_[True, (keys[1:] != keys[:-1]).any(axis=1)])
    shared = np.diff(np.r_[starts, len(keys)]) > 1
    first = owner[order_of[starts]]
    second = np.zeros_like(first)
    second[shared] = owner[order_of[starts[shared] + 1]]
    nodes = nodes[order_of[starts]]

    tags, x, _ = gmsh.model.mesh.getNodes()
    tags = np.asarray(tags, dtype=np.int64)
    row = np.zeros(int(tags.max()) + 1, dtype=np.int64)
    row[tags] = np.arange(len(tags))
    places = scale * np.asarray(x, dtype=float).reshape(-1, 3)[:, :dimension]
    points = places[row[nodes]]
    low, high = points.min(axis=1), points.max(axis=1)
    return Facets(
        nodes=nodes,
        keys=keys[starts],
        regions=np.sort(np.stack([first, second], axis=1), axis=1),
        low=low,
        high=high,
        vertices=points[:, :dimension],
        extent=(tuple(map(float, low.min(axis=0))), tuple(map(float, high.max(axis=0)))),
    )


def add_facets(gmsh: Any, dimension: int, nodes: Any) -> int:
    """Put facets of cells of a dimension into a new entity of the Gmsh model; return its tag."""
    entity: int = gmsh.model.addDiscreteEntity(dimension - 1)
    kinds = {(2, 2): 1, (2, 3): 8, (3, 3): 2, (3, 6): 9}  # lines, then triangles
    kind = kinds[dimension, nodes.shape[1]]
    gmsh.model.mesh.addElementsByType(entity, kind, [], nodes.ravel())
    return entity


def facet_keys(gmsh: Any, dimension: int, entity: int) -> list[tuple[int, ...]]:
    """Sorted vertices of each facet in an entity of the mesh, as the keys of :class:`Facets`."""
    found: list[tuple[int, ...]] = []
    for kind, _, nodes in zip(*gmsh.model.mesh.getElements(dimension - 1, entity), strict=True):
        width = gmsh.model.mesh.getElementProperties(kind)[3]
        rows = nodes.reshape(-1, width)[:, :dimension].tolist()
        found.extend(tuple(sorted(map(int, row))) for row in rows)
    return found


def measure(gmsh: Any, dimension: int, entities: Sequence[int], scale: float) -> dict[str, float]:
    """Area (3D) or length (2D) of facets, in m^2 or m, as an entry of the report; {} in 1D."""
    if dimension == 1:
        return {}
    total = 0.0
    for entity in entities:
        for kind in gmsh.model.mesh.getElementTypes(dimension - 1, entity):
            points, weights = gmsh.model.mesh.getIntegrationPoints(kind, "Gauss6")
            _, areas, _ = gmsh.model.mesh.getJacobians(kind, points, entity)
            total += float((abs(areas).reshape(-1, len(weights)) @ weights).sum())
    return {"area_m2" if dimension == 3 else "length_m": total * scale ** (dimension - 1)}


def span(facets: Facets, axes: Sequence[str]) -> str:
    """Say where the mesh is, for the message of a selector that takes nothing."""
    ranges = (
        f"{axis} = {low:.6g} m to {high:.6g} m"
        for axis, low, high in zip(axes, *facets.extent, strict=True)
    )
    return f"the mesh goes from {', '.join(ranges)}"
