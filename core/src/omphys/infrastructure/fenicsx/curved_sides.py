"""Nodes of a refined mesh moved onto the curved sides of the geometry (ADR 0062).

Refinement splits an edge in its middle. Where the edge is the chord of a curved side, the
new node is moved to the closest point of the side, which
:mod:`omphys.infrastructure.gmsh.following` finds. A move that would fold or flatten a
cell is not made; the node stays where it is and is tried again after the next refinement.

dolfinx, numpy and mpi4py are imported inside the functions (infrastructure rule).
"""

from __future__ import annotations

from typing import Any

from omphys.application.ports.simulation import MESH_QUALITY_WARNING, MeshedGeometry

SETTLED = 1e-9
"""Distance to its side, over the size of the mesh, under which a node is on it."""

LONGEST_MOVE = 0.5
"""Longest move of a node, over the longest edge of each cell around it."""


def follow_sides(meshed: MeshedGeometry, projector: Any) -> tuple[int, int]:
    """Move the nodes of a straight-celled mesh that are off its curved sides onto them.

    Collective; the coordinates change in place. Interior nodes do not move.

    Parameters
    ----------
    meshed : MeshedGeometry
        A mesh whose ``shape`` is a :class:`~omphys.infrastructure.gmsh.following.CurvedShape`.
    projector : Projector or None
        Of the geometry on process 0, ``None`` elsewhere.

    Returns
    -------
    tuple of int
        Nodes moved, and nodes left off their side to keep the cells well shaped.
    """
    import numpy as np
    from mpi4py import MPI

    mesh = meshed.handle.mesh
    comm, geometry = mesh.comm, mesh.geometry
    tags, dofs = _owned_facets(meshed)
    index_map = geometry.index_map()
    corners = dofs.ravel()
    gathered = comm.gather(
        (
            index_map.local_to_global(corners.astype(np.int32)),
            np.repeat(tags, dofs.shape[1]),
            geometry.x[corners],
        )
    )
    placed: Any = None
    if projector is not None:
        numbers, sides, points = (np.concatenate(part) for part in zip(*gathered, strict=True))
        placed = projector.nodes(numbers, sides, points)
    nodes, places = comm.bcast(placed)

    # The nodes this process has, owned or not, and how far each would go.
    count = index_map.size_local + index_map.num_ghosts
    everyone = index_map.local_to_global(np.arange(count, dtype=np.int32))
    move = np.zeros((count, 3))
    if len(nodes):
        found = np.minimum(np.searchsorted(nodes, everyone), len(nodes) - 1)
        mine = nodes[found] == everyone
        move[mine] = places[found[mine]] - geometry.x[mine]
    owned = index_map.size_local
    size = np.ptp(np.concatenate(comm.allgather(_box(geometry.x))), axis=0).max()
    off = np.linalg.norm(move, axis=1) > SETTLED * size
    move[~off] = 0.0
    wanted = comm.allreduce(int(np.count_nonzero(off[:owned])), op=MPI.SUM)

    cells = geometry.dofmaps[0][: mesh.topology.index_map(mesh.topology.dim).size_local]
    left: Any = np.empty(0, dtype=np.int64)
    while True:
        touched = cells[np.any(off[cells], axis=1)]
        bad = _spoilt(geometry.x[touched], move[touched])
        nodes_of_bad = np.unique(touched[bad])
        nodes_of_bad = nodes_of_bad[off[nodes_of_bad]]
        kept = np.unique(np.concatenate(comm.allgather(everyone[nodes_of_bad])))
        if not len(kept):
            break
        left = np.union1d(left, kept)
        back = np.isin(everyone, kept)
        move[back], off[back] = 0.0, False
    geometry.x[:] += move
    return wanted - len(left), len(left)


def largest_gap(meshed: MeshedGeometry, projector: Any) -> float:
    """Largest distance between the straight facets and the curved sides they stand for, in m.

    Collective.
    """
    import numpy as np

    mesh = meshed.handle.mesh
    tags, dofs = _owned_facets(meshed)
    gathered = mesh.comm.gather((tags, mesh.geometry.x[dofs]))
    gap = None
    if projector is not None:
        gap = projector.gap(*(np.concatenate(part) for part in zip(*gathered, strict=True)))
    return float(mesh.comm.bcast(gap))


def _owned_facets(meshed: MeshedGeometry) -> tuple[Any, Any]:
    """Tag of the side under each facet this process owns, and the nodes of the facet."""
    import numpy as np
    from dolfinx.mesh import entities_to_geometry

    mesh, sides = meshed.handle.mesh, meshed.shape.sides
    tdim = mesh.topology.dim
    mine = sides.indices < mesh.topology.index_map(tdim - 1).size_local
    if not mine.any():
        return np.empty(0, dtype=np.int32), np.empty((0, tdim), dtype=np.int32)
    mesh.topology.create_connectivity(tdim - 1, tdim)
    return sides.values[mine], entities_to_geometry(mesh, tdim - 1, sides.indices[mine])


def _box(points: Any) -> Any:
    """Two corners of the box around some points, or none."""
    import numpy as np

    return np.stack([points.min(axis=0), points.max(axis=0)]) if len(points) else points


def _spoilt(corners: Any, move: Any) -> Any:
    """Flag the cells ``(n, dim + 1, 3)`` that a move of their corners folds or flattens."""
    import numpy as np

    from omphys.infrastructure.fenicsx.adaptive import simplex_quality

    if not len(corners):
        return np.zeros(0, dtype=bool)
    after = corners + move
    dim = corners.shape[1] - 1

    def volume(points: Any) -> Any:
        return np.linalg.det((points[:, 1:] - points[:, :1])[:, :, :dim])

    pairs = [(i, j) for i in range(dim + 1) for j in range(i)]
    longest = np.max(
        [np.linalg.norm(corners[:, i] - corners[:, j], axis=1) for i, j in pairs], axis=0
    )
    folded = volume(corners) * volume(after) <= 0
    far = np.linalg.norm(move, axis=2).max(axis=1) > LONGEST_MOVE * longest
    bad = folded | far
    sound = np.flatnonzero(~bad)
    before, now = (simplex_quality(points[sound])[0] for points in (corners, after))
    bad[sound] = (now < MESH_QUALITY_WARNING) & (now < before)
    return bad
