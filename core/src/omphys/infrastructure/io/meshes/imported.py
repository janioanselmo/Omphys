"""A mesh read from another program's file: points, simplices and named groups."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

Point = tuple[float, float, float]


class MeshFileError(ValueError):
    """A mesh file that cannot be read, or that has something not understood."""


@dataclass(frozen=True, slots=True)
class Simplex:
    """A kind of cell: a simplex of some dimension and order (1 straight, 2 curved)."""

    name: str
    dimension: int
    order: int

    @property
    def nodes(self) -> int:
        """Number of nodes: the vertices, and one per edge at order 2."""
        d = self.dimension
        return (d + 1) * (d + 2) // 2 if self.order == 2 else d + 1


VERTEX = Simplex("point", 0, 1)
LINE = Simplex("line", 1, 1)
LINE3 = Simplex("second-order line", 1, 2)
TRIANGLE = Simplex("triangle", 2, 1)
TRIANGLE6 = Simplex("second-order triangle", 2, 2)
TETRAHEDRON = Simplex("tetrahedron", 3, 1)
TETRAHEDRON10 = Simplex("second-order tetrahedron", 3, 2)

EDGES: dict[int, tuple[tuple[int, int], ...]] = {
    0: (),
    1: ((0, 1),),
    2: ((0, 1), (1, 2), (2, 0)),
    3: ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3)),
}
"""Vertices of the edges of a simplex, in the order of their middle nodes (Abaqus and VTK)."""

FACETS: dict[int, tuple[tuple[int, ...], ...]] = {
    1: ((0,), (1,)),
    2: ((0, 1), (1, 2), (2, 0)),
    3: ((0, 1, 2), (0, 3, 1), (1, 3, 2), (2, 3, 0)),
}
"""Vertices of the facets of a simplex, in Abaqus' order (S1, S2, ...)."""


@dataclass(frozen=True, slots=True)
class Element:
    """A cell of the file: its kind and the labels of its nodes, vertices first."""

    kind: Simplex
    nodes: tuple[int, ...]

    def facet(self, number: int) -> tuple[int, ...]:
        """Nodes of a facet: its vertices, then (order 2) the middle nodes of its edges."""
        d = self.kind.dimension
        corners = FACETS[d][number]
        if self.kind.order == 1:
            return tuple(self.nodes[i] for i in corners)
        middle = {frozenset(edge): d + 1 + i for i, edge in enumerate(EDGES[d])}
        edges = [frozenset((corners[a], corners[b])) for a, b in EDGES[d - 1]]
        return tuple(self.nodes[i] for i in (*corners, *(middle[e] for e in edges)))


@dataclass(slots=True)
class ImportedMesh:
    """What a reader found, in the unit of the file.

    Parameters
    ----------
    format : str
        Name of the format, for messages and the report.
    points : dict of int to tuple of float
        Coordinates of each node, by its label in the file.
    elements : dict of int to Element
        Cells of any dimension, by their label.
    groups : dict of str to list of int
        Elements of each named group; a group may have elements of several dimensions.
    surfaces : dict of str to list of (int, int)
        Named sets of facets, each an element and the number of its facet, an index
        into :data:`FACETS`.
    unusable : dict of str to str
        Names in the file that give no group, each with the reason.
    skipped : dict of str to int
        What was left out because it is not part of the mesh, and how many times.
    data_files : list of Path
        Other files that hold the data of this one (the HDF5 files of an XDMF file).
    """

    format: str
    points: dict[int, Point] = field(default_factory=dict)
    elements: dict[int, Element] = field(default_factory=dict)
    groups: dict[str, list[int]] = field(default_factory=dict)
    surfaces: dict[str, list[tuple[int, int]]] = field(default_factory=dict)
    unusable: dict[str, str] = field(default_factory=dict)
    skipped: dict[str, int] = field(default_factory=dict)
    data_files: list[Path] = field(default_factory=list)

    @property
    def dimension(self) -> int:
        """Highest dimension of the elements; 0 without elements."""
        return max((e.kind.dimension for e in self.elements.values()), default=0)

    def check(self, name: str, nodes: int, elements: int) -> ImportedMesh:
        """Return the mesh itself, once whole; the counts are those of the file.

        Raises
        ------
        MeshFileError
            If there are no nodes or elements, not as many as the file has, or an
            element has a node that is not in the file or the same node twice.
        """
        if not self.points or not self.elements:
            msg = f"{name} has no {'elements' if self.points else 'nodes'}"
            raise MeshFileError(msg)
        for what, read, there in (
            ("nodes", len(self.points), nodes),
            ("elements", len(self.elements), elements),
        ):
            if read != there:
                msg = f"{name}: {read} {what} read, but the file has {there}"
                raise MeshFileError(msg)
        for label, element in self.elements.items():
            for node in element.nodes:
                if node not in self.points:
                    msg = f"{name}: element {label} has node {node}, which is not in the file"
                    raise MeshFileError(msg)
            if len(set(element.nodes)) != len(element.nodes):
                msg = f"{name}: element {label} has the same node twice"
                raise MeshFileError(msg)
        return self
