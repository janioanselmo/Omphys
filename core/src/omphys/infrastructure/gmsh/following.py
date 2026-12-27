"""The curved sides of a geometry, for the nodes that ``mesh.adaptive`` adds (ADR 0062).

Refinement puts a node in the middle of an edge. On a curved side that point is on the
chord; its place is on the side. :func:`curved_shape` records, when the first mesh is
made, which curve (2D) or surface (3D) of the geometry each facet lies on, and
:meth:`CurvedShape.projector` gives the point of the geometry closest to each node.

Gmsh keeps one geometry per process and is closed once the mesh is made, so the projector
builds the geometry again, on process 0, and checks that it is the same.

Gmsh, dolfinx and numpy are imported inside the functions (infrastructure rule).
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.gmsh.curved import is_curved

if TYPE_CHECKING:
    from omphys.infrastructure.gmsh.common import GmshPlan

SAME_PLACE = 1e-6
"""Largest change, relative to the geometry, of the box of a side when it is built again."""

Box = tuple[float, ...]


@dataclass(frozen=True, slots=True)
class CurvedShape:
    """Where the facets of a mesh lie on a geometry with curved sides.

    Parameters
    ----------
    plan : GmshPlan
        How the geometry was built.
    sides : dolfinx.mesh.MeshTags
        Gmsh tag of the curve (2D) or surface (3D) under each facet on one, flat ones too:
        the edge between two surfaces is known by its two tags.
    boxes : Mapping of (int, int) to tuple of float
        Bounding box of each curve and surface, by dimension and tag.
    """

    plan: GmshPlan
    sides: Any
    boxes: Mapping[tuple[int, int], Box]

    def refined(self, sides: Any) -> CurvedShape:
        """Return the same geometry under the facets of a finer mesh."""
        return replace(self, sides=sides)

    @contextmanager
    def projector(self, comm: Any) -> Iterator[Projector | None]:
        """Build the geometry again and give its projector on process 0, ``None`` elsewhere.

        Collective.

        Raises
        ------
        SimulationError
            On every process, if the geometry cannot be built or is another one (its file
            changed since the first mesh).
        """
        from omphys.infrastructure.gmsh.common import on_root  # it imports this module

        found: list[Projector] = []

        def build() -> None:
            import gmsh

            gmsh.initialize()
            try:
                gmsh.option.setNumber("General.Terminal", 0)
                self.plan.build(gmsh, 0)
                self._check(_boxes(gmsh, self.plan.dimension))
                found.append(Projector(gmsh, self.plan.dimension))
            except BaseException:
                gmsh.finalize()
                raise

        on_root(comm, build)
        try:
            yield found[0] if found else None
        finally:
            if found:
                import gmsh

                gmsh.finalize()

    def _check(self, boxes: Mapping[tuple[int, int], Box]) -> None:
        size = max((math.dist(box[:3], box[3:]) for box in self.boxes.values()), default=0.0)
        if boxes.keys() != self.boxes.keys() or any(
            math.dist(box, self.boxes[side]) > SAME_PLACE * size for side, box in boxes.items()
        ):
            msg = (
                "mesh.adaptive builds the geometry again to refine its curved sides, and it is "
                "not the same as when the run started; did its file change?"
            )
            raise SimulationError(msg, ("mesh", "adaptive"))


class Projector:
    """Closest points of the open Gmsh geometry (process 0)."""

    def __init__(self, gmsh: Any, dimension: int) -> None:
        self._gmsh = gmsh
        self._dimension = dimension
        entities = [entity for d in range(1, dimension) for entity in gmsh.model.getEntities(d)]
        self._curved = {entity for entity in entities if is_curved(gmsh, *entity)}
        self._curves = {
            tag: {int(c) for c in gmsh.model.getAdjacencies(2, tag)[1]}
            for dim, tag in entities
            if dim == 2
        }

    def closest(self, dim: int, tag: int, points: Any) -> Any:
        """Points of a curve or surface closest to ``points`` ``(n, 3)``."""
        import numpy as np

        found, _ = self._gmsh.model.getClosestPoint(dim, tag, points.ravel())
        return np.asarray(found).reshape(-1, 3)

    def nodes(self, numbers: Any, tags: Any, points: Any) -> tuple[Any, Any]:
        """Place nodes on the geometry.

        Parameters
        ----------
        numbers, tags : numpy.ndarray
            A node and the tag of a side it is on, one entry per facet and node.
        points : numpy.ndarray
            Where that node is, ``(n, 3)``.

        Returns
        -------
        tuple of numpy.ndarray
            Sorted numbers of the nodes on a curved curve or surface, and their closest
            points there. A node on several sides is on a curve they share; one on sides
            that share none is a corner of the geometry, and is left out.
        """
        import numpy as np

        pairs, first = np.unique(np.stack([numbers, tags], axis=1), axis=0, return_index=True)
        points = points[first]
        nodes, start, count = np.unique(pairs[:, 0], return_index=True, return_counts=True)
        side = self._dimension - 1
        places = points[start].copy()
        distance = np.full(len(nodes), np.inf)
        wanted: dict[tuple[int, int], list[Any]] = {}
        single = np.flatnonzero(count == 1)
        for tag in np.unique(pairs[start[single], 1]):
            wanted[side, int(tag)] = [single[pairs[start[single], 1] == tag]]
        if side == 2:
            for node in np.flatnonzero(count > 1):
                sides = pairs[start[node] : start[node] + count[node], 1]
                for curve in set.intersection(*(self._curves[int(t)] for t in sides)):
                    wanted.setdefault((1, curve), []).append([node])
        found = np.zeros(len(nodes), dtype=bool)
        for (dim, tag), groups in wanted.items():
            group = np.concatenate(groups)
            here = points[start[group]]
            curved = (dim, tag) in self._curved
            closest = self.closest(dim, tag, here)
            away = np.linalg.norm(closest - here, axis=1)
            nearer = away < distance[group]
            group = group[nearer]
            places[group], distance[group], found[group] = closest[nearer], away[nearer], curved
        return nodes[found], places[found]

    def gap(self, tags: Any, corners: Any) -> float:
        """Largest distance from straight facets ``(n, dim, 3)`` to the curved sides they are on.

        Measured in the middle of each facet and of its edges.
        """
        import numpy as np

        largest = 0.0
        for tag in np.unique(tags):
            if (self._dimension - 1, int(tag)) not in self._curved:
                continue
            facets = corners[tags == tag]
            middles = [facets.mean(axis=1)]
            if self._dimension == 3:
                middles += [0.5 * (facets[:, i] + facets[:, (i + 1) % 3]) for i in range(3)]
            points = np.concatenate(middles)
            away = self.closest(self._dimension - 1, int(tag), points) - points
            largest = max(largest, float(np.linalg.norm(away, axis=1).max()))
        return largest


def curved_shape(gmsh: Any, comm: Any, plan: GmshPlan, mesh: Any) -> CurvedShape | None:
    """Find the side of the open geometry under each facet of its first-order mesh.

    Collective, with Gmsh open on process 0 as it was when ``mesh`` was made from it.
    ``None`` when nothing is curved, or for a mesh file or an STL surface, whose facets say
    nothing about the shape they stand for.
    """
    import numpy as np
    from dolfinx.graph import adjacencylist
    from dolfinx.io.utils import distribute_entity_data
    from dolfinx.mesh import meshtags_from_entities

    from omphys.infrastructure.gmsh.common import on_root  # it imports this module

    side = plan.dimension - 1
    if plan.ready_made or side < 1:
        return None
    found: list[Any] = []

    def look() -> Mapping[tuple[int, int], Box] | None:
        entities = [entity for d in range(1, side + 1) for entity in gmsh.model.getEntities(d)]
        if not any(is_curved(gmsh, *entity) for entity in entities):
            return None
        for _, tag in gmsh.model.getEntities(side):
            _, elements, nodes = gmsh.model.mesh.getElements(side, tag)
            count = sum(map(len, elements))
            if count:
                facets = np.concatenate(nodes).astype(np.int64).reshape(count, side + 1) - 1
                found.append((facets, np.full(count, tag, dtype=np.int32)))
        return _boxes(gmsh, plan.dimension)

    boxes = on_root(comm, look)
    if boxes is None:
        return None
    facets = [np.empty((0, side + 1), dtype=np.int64), *(f for f, _ in found)]
    values = [np.empty(0, dtype=np.int32), *(v for _, v in found)]
    entities, tags = distribute_entity_data(
        mesh, side, np.concatenate(facets), np.concatenate(values)
    )
    mesh.topology.create_connectivity(side, plan.dimension)
    sides = meshtags_from_entities(mesh, side, adjacencylist(entities), tags.astype(np.int32))
    return CurvedShape(plan, sides, boxes)


def _boxes(gmsh: Any, dimension: int) -> dict[tuple[int, int], Box]:
    return {
        (int(dim), int(tag)): tuple(map(float, gmsh.model.getBoundingBox(dim, tag)))
        for d in range(1, dimension)
        for dim, tag in gmsh.model.getEntities(d)
    }
