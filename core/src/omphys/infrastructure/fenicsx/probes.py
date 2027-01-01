"""Sample solved fields on the model's probes and write them to CSV (ADR 0019).

The points of every probe are located once on the mesh, before solving, with
dolfinx's bounding-box tree: a point outside the mesh is an error then, not
after a long solve. In parallel each point is evaluated by one process only,
the lowest rank that owns a cell containing it (a point on the boundary
between two partitions is counted once); the values are gathered on every
process, and only rank 0 writes the file. On second-order (curved) cells the
point is mapped back to the reference cell instead (:func:`_curved_cells`).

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

        if mesh.geometry.cmaps[0].degree > 1:
            cells = _curved_cells(mesh, coordinates)
        else:
            cells = _straight_cells(mesh, coordinates)
        size = self.comm.size
        mine = np.where(cells >= 0, self.comm.rank, size).astype(np.int32)
        owner = np.empty_like(mine)
        self.comm.Allreduce(mine, owner, op=MPI.MIN)
        outside = owner == size
        if strict and outside.any():
            raise SimulationError(self._outside_message(outside))
        self.outside = outside
        """Whether each point (one per row of :attr:`rows`) lies outside the mesh."""
        local = np.flatnonzero(owner == self.comm.rank).astype(np.int32)
        self._local = local
        self._cells = cells[local]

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
    from dolfinx import geometry

    tdim = mesh.topology.dim
    owned = mesh.topology.index_map(tdim).size_local
    found = np.full(len(coordinates), -1, dtype=np.int32)
    if not owned or not len(coordinates):
        return found
    tree = geometry.bb_tree(mesh, tdim, entities=np.arange(owned, dtype=np.int32))
    candidates = geometry.compute_collisions_points(tree, coordinates)
    cells = np.asarray(candidates.array)
    rows = np.repeat(np.arange(len(coordinates)), np.diff(candidates.offsets))
    nodes = mesh.geometry.x[mesh.geometry.dofmaps[0][cells]][:, :, :tdim]
    # x = first vertex + edges . reference coordinates
    inverse = np.linalg.inv(np.swapaxes(nodes[:, 1:] - nodes[:, :1], 1, 2))
    offsets = coordinates[rows][:, :tdim] - nodes[:, 0]
    reference = np.einsum("nij,nj->ni", inverse, offsets)
    outside = np.maximum(-reference.min(axis=1), reference.sum(axis=1) - 1.0)
    largest = np.abs(nodes).max(axis=(1, 2))
    rounding = ROUND_OFF * largest * np.abs(inverse).sum(axis=2).max(axis=1)
    inside = np.flatnonzero(outside <= REFERENCE_TOLERANCE + rounding)
    first, where = np.unique(rows[inside], return_index=True)
    found[first] = cells[inside[where]]
    return found


def _curved_cells(mesh: Any, coordinates: Any) -> Any:
    """Return the owned cell that holds each point on a mesh of second-order simplices, or -1.

    dolfinx's test for a point in a cell takes the cell as the simplex of its
    vertices, which misses the points between a chord and its arc and gives
    those next to a curved interface to the wrong side. Here each candidate
    maps the point back to the reference simplex. The candidates come from the
    bounding boxes of the nodes, padded: an edge may pass the box of its three
    nodes, by less than the distance of the middle node from the chord, and the
    inside of a cell by less than 3/2 of the largest of them.
    """
    import numpy as np
    from dolfinx import geometry

    topology = mesh.topology
    tdim = topology.dim
    owned = topology.index_map(tdim).size_local
    cells = np.full(len(coordinates), -1, dtype=np.int32)
    if not owned:
        return cells
    cmap = mesh.geometry.cmaps[0]
    nodes = mesh.geometry.x[mesh.geometry.dofmaps[0][:owned]]
    bulge = 0.0
    for edge, (first, second) in enumerate(_EDGES[tdim]):
        middle = nodes[:, tdim + 1 + edge]
        chord = 0.5 * (nodes[:, first] + nodes[:, second])
        bulge = max(bulge, float(np.linalg.norm(middle - chord, axis=1).max()))
    tree = geometry.bb_tree(
        mesh, tdim, padding=1.5 * bulge, entities=np.arange(owned, dtype=np.int32)
    )
    candidates = geometry.compute_collisions_points(tree, coordinates)
    for row, point in enumerate(coordinates):
        best = REFERENCE_TOLERANCE
        for cell in candidates.links(row):
            try:
                reference = cmap.pull_back(
                    point[None, :tdim].copy(), nodes[cell][:, :tdim].copy()
                )[0]
            except RuntimeError:  # Newton's method finds no such point: far from the cell
                continue
            outside = max(-float(reference.min()), float(reference.sum()) - 1.0)
            if outside < best:
                best, cells[row] = outside, cell
    return cells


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
