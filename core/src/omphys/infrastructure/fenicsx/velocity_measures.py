"""What the rules about a flow need of its velocity, worked out with numpy (ADR 0086).

The divergence that is left in each cell, and what enters and leaves through a boundary. Nothing
is compiled. Curved cells are taken as curved.

basix, dolfinx and numpy are imported inside the functions.
"""

from __future__ import annotations

from typing import Any

CHUNK = 4096
"""Cells whose divergence is worked out at once, for the memory."""


REGULAR = {
    "triangle": 4 / 3**0.5,
    "tetrahedron": 6 * 2**0.5,
    "quadrilateral": 1.0,
    "hexahedron": 1.0,
}
"""Edge of a regular cell to the power of its dimension, over its volume."""


def cell_divergences(
    function: Any, tags: Any, axisymmetric: bool
) -> tuple[Any, Any, Any, Any, Any, Any]:
    """Return what :class:`~omphys.infrastructure.fenicsx.solved_field.Measures` asks of each cell.

    For the cells of this process: the volume, the size, the means of the squares of the velocity
    and of the divergence, the region tag and the middle. In a straight copy of curved cells a
    velocity without divergence would have one, so they are taken as curved.
    """
    import basix
    import numpy as np

    space = function.function_space
    mesh, dofmap = space.mesh, space.dofmap
    dim = mesh.geometry.dim
    owned = mesh.topology.index_map(mesh.topology.dim).size_local
    element = space.ufl_element().basix_element
    shape = mesh.ufl_domain().ufl_coordinate_element().basix_element
    points, weights = basix.make_quadrature(mesh.basix_cell(), 2 * max(element.degree - 1, 1))
    basis = element.tabulate(1, points)[..., 0]
    shapes = shape.tabulate(1, points)[..., 0]
    nodal = function.x.array.real.reshape(-1, dofmap.index_map_bs)
    found = np.zeros((4, owned))
    middles = np.zeros((owned, dim))
    for first in range(0, owned, CHUNK):
        cells = slice(first, min(first + CHUNK, owned))
        nodes = mesh.geometry.x[mesh.geometry.dofmaps[0][cells]][:, :, :dim]
        values = nodal[dofmap.list[cells]]
        jacobian = np.einsum("cni,jpn->cpij", nodes, shapes[1:])
        inverse = np.linalg.inv(jacobian)
        x = np.einsum("cni,pn->cpi", nodes, shapes[0])
        u = np.einsum("cnk,pn->cpk", values, basis[0])
        slopes = np.einsum("cnk,jpn->cpkj", values, basis[1:])
        divergence = np.einsum("cpkj,cpjk->cp", slopes, inverse)
        measure = np.abs(np.linalg.det(jacobian)) * weights
        found[3, cells] = measure.sum(axis=1)
        if axisymmetric:
            divergence += u[:, :, 0] / x[:, :, 0]
            measure = 2 * np.pi * x[:, :, 0] * measure
        found[0, cells] = measure.sum(axis=1)
        found[1, cells] = (measure * (u**2).sum(axis=2)).sum(axis=1)
        found[2, cells] = (measure * divergence**2).sum(axis=1)
        middles[cells] = x.mean(axis=1)
    volumes = found[0]
    sizes = (REGULAR[mesh.basix_cell().name] * found[3]) ** (1 / dim)
    return volumes, sizes, found[1] / volumes, found[2] / volumes, tags[:owned], middles


def crossing(function: Any, facets: Any, axisymmetric: bool) -> tuple[float, float]:
    """Return what a velocity carries in and out through outer facets, both positive.

    Of the facets of this process, in m^3/s (m^2/s in a plane model).
    """
    import basix
    import numpy as np
    from dolfinx import mesh as dmesh

    space = function.function_space
    mesh, dofmap = space.mesh, space.dofmap
    topology, dim = mesh.topology, mesh.geometry.dim
    topology.create_connectivity(dim - 1, dim)
    topology.create_connectivity(dim, dim - 1)
    to_cells = topology.connectivity(dim - 1, dim)
    to_facets = topology.connectivity(dim, dim - 1)
    facets = np.intersect1d(dmesh.exterior_facet_indices(topology), facets)
    cells = np.array([to_cells.links(f)[0] for f in facets], dtype=np.int32)
    places = np.array(
        [
            int(np.flatnonzero(to_facets.links(c) == f)[0])
            for f, c in zip(facets, cells, strict=True)
        ],
        dtype=np.int32,
    )
    element = space.ufl_element().basix_element
    shape = mesh.ufl_domain().ufl_coordinate_element().basix_element
    nodal = function.x.array.real.reshape(-1, dofmap.index_map_bs)
    kind = mesh.basix_cell()
    corners = basix.geometry(kind)
    entering = leaving = 0.0
    for place, vertices in enumerate(basix.topology(kind)[dim - 1]):
        these = cells[places == place]
        if not len(these):
            continue
        sides = corners[vertices[1:dim]] - corners[vertices[0]]
        facet_kind = basix.cell.subentity_types(kind)[dim - 1][place]
        points, weights = basix.make_quadrature(facet_kind, 2 * element.degree)
        points = corners[vertices[0]] + points @ sides
        basis = element.tabulate(0, points)[0, ..., 0]
        shapes = shape.tabulate(1, points)[..., 0]
        nodes = mesh.geometry.x[mesh.geometry.dofmaps[0][these]][:, :, :dim]
        x = np.einsum("cni,pn->cpi", nodes, shapes[0])
        u = np.einsum("cnk,pn->cpk", nodal[dofmap.list[these]], basis)
        jacobian = np.einsum("cni,jpn->cpij", nodes, shapes[1:])
        along = np.einsum("cpij,sj->cpsi", jacobian, sides)
        if dim == 2:
            normal = np.stack([along[:, :, 0, 1], -along[:, :, 0, 0]], axis=-1)
        else:
            normal = np.cross(along[:, :, 0], along[:, :, 1])
        middle = nodes[:, : len(corners)].mean(axis=1)[:, None]
        normal *= np.sign(((x - middle) * normal).sum(axis=2, keepdims=True))
        flow = (u * normal).sum(axis=2) * weights
        if axisymmetric:
            flow *= 2 * np.pi * x[:, :, 0]
        entering -= float(np.minimum(flow, 0).sum())
        leaving += float(np.maximum(flow, 0).sum())
    return entering, leaving
