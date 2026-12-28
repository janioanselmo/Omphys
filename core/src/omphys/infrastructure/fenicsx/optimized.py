"""Better tetrahedra in a refined mesh: ``mesh.optimize`` with ``mesh.adaptive`` (ADR 0062).

Refinement only splits cells, so a flat tetrahedron leaves flatter children. The Netgen
optimiser of Gmsh moves and reconnects the nodes inside a volume and keeps its surface. dolfinx
cannot do that to a mesh, so process 0 gathers it, has Gmsh optimise it, and distributes it
again with its tags. Each volume is one of the parts in which the fixed facets (the
outside, the interfaces, whatever has a tag) divide the cells.

Gmsh, dolfinx and numpy are imported inside the functions (infrastructure rule).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from omphys.application.ports.simulation import MeshedGeometry
from omphys.infrastructure.gmsh.common import (
    cell_partitioner,
    free_earlier_meshes,
    on_root,
    require_netgen,
    single_threaded_scotch,
)

MODEL = "omphys_refined"
"""Name of the Gmsh model of the cells, next to that of the geometry."""


@dataclass
class _Cells:
    """A whole mesh, on process 0."""

    x: Any
    cells: Any
    regions: Any
    facets: Any
    """Corners of each tagged facet, sorted."""
    tags: Any
    """Its tags, one column for each set of facet tags; 0 without one."""


def optimize_refined(meshed: MeshedGeometry, max_cells: int) -> MeshedGeometry | None:
    """Return the mesh with better tetrahedra, on the same surfaces and with the same tags.

    Collective: process 0 decides, and the others get its decision or its failure.

    Parameters
    ----------
    meshed : MeshedGeometry
        A refined mesh of straight tetrahedra.
    max_cells : int
        Most cells the result may have.

    Returns
    -------
    MeshedGeometry or None
        ``None`` when nothing was gained: in every volume the worst cell would get worse or a
        fixed facet would be lost, or the mesh would have more than ``max_cells``.

    Raises
    ------
    SimulationError
        On every process, if Gmsh fails or has no Netgen.
    """
    import numpy as np

    comm = meshed.handle.mesh.comm
    whole = _gathered(meshed)
    found: list[_Cells] = []

    def improve() -> bool:
        better = _improved(whole)
        if better is None or len(better.cells) > max_cells:
            return False
        found.append(better)
        return True

    if not on_root(comm, improve):
        return None
    if comm.rank:
        sets = whole.tags.shape[1]
        found.append(
            _Cells(
                np.empty((0, 3)),
                np.empty((0, 4), dtype=np.int64),
                np.empty(0, dtype=np.int32),
                np.empty((0, 3), dtype=np.int64),
                np.empty((0, sets), dtype=np.int32),
            )
        )
    return _distributed(meshed, found[0])


def _gathered(meshed: MeshedGeometry) -> _Cells:
    """Gather the mesh on process 0; the others get their own part."""
    import numpy as np
    from dolfinx.mesh import entities_to_geometry

    data, shape = meshed.handle, meshed.shape
    mesh = data.mesh
    topology, geometry = mesh.topology, mesh.geometry
    nodes = geometry.index_map()

    def numbers(local: Any) -> Any:
        flat = np.asarray(local, dtype=np.int32).ravel()
        return nodes.local_to_global(flat).reshape(np.shape(local))

    owned = topology.index_map(3).size_local
    regions = np.zeros(owned, dtype=np.int32)
    mine = data.cell_tags.indices < owned
    regions[data.cell_tags.indices[mine]] = data.cell_tags.values[mine]

    index_map = topology.index_map(2)
    count = index_map.size_local
    sets = [data.facet_tags, None if shape is None else shape.sides]
    tags = np.zeros((count + index_map.num_ghosts, len(sets)), dtype=np.int32)
    for column, each in enumerate(sets):
        if each is not None:
            tags[each.indices, column] = each.values
    tagged = np.flatnonzero(tags[:count].any(axis=1)).astype(np.int32)
    topology.create_connectivity(2, 3)
    corners = entities_to_geometry(mesh, 2, tagged).reshape(-1, 3)
    part = (
        geometry.x[: nodes.size_local].copy(),
        numbers(geometry.dofmaps[0][:owned]),
        regions,
        np.sort(numbers(corners), axis=1),
        tags[tagged],
    )
    parts = mesh.comm.gather(part)
    if parts is None:
        return _Cells(*part)
    return _Cells(*(np.concatenate(each) for each in zip(*parts, strict=True)))


def _improved(whole: _Cells) -> _Cells | None:
    """Optimise each volume (process 0); ``None`` if none of them gets better."""
    import gmsh
    import numpy as np

    from omphys.infrastructure.fenicsx.adaptive import simplex_quality  # it imports this module

    facets, volumes, beside = _volumes(whole)
    opened = not gmsh.isInitialized()
    if opened:
        gmsh.initialize()
        gmsh.option.setNumber("General.Terminal", 0)
    before = gmsh.model.getCurrent()
    try:
        require_netgen(gmsh)
        gmsh.model.add(MODEL)
        x, found = _by_netgen(gmsh, whole, facets, volumes, beside)
        gmsh.model.remove()
    finally:
        if opened:
            gmsh.finalize()
        else:
            gmsh.model.setCurrent(before)

    cells, regions, gained = [], [], False
    for volume, new in enumerate(found):
        old = whole.cells[volumes == volume]
        kept = facets[(beside == volume).any(axis=1)]
        worst = [
            float(simplex_quality(x[each])[0].min(initial=1.0)) if len(each) else -1.0
            for each in (old, new)
        ]
        better = worst[1] >= worst[0] and bool(_among(kept, _sides(new)).all())
        gained = gained or better
        chosen = new if better else old
        cells.append(chosen)
        regions.append(np.full(len(chosen), whole.regions[volumes == volume][0], dtype=np.int32))
    if not gained:
        return None
    used, places = np.unique(np.concatenate([c.ravel() for c in cells]), return_inverse=True)
    return _Cells(
        x[used],
        places.reshape(-1, 4).astype(np.int64),
        np.concatenate(regions),
        np.searchsorted(used, whole.facets).astype(np.int64),
        whole.tags,
    )


def _sides(cells: Any) -> Any:
    """Corners of the four facets of each cell, sorted."""
    import numpy as np

    return np.sort(np.concatenate([np.delete(cells, k, axis=1) for k in range(4)]), axis=1)


def _among(rows: Any, others: Any) -> Any:
    """Flag the rows that are among ``others``; both have distinct sorted corners."""
    import numpy as np

    pairs, places = np.unique(np.concatenate([others, rows]), axis=0, return_inverse=True)
    present = np.zeros(len(pairs), dtype=bool)
    present[places.ravel()[: len(others)]] = True
    return present[places.ravel()[len(others) :]]


def _volumes(whole: _Cells) -> tuple[Any, Any, Any]:
    """Divide the cells by the facets that stay.

    Returns
    -------
    tuple of numpy.ndarray
        Corners of the fixed facets; the volume of each cell, from 0; and the two volumes
        beside each fixed facet, -1 outside.
    """
    import numpy as np

    count = len(whole.cells)
    facets, places = np.unique(_sides(whole.cells), axis=0, return_inverse=True)
    places = places.ravel()
    order = np.argsort(places, kind="stable")
    start = np.searchsorted(places[order], np.arange(len(facets)))
    last = np.append(start[1:], len(places)) - 1
    one, other = order[start] % count, order[last] % count
    outside = start == last
    fixed = outside | (whole.regions[one] != whole.regions[other]) | _among(facets, whole.facets)

    volumes = np.arange(count)
    one_free, other_free = one[~fixed], other[~fixed]
    while True:  # each cell takes the smallest number across its free facets, then that one's
        lowest = np.minimum(volumes[one_free], volumes[other_free])
        after = volumes.copy()
        for side in (one_free, other_free):
            np.minimum.at(after, volumes[side], lowest)
            np.minimum.at(after, side, lowest)
        after = after[after]
        if np.array_equal(after, volumes):
            break
        volumes = after
    volumes = np.unique(volumes, return_inverse=True)[1].ravel()
    beside = np.stack([volumes[one], np.where(outside, -1, volumes[other])], axis=1)
    return facets[fixed], volumes, beside[fixed]


def _by_netgen(
    gmsh: Any, whole: _Cells, facets: Any, volumes: Any, beside: Any
) -> tuple[Any, list[Any]]:
    """Give the current, empty Gmsh model the mesh, and return it optimised.

    Returns
    -------
    numpy.ndarray, list of numpy.ndarray
        The nodes, the old ones first, and the new cells of each volume.
    """
    import numpy as np

    mesh = gmsh.model.mesh
    count = len(whole.x)
    pairs, surfaces = np.unique(np.sort(beside, axis=1), axis=0, return_inverse=True)
    surfaces = surfaces.ravel()
    for tag in range(1, len(pairs) + 1):
        gmsh.model.addDiscreteEntity(2, tag)
    several = range(int(volumes.max()) + 1)
    for volume in several:
        around = np.flatnonzero((pairs == volume).any(axis=1)) + 1
        gmsh.model.addDiscreteEntity(3, volume + 1, around.tolist())
    mesh.addNodes(3, 1, np.arange(1, count + 1), whole.x.ravel())
    for tag in range(1, len(pairs) + 1):
        mesh.addElementsByType(tag, 2, [], (facets[surfaces == tag - 1] + 1).ravel())
    for volume in several:
        mesh.addElementsByType(volume + 1, 4, [], (whole.cells[volumes == volume] + 1).ravel())
    mesh.reclassifyNodes()
    mesh.optimize("Netgen", force=True)

    # Gmsh numbers nodes and elements anew; the nodes of the surfaces are where they were.
    tags, points, _ = mesh.getNodes()
    x = np.concatenate([whole.x, points.reshape(-1, 3)])
    _, first, places = np.unique(x, axis=0, return_index=True, return_inverse=True)
    numbers = np.zeros(int(tags.max()) + 1, dtype=np.int64)
    numbers[tags.astype(np.int64)] = first[places.ravel()[count:]]
    found = []
    for volume in several:
        _, corners = mesh.getElementsByType(4, volume + 1)
        # Gmsh leaves the old cells of a discrete volume, before the new ones.
        new = corners.reshape(-1, 4)[np.count_nonzero(volumes == volume) :]
        found.append(numbers[new.astype(np.int64)])
    return x, found


def _distributed(meshed: MeshedGeometry, whole: _Cells) -> MeshedGeometry:
    """Distribute the mesh of process 0, with its tags."""
    import basix.ufl
    import numpy as np
    from dolfinx.graph import adjacencylist
    from dolfinx.io.utils import distribute_entity_data
    from dolfinx.mesh import create_mesh, meshtags_from_entities

    free_earlier_meshes()
    comm = meshed.handle.mesh.comm
    element = basix.ufl.element("Lagrange", "tetrahedron", 1, shape=(3,))
    partitioner = cell_partitioner() if comm.size > 1 else None
    with single_threaded_scotch():
        mesh = create_mesh(comm, whole.cells, element, whole.x, partitioner)
    topology = mesh.topology
    topology.create_entities(0)

    def tagged(dim: int, entities: Any, values: Any) -> Any:
        used = values > 0
        local, tags = distribute_entity_data(mesh, dim, entities[used], values[used])
        topology.create_connectivity(dim, 3)
        return meshtags_from_entities(mesh, dim, adjacencylist(local), tags.astype(np.int32))

    data, shape = meshed.handle, meshed.shape
    named, sides = (whole.tags[:, column].copy() for column in range(2))
    handle = data._replace(
        mesh=mesh,
        cell_tags=tagged(3, whole.cells, whole.regions),
        facet_tags=None if data.facet_tags is None else tagged(2, whole.facets, named),
        ridge_tags=None,
        peak_tags=None,
    )
    return replace(
        meshed,
        handle=handle,
        shape=None if shape is None else shape.refined(tagged(2, whole.facets, sides)),
        cells=topology.index_map(3).size_global,
        vertices=topology.index_map(0).size_global,
    )
