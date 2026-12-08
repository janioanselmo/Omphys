"""Sample solved fields on the model's probes and write them to CSV (ADR 0019).

The points of every probe are located once on the mesh, before solving, with
dolfinx's bounding-box tree: a point outside the mesh is an error then, not
after a long solve. In parallel each point is evaluated by one process only,
the lowest rank that owns a cell containing it (a point on the boundary
between two partitions is counted once); the values are gathered on every
process, and only rank 0 writes the file.

The CSV file of a field (``<stem>_probes.csv``, next to its XDMF file) has
one row per probe point and instant written, in a long format::

    time[s], probe, index, x[m], y[m], z[m], temperature[K]

``index`` counts the points of a line from 0 (0 for a point probe); the
coordinate columns are those of the model's space (``r [m],z [m]`` on
``2d_axisymmetric`` models). Values are in SI units, written with every digit
of the double. A vector field would get one column per component,
``<name>[i] [unit]``.

dolfinx, mpi4py and numpy are imported inside the functions.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any, Self, TextIO

from omphys.application.ports.simulation import SimulationError
from omphys.domain.geometry import Space
from omphys.domain.results import Probe

GEOMETRIC_DIMENSION = 3
"""dolfinx stores mesh coordinates with three components, whatever the space."""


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
        Range of the (first component of the) field on the probe's points.
    time : float
        Instant written last, in s.
    """

    probe: str
    kind: str
    points: int
    minimum: float
    maximum: float
    time: float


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

    Raises
    ------
    SimulationError
        On every process, if a point is outside the mesh; the message names
        each probe concerned and its first point outside.
    """

    def __init__(self, mesh: Any, probes: tuple[Probe, ...], space: Space) -> None:
        import numpy as np
        from dolfinx import geometry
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

        tdim = mesh.topology.dim
        owned = mesh.topology.index_map(tdim).size_local
        tree = geometry.bb_tree(mesh, tdim, entities=np.arange(owned, dtype=np.int32))
        candidates = geometry.compute_collisions_points(tree, coordinates)
        colliding = geometry.compute_colliding_cells(mesh, candidates, coordinates)
        cells = np.full(len(rows), -1, dtype=np.int32)
        for row in range(len(rows)):
            links = colliding.links(row)
            if len(links):
                cells[row] = links[0]
        size = self.comm.size
        mine = np.where(cells >= 0, self.comm.rank, size).astype(np.int32)
        owner = np.empty_like(mine)
        self.comm.Allreduce(mine, owner, op=MPI.MIN)
        outside = owner == size
        if outside.any():
            raise SimulationError(self._outside_message(outside))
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

    def evaluate(self, function: Any) -> Any:
        """Values of ``function`` at every point, on every process.

        Returns
        -------
        numpy.ndarray
            Shape ``(points, components)``, in the order of :attr:`rows`.
        """
        import numpy as np

        components = int(np.prod(function.ufl_shape, dtype=int))
        if len(self._local):
            values = function.eval(self.coordinates[self._local], self._cells)
        else:
            values = np.zeros((0, components), dtype=np.float64)
        values = np.asarray(values, dtype=np.float64).reshape(-1, components)
        result = np.zeros((len(self.rows), components), dtype=np.float64)
        for indices, part in self.comm.allgather((self._local, values)):
            result[indices] = part
        return result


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
        values = self._points.evaluate(function)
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
                    *(repr(float(v)) for v in row),
                ]
            )

    def summaries(self) -> list[ProbeSummaryValues]:
        """Each probe's range at the last instant written (first component of the field)."""
        if self._last is None:
            return []
        result = []
        start = 0
        for probe in self._points.probes:
            count = len(probe.points)
            values = self._last[start : start + count, 0]
            start += count
            result.append(
                ProbeSummaryValues(
                    str(probe.name),
                    probe.kind,
                    count,
                    float(values.min()),
                    float(values.max()),
                    self._last_time,
                )
            )
        return result
