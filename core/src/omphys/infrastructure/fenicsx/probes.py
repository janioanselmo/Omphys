"""Sample solved fields on the model's probes and write them to CSV (ADR 0019).

The points of every probe are located once on the mesh, before solving, with
dolfinx's bounding-box tree: a point outside the mesh is an error then, not
after a long solve. In parallel each point is evaluated by one process only,
the lowest rank that owns a cell containing it (a point on the boundary
between two partitions is counted once). A point that no process finds in a
cell may be up to :data:`NEAR` outside the mesh, and the nearest cell takes it.
The values are gathered on every process, and only rank 0 writes the file. On
second-order (curved) cells both searches map the point back to the reference
cell instead (:func:`_curved_cells`, :func:`_nearest_curved_cells`).

The CSV file of a field (``<stem>_probes.csv``, next to its XDMF file) has
one row per probe point and instant written, in a long format::

    time[s], probe, index, x[m], y[m], z[m], temperature[K]

``index`` counts the points of a line from 0 (0 for a point probe); the
coordinate columns are those of the model's space (``r [m],z [m]`` on
``2d_axisymmetric`` models). Values are in SI units, written with every digit
of the double. A vector field would get one column per component,
``<name>[i] [unit]``.

A physics on part of the regions (ADR 0025) is sampled on its sub-mesh with
``strict=False``: a point outside it is not an error but a NaN, written as an
empty cell, and the backend adds one note per probe and physics.

dolfinx, mpi4py and numpy are imported inside the functions.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any, Self, TextIO

from omphys.application.ports.simulation import SimulationError
from omphys.domain.geometry import Space
from omphys.domain.results import Probe

GEOMETRIC_DIMENSION = 3
"""dolfinx stores mesh coordinates with three components, whatever the space."""

REFERENCE_TOLERANCE = 1e-8
"""How far outside a cell a point may lie, on the unit reference simplex."""

ROUND_OFF = 1e-15
"""Rounding of a coordinate, relative to the largest one: more than the tolerance above in a
cell that is very thin next to the whole."""

NEAR = 1e-6
"""How far outside the mesh a point may lie, in m: one on a slanted or round side, written with
some digits, is not exactly on it."""

NEAR_FRACTION = 0.05
"""The same, relative to the smallest height of the cell. On a round side of 1 mm of radius, the
cells whose chords are 1e-6 m from the arc are 0.1 mm large: 0.01 of the cell."""

_EDGES = {
    1: ((0, 1),),
    2: ((1, 2), (0, 2), (0, 1)),
    3: ((2, 3), (1, 3), (1, 2), (0, 3), (0, 2), (0, 1)),
}
"""Vertices of each edge of the simplex of each dimension, in dolfinx's order."""


def probes_file(directory: Path, stem: str) -> Path:
    """CSV file with the probe values of the field written to ``<stem>.xdmf``."""
    return directory / f"{stem}_probes.csv"


@dataclass(frozen=True, slots=True)
class ProbeSummaryValues:
    """A field on one probe at the last instant written.

    Parameters
    ----------
    probe : str
        Name of the probe.
    kind : str
        ``"point"`` or ``"line"``.
    points : int
        Number of points of the probe.
    minimum, maximum : float
        Range of the field on the probe's points, over all its components.
    time : float
        Instant written last, in s.
    components : tuple of (str, float, float), optional
        For a vector field, each component's name (``x``, ``y``, ``z``; ``r``,
        ``z`` on axisymmetric models) and range; empty for a scalar field.
    """

    probe: str
    kind: str
    points: int
    minimum: float
    maximum: float
    time: float
    components: tuple[tuple[str, float, float], ...] = ()


class ProbePoints:
    """The points of every probe of a model, located on a dolfinx mesh.

    Parameters
    ----------
    mesh : dolfinx.mesh.Mesh
        The mesh the fields live on.
    probes : tuple of Probe
        The model's probes, with as many coordinates as the mesh's dimension.
    space : Space
        The model's space, for the names of the coordinates.
    strict : bool, optional
        Whether a point outside the mesh is an error (the default). On the
        sub-mesh of a physics on part of the regions (ADR 0025, answer 5) it is
        not: the point gets no value (NaN, an empty cell in the CSV file) and
        :attr:`outside` tells which.

    Raises
    ------
    SimulationError
        On every process, if a point is outside the mesh and ``strict``; the
        message names each probe concerned and its first point outside.
    """

    def __init__(
        self, mesh: Any, probes: tuple[Probe, ...], space: Space, *, strict: bool = True
    ) -> None:
        import numpy as np
        from mpi4py import MPI

        self.probes = probes
        self.space = space
        self.comm = mesh.comm
        rows = [(p, k, point) for p in probes for k, point in enumerate(p.points)]
        coordinates = np.zeros((len(rows), GEOMETRIC_DIMENSION), dtype=np.float64)
        for row, (_, _, point) in enumerate(rows):
            coordinates[row, : len(point)] = point
        self.coordinates = coordinates
        """All points, one row each (x, y, z in m, padded with zeros)."""
        self.rows = [(str(p.name), k) for p, k, _ in rows]
        """Probe name and index of each point."""

        curved = mesh.geometry.cmaps[0].degree > 1
        cells = (_curved_cells if curved else _straight_cells)(mesh, coordinates)
        owner = self._owners(cells >= 0)
        missing = np.flatnonzero(owner == self.comm.size)  # the same on every process
        if len(missing):  # only now: a cell that holds the point always wins
            search = _nearest_curved_cells if curved else _nearest_cells
            near, distance = search(mesh, coordinates[missing])
            least = np.empty_like(distance)
            self.comm.Allreduce(distance, least, op=MPI.MIN)
            cells[missing] = near
            owner[missing] = self._owners((near >= 0) & (distance == least))
        outside = owner == self.comm.size
        if strict and outside.any():
            raise SimulationError(self._outside_message(outside))
        self.outside = outside
        """Whether each point (one per row of :attr:`rows`) lies outside the mesh."""
        local = np.flatnonzero(owner == self.comm.rank).astype(np.int32)
        self._local = local
        self._cells = cells[local]

    def _owners(self, mine: Any) -> Any:
        """Lowest rank that has each point, or the number of processes (collective)."""
        import numpy as np
        from mpi4py import MPI

        ranks = np.where(mine, self.comm.rank, self.comm.size).astype(np.int32)
        owner = np.empty_like(ranks)
        self.comm.Allreduce(ranks, owner, op=MPI.MIN)
        return owner

    def _outside_message(self, outside: Any) -> str:
        """Name each probe with points outside the mesh and its first such point."""
        first: dict[str, tuple[int, Any]] = {}
        for row in map(int, outside.nonzero()[0]):
            name, index = self.rows[row]
            first.setdefault(name, (index, self.coordinates[row]))
        names = self.space.coordinates
        parts = []
        for name, (index, xyz) in first.items():
            where = ", ".join(f"{c} = {v:.6g} m" for c, v in zip(names, xyz, strict=False))
            point = "" if index == 0 else f" (point {index} of the line)"
            parts.append(f"probe {name}: ({where}){point}")
        return (
            "probe points outside the mesh: "
            + "; ".join(parts)
            + "; probes must lie inside or on the geometry (coordinates in the model's units, "
            "converted to m)"
        )

    def outside_counts(self) -> list[tuple[str, int, int]]:
        """Each probe with points outside the mesh: name, points outside, points."""
        counts = []
        start = 0
        for probe in self.probes:
            count = len(probe.points)
            missing = int(self.outside[start : start + count].sum())
            start += count
            if missing:
                counts.append((str(probe.name), missing, count))
        return counts

    def evaluate(self, function: Any) -> Any:
        """Values of ``function`` at every point, on every process.

        Returns
        -------
        numpy.ndarray
            Shape ``(points, components)``, in the order of :attr:`rows`; NaN at
            the points outside the mesh (see ``strict``).
        """
        import numpy as np

        components = int(np.prod(function.ufl_shape, dtype=int))
        if len(self._local):
            values = function.eval(self.coordinates[self._local], self._cells)
        else:
            values = np.zeros((0, components), dtype=np.float64)
        values = np.asarray(values, dtype=np.float64).reshape(-1, components)
        result = np.full((len(self.rows), components), np.nan, dtype=np.float64)
        for indices, part in self.comm.allgather((self._local, values)):
            result[indices] = part
        return result


def _straight_cells(mesh: Any, coordinates: Any) -> Any:
    """Return the owned cell that holds each point on a mesh of first-order simplices, or -1.

    dolfinx's ``compute_colliding_cells`` also takes the cells up to 1e-6 m from the point,
    whatever their size: in a mesh of micrometres the value came from a neighbour, extrapolated.
    Of the cells that share the point, the first is taken.
    """
    import numpy as np

    found = np.full(len(coordinates), -1, dtype=np.int32)
    rows, cells, nodes, inverse, weights = _candidates(mesh, coordinates, 0.0)
    if not len(rows):
        return found
    largest = np.abs(nodes).max(axis=(1, 2))
    rounding = ROUND_OFF * largest * np.abs(inverse).sum(axis=2).max(axis=1)
    inside = np.flatnonzero(-weights.min(axis=1) <= REFERENCE_TOLERANCE + rounding)
    first, where = np.unique(rows[inside], return_index=True)
    found[first] = cells[inside[where]]
    return found


def _nearest_cells(mesh: Any, coordinates: Any) -> tuple[Any, Any]:
    """Return the nearest owned cell of each point that no cell holds, and its distance in m.

    The cell is -1, at an infinite distance, where none is within :data:`NEAR` and
    :data:`NEAR_FRACTION`. The distance is to a point of the cell beside the nearest one (the
    negative barycentric coordinates made zero), so never less than the true one.
    """
    import numpy as np

    found = np.full(len(coordinates), -1, dtype=np.int32)
    distance = np.full(len(coordinates), np.inf, dtype=np.float64)
    rows, cells, nodes, inverse, weights = _candidates(mesh, coordinates, NEAR)
    if not len(rows):
        return found, distance
    inner = np.maximum(weights, 0.0)
    inner /= inner.sum(axis=1, keepdims=True)
    apart = np.einsum("ni,nij->nj", inner, nodes) - coordinates[rows][:, : nodes.shape[2]]
    gaps = np.linalg.norm(apart, axis=1)
    close = np.flatnonzero(gaps <= np.minimum(NEAR, NEAR_FRACTION * _least_heights(inverse)))
    close = close[np.lexsort((gaps[close], rows[close]))]
    first, where = np.unique(rows[close], return_index=True)
    found[first] = cells[close[where]]
    distance[first] = gaps[close[where]]
    return found, distance


def _least_heights(inverse: Any) -> Any:
    """Return the smallest height of each simplex (m), from its gradients (:func:`_candidates`)."""
    import numpy as np

    # the gradients of the barycentric coordinates are the inverses of the heights
    last = np.linalg.norm(inverse.sum(axis=1), axis=1)
    return 1.0 / np.maximum(np.linalg.norm(inverse, axis=2).max(axis=1), last)


def _candidates(mesh: Any, coordinates: Any, padding: float) -> tuple[Any, Any, Any, Any, Any]:
    """Pair each point with the owned cells whose box, ``padding`` m larger, holds it.

    Returns
    -------
    tuple of numpy.ndarray
        For each pair: the row of the point, the cell, the vertices of the cell, the gradients of
        the reference coordinates (1/m) and the barycentric coordinates of the point.
    """
    import numpy as np
    from dolfinx import geometry

    tdim = mesh.topology.dim
    owned = mesh.topology.index_map(tdim).size_local
    if owned and len(coordinates):
        tree = geometry.bb_tree(
            mesh, tdim, padding=padding, entities=np.arange(owned, dtype=np.int32)
        )
        boxes = geometry.compute_collisions_points(tree, coordinates)
        cells = np.asarray(boxes.array)
        rows = np.repeat(np.arange(len(coordinates)), np.diff(boxes.offsets))
    else:
        cells = np.empty(0, dtype=np.int32)
        rows = np.empty(0, dtype=np.int64)
    nodes = mesh.geometry.x[mesh.geometry.dofmaps[0][cells]][:, :, :tdim]
    # x = first vertex + edges . reference coordinates
    inverse = np.linalg.inv(np.swapaxes(nodes[:, 1:] - nodes[:, :1], 1, 2))
    reference = np.einsum("nij,nj->ni", inverse, coordinates[rows][:, :tdim] - nodes[:, 0])
    weights = np.column_stack((1.0 - reference.sum(axis=1), reference))
    return rows, cells, nodes, inverse, weights


def _curved_cells(mesh: Any, coordinates: Any) -> Any:
    """Return the owned cell that holds each point on a mesh of second-order simplices, or -1.

    dolfinx's test for a point in a cell takes the cell as the simplex of its
    vertices, which misses the points between a chord and its arc and gives
    those next to a curved interface to the wrong side. Here each candidate
    maps the point back to the reference simplex.
    """
    import numpy as np

    found = np.full(len(coordinates), -1, dtype=np.int32)
    best = np.full(len(coordinates), REFERENCE_TOLERANCE, dtype=np.float64)
    for row, cell, reference in _curved_candidates(mesh, coordinates, 0.0):
        outside = max(-float(reference.min()), float(reference.sum()) - 1.0)
        if outside < best[row]:
            best[row], found[row] = outside, cell
    return found


def _nearest_curved_cells(mesh: Any, coordinates: Any) -> tuple[Any, Any]:
    """:func:`_nearest_cells` on a mesh of second-order simplices.

    The distance is to the curved cell, and the smallest height is that of the simplex of its
    vertices.
    """
    import numpy as np

    found = np.full(len(coordinates), -1, dtype=np.int32)
    distance = np.full(len(coordinates), np.inf, dtype=np.float64)
    tdim = mesh.topology.dim
    nodes = _owned_nodes(mesh)[:, :, :tdim]
    if not len(nodes):
        return found, distance
    edges = np.swapaxes(nodes[:, 1 : tdim + 1] - nodes[:, :1], 1, 2)
    near = np.zeros(len(nodes), dtype=np.float64)  # none for vertices on one line or plane
    solid = np.linalg.det(edges) != 0.0
    near[solid] = np.minimum(NEAR, NEAR_FRACTION * _least_heights(np.linalg.inv(edges[solid])))
    cmap = mesh.geometry.cmaps[0]
    for row, cell, reference in _curved_candidates(mesh, coordinates, float(near.max())):
        weights = np.maximum(np.append(1.0 - reference.sum(), reference), 0.0)
        inner = weights[1:] / weights.sum()
        beside = cmap.push_forward(inner[None, :], nodes[cell].copy())[0]
        gap = float(np.linalg.norm(beside - coordinates[row, :tdim]))
        if gap <= near[cell] and gap < distance[row]:
            distance[row], found[row] = gap, cell
    return found, distance


def _owned_nodes(mesh: Any) -> Any:
    """Return the coordinates of the nodes of each owned cell, in m."""
    owned = mesh.topology.index_map(mesh.topology.dim).size_local
    return mesh.geometry.x[mesh.geometry.dofmaps[0][:owned]]


def _curved_candidates(
    mesh: Any, coordinates: Any, padding: float
) -> Iterator[tuple[int, int, Any]]:
    """Yield the row of a point, an owned cell near it and the point's reference coordinates.

    The candidates come from the bounding boxes of the nodes, ``padding`` m larger and
    padded: an edge may pass the box of its three nodes, by less than the
    distance of the middle node from the chord, and the inside of a cell by less
    than 3/2 of the largest of them.
    """
    import numpy as np
    from dolfinx import geometry

    tdim = mesh.topology.dim
    nodes = _owned_nodes(mesh)
    if not len(nodes):
        return
    cmap = mesh.geometry.cmaps[0]
    bulge = 0.0
    for edge, (first, second) in enumerate(_EDGES[tdim]):
        middle = nodes[:, tdim + 1 + edge]
        chord = 0.5 * (nodes[:, first] + nodes[:, second])
        bulge = max(bulge, float(np.linalg.norm(middle - chord, axis=1).max()))
    tree = geometry.bb_tree(
        mesh, tdim, padding=1.5 * bulge + padding, entities=np.arange(len(nodes), dtype=np.int32)
    )
    candidates = geometry.compute_collisions_points(tree, coordinates)
    for row, point in enumerate(coordinates):
        for cell in candidates.links(row):
            try:
                reference = cmap.pull_back(
                    point[None, :tdim].copy(), nodes[cell][:, :tdim].copy()
                )[0]
            except RuntimeError:  # Newton's method finds no such point: far from the cell
                continue
            yield row, int(cell), reference


class ProbeOutput:
    """Write a field's values on the probes at each instant, to ``<stem>_probes.csv``.

    Use it as a context manager on every MPI process; :meth:`write` is
    collective. Only rank 0 opens and writes the file.

    Parameters
    ----------
    directory : Path
        Results folder; it must exist.
    stem : str
        File name without suffix, as for the field's XDMF file.
    points : ProbePoints
        The located probe points.
    field_name : str
        Name of the field.
    unit : str
        SI unit of the field.
    """

    def __init__(
        self, directory: Path, stem: str, points: ProbePoints, field_name: str, unit: str
    ) -> None:
        self.file = probes_file(directory, stem)
        """The CSV file."""
        self._points = points
        self._field = field_name
        self._unit = unit or "1"
        self._stream: TextIO | None = None
        self._writer: Any = None
        self._header = False
        self._last: Any = None
        self._last_time = 0.0

    def __enter__(self) -> Self:
        """Open the file on rank 0."""
        if self._points.comm.rank == 0:
            self._stream = self.file.open("w", encoding="utf-8", newline="")
            self._writer = csv.writer(self._stream)
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the file."""
        if self._stream is not None:
            self._stream.close()

    def write(self, function: Any, at: float) -> None:
        """Evaluate ``function`` on every probe point; add a row per point at time ``at`` (s)."""
        self.write_values(self._points.evaluate(function), at)

    def write_values(self, values: Any, at: float) -> None:
        """Add a row per point at time ``at`` (s), given the values :meth:`write` would find."""
        self._last, self._last_time = values, at
        if self._writer is None:
            return
        dimension = self._points.space.dimension
        if not self._header:
            self._header = True
            if values.shape[1] == 1:
                columns = [f"{self._field} [{self._unit}]"]
            else:
                columns = [f"{self._field}[{i}] [{self._unit}]" for i in range(values.shape[1])]
            coordinates = [f"{c} [m]" for c in self._points.space.coordinates]
            self._writer.writerow(["time [s]", "probe", "index", *coordinates, *columns])
        for (name, index), xyz, row in zip(
            self._points.rows, self._points.coordinates, values, strict=True
        ):
            self._writer.writerow(
                [
                    repr(float(at)),
                    name,
                    index,
                    *(repr(float(c)) for c in xyz[:dimension]),
                    *("" if math.isnan(v) else repr(float(v)) for v in row),
                ]
            )

    def summaries(self) -> list[ProbeSummaryValues]:
        """Each probe's range at the last instant written, per component of a vector field.

        Over the points where the field has a value; a probe with none (all
        outside the field's regions, ADR 0025) has no summary.
        """
        import numpy as np

        if self._last is None:
            return []
        names = component_names(self._last.shape[1], self._points.space.coordinates)
        result = []
        start = 0
        for probe in self._points.probes:
            count = len(probe.points)
            values = self._last[start : start + count, :]
            start += count
            values = values[~np.isnan(values).any(axis=1)]
            if not values.size:
                continue
            components = tuple(
                (name, float(values[:, i].min()), float(values[:, i].max()))
                for i, name in enumerate(names)
            )
            result.append(
                ProbeSummaryValues(
                    str(probe.name),
                    probe.kind,
                    count,
                    float(values.min()),
                    float(values.max()),
                    self._last_time,
                    components if len(components) > 1 else (),
                )
            )
        return result


def component_names(count: int, coordinates: tuple[str, ...]) -> tuple[str, ...]:
    """Names of a field's components: the coordinates of the space, else their numbers.

    Parameters
    ----------
    count : int
        Number of components (1 for a scalar field).
    coordinates : tuple of str
        Names of the space's coordinates (``x``, ``y``; ``r``, ``z``).

    Returns
    -------
    tuple of str
        ``("x", "y")`` for a vector field of a plane model; ``("0", "1", ...)``
        when the count differs from the coordinates.
    """
    if count == len(coordinates):
        return coordinates
    return tuple(str(i) for i in range(count))
