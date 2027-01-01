"""Where the named regions and boundaries are, written once beside the VTK files.

The VTK files of a field hold its values and the cells, and no name. A program that shows them
(the window of Omphys) cannot then say that the highest temperature is on ``hot_wall``. One file
per run, ``<model>_names.npz``, has the mesh nodes of each named boundary and, with two regions or
more, of each region; the entry ``names`` of ``manifest.json`` has their names and numbers.

The nodes are told by their coordinates, in m, and not by their numbers: each field has an order of
its own in its files, and there is one piece per process.

numpy, dolfinx and mpi4py are imported inside the functions (infrastructure rule).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import MeshedGeometry, SimulationError

__all__ = ["write_named_places"]

NAMES_FILE = "{model}_names.npz"


def write_named_places(meshed: MeshedGeometry, directory: Path, model: str) -> dict[str, Any]:
    """Write the nodes of the named regions and boundaries of a mesh. Collective.

    The file has five arrays: ``points`` (n x 3, in m), and the pairs ``boundary_nodes`` and
    ``boundary_tags``, ``region_nodes`` and ``region_tags``: a row of ``points`` and the number of
    a boundary (or interface) or of a region that has it. A node where two of them meet is in two
    pairs. With a single region its pairs are left out: every node is in it.

    Parameters
    ----------
    meshed : MeshedGeometry
        The mesh that the fields were solved on.
    directory : Path
        Results folder; it must exist.
    model : str
        Name of the model, for that of the file.

    Returns
    -------
    dict
        The entry ``names`` of the manifest: ``file``, and the numbers of the ``regions``, the
        ``boundaries`` and the ``interfaces`` by name. Empty, with no file, if nothing would be
        told apart.

    Raises
    ------
    SimulationError
        On every process, if the file cannot be written.
    """
    import numpy as np

    regions = dict(meshed.region_tags)
    sides = {**meshed.boundary_tags, **meshed.interface_tags}
    if not sides and len(regions) < 2:
        return {}
    data = meshed.handle
    tdim = data.mesh.topology.dim
    found = {
        "boundary": _nodes(data.mesh, data.facet_tags, sides, tdim - 1),
        "region": _nodes(data.mesh, data.cell_tags, regions if len(regions) > 1 else {}, tdim),
    }
    comm = data.mesh.comm
    gathered = comm.gather(found, root=0)
    path = directory / NAMES_FILE.format(model=model)
    problem = None
    if gathered is not None:
        arrays: dict[str, Any] = {}
        numbers, places = [], []
        for kind in found:
            parts = [part[kind] for part in gathered]
            pairs, first = np.unique(
                np.concatenate([part[0] for part in parts]), axis=0, return_index=True
            )
            arrays[f"{kind}_tags"] = pairs[:, 1].astype(np.int32)
            numbers.append(pairs[:, 0])
            places.append(np.concatenate([part[1] for part in parts])[first])
        _, first, own = np.unique(np.concatenate(numbers), return_index=True, return_inverse=True)
        arrays["points"] = np.concatenate(places)[first]
        split = np.split(own.astype(np.int32).ravel(), [len(numbers[0])])
        arrays["boundary_nodes"], arrays["region_nodes"] = split
        try:
            np.savez_compressed(path, **arrays)
        except OSError as error:
            problem = (
                f"the places of the names could not be written to {path}: "
                f"{error.strerror or error}"
            )
    problem = comm.bcast(problem, root=0)
    if problem is not None:
        raise SimulationError(problem)
    return {
        "file": str(path),
        "regions": regions,
        "boundaries": dict(meshed.boundary_tags),
        **({"interfaces": dict(meshed.interface_tags)} if meshed.interface_tags else {}),
    }


def _nodes(mesh: Any, tags: Any, names: Mapping[str, int], dim: int) -> tuple[Any, Any]:
    """Return, for the named cells or facets that this process has, their nodes.

    Pairs of the number of a node over all the processes and the tag, and the place of each.
    Those of the middle of the edges are there too, on curved cells.
    """
    import numpy as np
    from dolfinx.mesh import entities_to_geometry

    tdim = mesh.topology.dim
    mesh.topology.create_connectivity(dim, tdim)
    mesh.topology.create_connectivity(tdim, dim)
    pairs, places = [np.empty((0, 2), dtype=np.int64)], [np.empty((0, 3))]
    for tag in names.values():
        entities = tags.find(int(tag))
        if not len(entities):  # on another process
            continue
        nodes = np.unique(entities_to_geometry(mesh, dim, entities)).astype(np.int32)
        numbers = mesh.geometry.index_map().local_to_global(nodes)
        pairs.append(np.column_stack((numbers, np.full(len(nodes), int(tag), dtype=np.int64))))
        places.append(mesh.geometry.x[nodes])
    return np.concatenate(pairs), np.concatenate(places)
