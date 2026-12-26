"""Put a mesh read from another program's file into Gmsh, with its groups (ADR 0060).

The rest of the mesh-file path (:mod:`omphys.infrastructure.gmsh.meshfile`) then works on it
as on a ``.msh``: names, checks, quality, preview, orders 1 and 2.

Gmsh gives a group whole entities, so the elements that are in the same groups become one
discrete entity. A facet of a boundary must be a facet of a cell, and takes its nodes in
the order of that cell.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from omphys.infrastructure.io.meshes import ImportedMesh, MeshFileError, read_mesh
from omphys.infrastructure.io.meshes.imported import FACETS

_GMSH_TYPES = {(0, 1): 15, (1, 1): 1, (1, 2): 8, (2, 1): 2, (2, 2): 9, (3, 1): 4, (3, 2): 11}
"""Gmsh element type of the simplex of each dimension and order."""


def load_imported(
    gmsh: Any, path: Path, dimension: int | None = None, cell_data: str | None = None
) -> ImportedMesh:
    """Read a mesh file and fill the current Gmsh model with it, in the file's unit.

    Parameters
    ----------
    gmsh : module
        Gmsh, initialised, with an empty model.
    path : Path
        The file, of one of the suffixes of :mod:`omphys.infrastructure.io.meshes`.
    dimension : int, optional
        Dimension of the cells; by default the highest in the file.
    cell_data : str, optional
        VTK and XDMF files only: the cell array whose values are the groups.

    Returns
    -------
    ImportedMesh
        What was read. The groups with elements that are not facets of the cells have
        been moved to its ``unusable`` names.

    Raises
    ------
    MeshFileError
        If the file cannot be read or does not fit the dimension.
    """
    mesh = read_mesh(path, cell_data)
    if dimension is None:
        dimension = mesh.dimension
    elif mesh.dimension != dimension:
        msg = (
            f"{path.name} has elements of dimension {mesh.dimension}, and the model's space "
            f"needs {dimension}"
        )
        raise MeshFileError(msg)
    used = sorted(
        {n for e in mesh.elements.values() if e.kind.dimension == dimension for n in e.nodes}
    )
    _check_flat(mesh, used, dimension, path.name)
    member: dict[int, list[str]] = {}
    for name, labels in mesh.groups.items():
        for label in labels:
            member.setdefault(label, []).append(name)
    cells: dict[tuple[int, int, tuple[str, ...]], list[tuple[int, ...]]] = {}
    seen: dict[frozenset[int], int] = {}
    for label, element in mesh.elements.items():
        if element.kind.dimension == dimension:
            other = seen.setdefault(frozenset(element.nodes), label)
            if other != label:
                msg = f"{path.name}: elements {other} and {label} are the same cell twice"
                raise MeshFileError(msg)
            key = (dimension, element.kind.order, tuple(member.get(label, ())))
            cells.setdefault(key, []).append(element.nodes)
    facets = _facets(mesh, dimension, member)
    _fill(gmsh, mesh, used, dimension, {**cells, **facets})
    return mesh


def coincident_nodes(mesh: ImportedMesh) -> int:
    """Count the nodes at the place of another one: there the cells are not connected."""
    points = list(mesh.points.values())
    size = max(max(p[i] for p in points) - min(p[i] for p in points) for i in range(3)) or 1.0
    places = {tuple(round(x / size, 9) for x in p) for p in points}
    return len(points) - len(places)


def _check_flat(mesh: ImportedMesh, used: list[int], dimension: int, name: str) -> None:
    """Raise if a 1D or 2D mesh leaves its axis or plane, which would be lost in silence."""
    low = [min(mesh.points[n][i] for n in used) for i in range(3)]
    high = [max(mesh.points[n][i] for n in used) for i in range(3)]
    size = max(b - a for a, b in zip(low, high, strict=True))
    for axis in range(dimension, 3):
        if max(abs(low[axis]), abs(high[axis])) > 1e-9 * size:
            msg = (
                f"{name}: a {dimension}D mesh must have {'xyz'[axis]} = 0; it goes from "
                f"{low[axis]:g} to {high[axis]:g} (in the file's unit)"
            )
            raise MeshFileError(msg)


def _facets(
    mesh: ImportedMesh, dimension: int, member: dict[int, list[str]]
) -> dict[tuple[int, int, tuple[str, ...]], list[tuple[int, ...]]]:
    """Facets of the named groups, by order and by the names of the groups they are in."""
    wanted: dict[frozenset[int], list[str]] = {}
    wrong: dict[str, str] = {}
    for label, element in mesh.elements.items():
        if element.kind.dimension == dimension - 1 and label in member:
            wanted.setdefault(frozenset(element.nodes), []).extend(member[label])
    for name, faces in mesh.surfaces.items():
        for label, number in faces:
            if mesh.elements[label].kind.dimension == dimension:
                nodes = frozenset(mesh.elements[label].facet(number))
                wanted.setdefault(nodes, []).append(name)
            else:
                wrong[name] = "a surface on elements that are not cells of the mesh"
    found: dict[frozenset[int], tuple[int, tuple[int, ...]]] = {}
    for element in mesh.elements.values():
        if element.kind.dimension == dimension:
            for number in range(len(FACETS[dimension])):
                nodes_in_order = element.facet(number)
                key = frozenset(nodes_in_order)
                if key in wanted:
                    order = 1 if dimension == 1 else element.kind.order
                    found[key] = (order, nodes_in_order)
    for key, names in wanted.items():
        if key not in found:
            for name in names:
                wrong[name] = "it has elements that are not facets of the cells"
    groups: dict[tuple[int, int, tuple[str, ...]], list[tuple[int, ...]]] = {}
    for key, (order, nodes_in_order) in found.items():
        names = [n for n in dict.fromkeys(wanted[key]) if n not in wrong]
        if names:
            groups.setdefault((dimension - 1, order, tuple(names)), []).append(nodes_in_order)
    mesh.unusable.update(wrong)
    return groups


def _fill(
    gmsh: Any,
    mesh: ImportedMesh,
    used: list[int],
    dimension: int,
    blocks: dict[tuple[int, int, tuple[str, ...]], list[tuple[int, ...]]],
) -> None:
    """Create the discrete entities, nodes, elements and physical groups in Gmsh."""
    number = {label: i for i, label in enumerate(used, start=1)}
    if len(used) < len(mesh.points):
        mesh.skipped["nodes of no cell"] = len(mesh.points) - len(used)
    entities: dict[tuple[int, tuple[str, ...]], int] = {}
    for d, _, names in blocks:
        if (d, names) not in entities:
            entities[d, names] = gmsh.model.addDiscreteEntity(d)
    owner = next(tag for (d, _), tag in entities.items() if d == dimension)
    gmsh.model.mesh.addNodes(
        dimension, owner, list(number.values()), [x for n in used for x in mesh.points[n]]
    )
    for (d, order, names), rows in blocks.items():
        if (d, order) == (3, 2):  # Gmsh has the last two middle nodes the other way round
            rows = [(*r[:8], r[9], r[8]) for r in rows]
        nodes = [number[n] for r in rows for n in r]
        gmsh.model.mesh.addElementsByType(entities[d, names], _GMSH_TYPES[d, order], [], nodes)
        _check_count(gmsh, d, entities[d, names], _GMSH_TYPES[d, order], len(rows))
    groups: dict[tuple[int, str], list[int]] = {}
    for (d, names), tag in entities.items():
        for name in names:
            groups.setdefault((d, name), []).append(tag)
    for (d, name), tags in sorted(groups.items()):
        gmsh.model.addPhysicalGroup(d, tags, name=name)


def _check_count(gmsh: Any, d: int, entity: int, kind: int, expected: int) -> None:
    """Raise if Gmsh did not take every element."""
    held = len(gmsh.model.mesh.getElementsByType(kind, entity)[0])
    if held != expected:  # pragma: no cover - a guard, never seen
        msg = f"Gmsh kept {held} of {expected} elements of dimension {d}"
        raise MeshFileError(msg)
