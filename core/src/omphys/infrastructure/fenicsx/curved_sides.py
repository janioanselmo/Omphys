"""Nodes of a refined mesh moved onto the curved sides of the geometry (ADR 0062).

Refinement splits an edge in its middle. Where the edge is the chord of a curved side, the
new node is moved to the closest point of the side, which
:mod:`omphys.infrastructure.gmsh.following` finds. A move that would fold or flatten a
cell is not made; the node stays where it is and is tried again after the next refinement.

dolfinx refines straight cells only. With ``mesh.geometric_order: 2`` the mesh that is refined
stays straight, and each round is solved on a copy whose cells follow the sides
(:func:`curve_cells`): the same topology, with a node in the middle of every edge.

dolfinx, numpy and mpi4py are imported inside the functions (infrastructure rule).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from omphys.application.ports.simulation import MESH_QUALITY_WARNING, MeshedGeometry

SETTLED = 1e-9
"""Distance to its side, over the size of the mesh, under which a node is on it."""

LONGEST_MOVE = 0.5
"""Longest move of a node, over the longest edge of each cell around it."""

LEAST_JACOBIAN = 0.1
"""Smallest Jacobian determinant of a curved cell, over that of the straight one."""

LEAST_SHARE = 1 / 16
"""Smallest part of its way that the middle of an edge goes, before it stays on the chord."""

EDGES = {2: ((1, 2), (0, 2), (0, 1)), 3: ((2, 3), (1, 3), (1, 2), (0, 3), (0, 2), (0, 1))}
"""Corners of each edge of a cell, in the order of the nodes of a second-order one."""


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
    mesh = meshed.handle.mesh
    geometry = mesh.geometry
    cells = geometry.dofmaps[0][: mesh.topology.index_map(mesh.topology.dim).size_local]
    facets = _owned_facets(meshed)
    return _move(mesh.comm, geometry.index_map(), geometry.x, cells, facets, projector, _spoilt)[
        :2
    ]


def curve_cells(meshed: MeshedGeometry, projector: Any) -> tuple[MeshedGeometry, int]:
    """Return the mesh with second-order cells that follow the curved sides.

    Collective. The topology, the tags and the numbers of the cells are those of ``meshed``.
    An edge that would fold a cell goes half of its way to the side, or a quarter, and so on.

    Parameters
    ----------
    meshed, projector
        As in :func:`follow_sides`, which has put the corners in place.

    Returns
    -------
    MeshedGeometry, int
        The mesh to solve on, and the cells that would fold.
    """
    import basix.ufl
    import numpy as np
    import ufl
    from dolfinx import cpp, fem
    from dolfinx.mesh import Mesh, create_geometry

    mesh = meshed.handle.mesh
    tdim, gdim = mesh.topology.dim, mesh.geometry.dim
    dofmap = fem.functionspace(mesh, ("Lagrange", 2)).dofmap
    index_map, cells = dofmap.index_map, dofmap.list
    corners = mesh.geometry.x[mesh.geometry.dofmaps[0]]
    x = np.zeros((index_map.size_local + index_map.num_ghosts, 3))
    x[cells[:, : tdim + 1]] = corners
    for node, (one, other) in enumerate(EDGES[tdim], start=tdim + 1):
        x[cells[:, node]] = 0.5 * (corners[:, one] + corners[:, other])

    tags, nodes = _side_nodes(meshed, cells)
    owned = cells[: mesh.topology.index_map(tdim).size_local]
    middles = (tags, nodes[:, tdim:])  # the corners stay
    _, _, held = _move(mesh.comm, index_map, x, owned, middles, projector, _folds, LEAST_SHARE)

    element = basix.ufl.element("Lagrange", mesh.basix_cell(), 2, shape=(gdim,))
    geometry = create_geometry(
        index_map,
        cells,
        fem.coordinate_element(element.basix_element),
        x[:, :gdim].copy(),
        index_map.local_to_global(np.arange(len(x), dtype=np.int32)),
    )
    curved = Mesh(
        cpp.mesh.Mesh_float64(mesh.comm, mesh.topology._cpp_object, geometry._cpp_object),
        ufl.Mesh(element),
    )
    return replace(meshed, handle=meshed.handle._replace(mesh=curved)), held


def _move(
    comm: Any,
    index_map: Any,
    x: Any,
    cells: Any,
    facets: tuple[Any, Any],
    projector: Any,
    spoilt: Callable[[Any, Any], Any],
    least: float = 1.0,
) -> tuple[int, int, int]:
    """Move the nodes of some facets to their sides, in ``x``, unless a cell is spoilt.

    ``cells`` are those this process owns, by their nodes; ``facets`` the tag of the side
    under each facet and its nodes; ``spoilt(x, move)`` flags the cells that a move spoils.
    The nodes of these go half of the way, and again down to ``least`` of it, or stay.

    Returns
    -------
    tuple of int
        Nodes moved all the way, the others, and cells that would have been spoilt.
    """
    import numpy as np
    from mpi4py import MPI

    tags, dofs = facets
    ends = dofs.ravel()
    gathered = comm.gather(
        (
            index_map.local_to_global(ends.astype(np.int32)),
            np.repeat(tags, dofs.shape[1]),
            x[ends],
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
        move[mine] = places[found[mine]] - x[mine]
    owned = index_map.size_local
    size = np.ptp(np.concatenate(comm.allgather(_box(x))), axis=0).max()
    off = np.linalg.norm(move, axis=1) > SETTLED * size
    move[~off] = 0.0
    wanted = comm.allreduce(int(np.count_nonzero(off[:owned])), op=MPI.SUM)

    whole, share = move.copy(), np.ones(count)
    left: Any = np.empty(0, dtype=np.int64)
    refused = np.zeros(len(cells), dtype=bool)
    while True:
        near = np.flatnonzero(np.any(off[cells], axis=1))
        touched = cells[near]
        bad = spoilt(x[touched], move[touched])
        refused[near[bad]] = True
        nodes_of_bad = np.unique(touched[bad])
        nodes_of_bad = nodes_of_bad[off[nodes_of_bad]]
        kept = np.unique(np.concatenate(comm.allgather(everyone[nodes_of_bad])))
        if not len(kept):
            break
        left = np.union1d(left, kept)
        back = np.isin(everyone, kept)
        share[back] = np.where(share[back] > least, 0.5 * share[back], 0.0)
        move[back] = whole[back] * share[back, None]
        off[back] = share[back] > 0
    x += move
    spoiled = comm.allreduce(int(np.count_nonzero(refused)), op=MPI.SUM)
    return wanted - len(left), len(left), spoiled


def largest_gap(meshed: MeshedGeometry, projector: Any) -> float:
    """Largest distance between the facets and the curved sides they stand for, in m.

    Collective. Measured halfway between the nodes of each facet, and in its middle in 3D.
    """
    import numpy as np

    mesh = meshed.handle.mesh
    dim = mesh.topology.dim
    if mesh.geometry.cmaps[0].degree == 1:
        tags, dofs = _owned_facets(meshed)
        corners = mesh.geometry.x[dofs]
        points = [corners.mean(axis=1)]
        if dim == 3:
            points += [0.5 * (corners[:, i] + corners[:, (i + 1) % 3]) for i in range(3)]
    else:
        tags, dofs = _side_nodes(meshed, mesh.geometry.dofmaps[0])
        nodes = mesh.geometry.x[dofs]
        ends, middles = nodes[:, :dim], nodes[:, dim:]
        points = [
            (3 * ends[:, i] - ends[:, j] + 6 * middles[:, k]) / 8
            for k, (one, other) in enumerate(EDGES[2] if dim == 3 else ((0, 1),))
            for i, j in ((one, other), (other, one))
        ]
        if dim == 3:
            points.append((4 * middles.sum(axis=1) - ends.sum(axis=1)) / 9)
    gathered = mesh.comm.gather((tags, np.stack(points, axis=1)))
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


def _side_nodes(meshed: MeshedGeometry, cells: Any) -> tuple[Any, Any]:
    """Tag of the side under each facet this process owns, and its nodes in second-order cells.

    The corners come first, then the middle of the edge opposite each of them (in 2D, of the
    facet itself). A facet between two cells comes twice.
    """
    import numpy as np

    topology, sides = meshed.handle.mesh.topology, meshed.shape.sides
    tdim = topology.dim
    topology.create_connectivity(tdim, tdim - 1)
    facets = topology.connectivity(tdim, tdim - 1).array.reshape(-1, tdim + 1)
    index_map = topology.index_map(tdim - 1)
    tags = np.zeros(index_map.size_local + index_map.num_ghosts, dtype=np.int32)
    tags[sides.indices] = sides.values
    tags[index_map.size_local :] = 0
    found_tags, found = [], []
    for facet in range(tdim + 1):  # a facet has the number of the corner it does not have
        ends = [corner for corner in range(tdim + 1) if corner != facet]
        middles = [
            tdim + 1 + EDGES[tdim].index(edge)
            for edge in ([(ends[i], ends[j]) for i, j in EDGES[2]] if tdim == 3 else [tuple(ends)])
        ]
        here = tags[facets[:, facet]]
        chosen = here > 0
        found_tags.append(here[chosen])
        found.append(cells[chosen][:, [*ends, *middles]])
    return np.concatenate(found_tags), np.concatenate(found)


def _folds(nodes: Any, move: Any) -> Any:
    """Flag the second-order cells ``(n, nodes, 3)`` that a move folds or nearly folds.

    The Jacobian determinant is a polynomial of degree ``dim``; its smallest Bernstein
    coefficient is a bound of it in the whole cell.
    """
    import numpy as np

    dim = {6: 2, 10: 3}[nodes.shape[1]]
    after = (nodes + move)[:, :, :dim]
    powers = np.array(
        [p for p in np.ndindex(*(dim + 1,) * (dim + 1)) if sum(p) == dim], dtype=np.int64
    )
    places = powers / dim  # barycentric coordinates
    slopes = np.concatenate([-np.ones((1, dim)), np.eye(dim)])
    shapes = [
        *((4 * places[:, i, None] - 1) * slopes[i] for i in range(dim + 1)),
        *(
            4 * (places[:, i, None] * slopes[j] + places[:, j, None] * slopes[i])
            for i, j in EDGES[dim]
        ),
    ]
    jacobian = np.einsum("nki,kpj->npij", after, np.stack(shapes))
    straight = np.linalg.det(np.einsum("nki,kj->nij", after[:, : dim + 1], slopes))
    factorial = np.array([1, 1, 2, 6])
    bernstein = np.prod(places[:, None, :] ** powers, axis=2) * (
        factorial[dim] / factorial[powers].prod(axis=1)
    )
    bounds = np.linalg.solve(bernstein, np.linalg.det(jacobian).T)
    return np.asarray((bounds / straight).min(axis=0) < LEAST_JACOBIAN)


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
