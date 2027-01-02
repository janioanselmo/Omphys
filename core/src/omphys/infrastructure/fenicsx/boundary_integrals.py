r"""Integrals, means and extremes of an expression over boundaries (ADR 0093).

:class:`FaceSeries` evaluates ``output.boundary_integrals`` at the instants of
:class:`~omphys.infrastructure.fenicsx.region_series.RegionSeries`, which owns it: for each
boundary and for all of them together (``boundary: None``),

- :math:`\int_\Gamma f \, ds`, or :math:`\int_\Gamma f \, ds / \int_\Gamma ds`, with the
  context's measure (weighted by :math:`2 \pi r` on axisymmetric models);
- the largest or the smallest value at the points of a Lagrange element on each face of the
  mesh (the middle of the face with degree 0).

Every face is read from one cell, that of the region ``side`` on an interface between two
regions (:meth:`FenicsxContext.faces`), so a gradient is the one-sided value, and nothing is
averaged. Every instant goes to ``<stem>_boundary_integrals.csv`` (rank 0)::

    time[s], quantity, boundary, unit, value

(an empty boundary is the total). dolfinx is imported lazily.
"""

from __future__ import annotations

import csv
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, TextIO

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.domain.results import BoundaryIntegral, IntegralOperation
from omphys.domain.shared import Quantity
from omphys.infrastructure.fenicsx.context import FenicsxContext

FaceEntry = tuple[str, str | None, str, float, float | None]
"""A boundary integral: name, boundary (``None``: all of them), unit, value, time."""


def boundary_integrals_file(directory: Path, stem: str) -> Path:
    """CSV file with the boundary integrals of the field written to ``<stem>.xdmf``."""
    return directory / f"{stem}_boundary_integrals.csv"


class FaceSeries:
    """Boundary integrals evaluated with one physics, at every instant written.

    With none it does nothing and writes no file. Build it and call it on every MPI process.

    Parameters
    ----------
    model : SimulationModel
        The model, for the units.
    context : FenicsxContext
        Context of the physics.
    items : sequence of BoundaryIntegral
        What to evaluate.
    output_dir : Path
        Results folder.
    stem : str
        Stem of the solved field's files.

    Raises
    ------
    SimulationError
        If a boundary has no face in the region of its ``side``, or a mean is asked for on a
        boundary without area (on the axis of revolution).
    """

    def __init__(
        self,
        model: SimulationModel,
        context: FenicsxContext,
        items: Sequence[BoundaryIntegral],
        output_dir: Path,
        stem: str,
    ) -> None:
        self._context = context
        self._items = tuple(items)
        self._units = {str(item.name): model.integral_unit(item) for item in items}
        self._file = boundary_integrals_file(output_dir, stem)
        self._stream: TextIO | None = None
        self._writer: Any = None
        self._last: list[FaceEntry] = []
        self._forms: dict[tuple[str, str | None], tuple[int, Any]] = {}
        self._faces = {str(item.name): self._groups(item) for item in items}
        self._sizes = {
            str(item.name): self._areas(item)
            for item in items
            if item.operation is IntegralOperation.MEAN
        }

    def __bool__(self) -> bool:
        """Whether there is anything to evaluate."""
        return bool(self._items)

    @property
    def files(self) -> list[Path]:
        """The CSV file, if one was written."""
        return [self._file] if self else []

    def open(self) -> None:
        """Open the file on rank 0, if there is anything to write."""
        if self and self._context.mesh.comm.rank == 0:
            self._stream = self._file.open("w", encoding="utf-8", newline="")
            self._writer = csv.writer(self._stream)
            self._writer.writerow(["time [s]", "quantity", "boundary", "unit", "value"])

    def close(self) -> None:
        """Close the file."""
        if self._stream is not None:
            self._stream.close()

    def write(self, at: float, u: Any, fields: Mapping[str, Any]) -> None:
        """Evaluate everything at time ``at`` (s), which the context's clock already shows.

        ``u`` is the solved field and ``fields`` every field that the expressions may read.
        """
        self._last = [
            (str(item.name), label, self._units[str(item.name)], value, at)
            for item in self._items
            for label, value in (
                self._extremes(item, u, fields)
                if item.operation.extreme
                else self._integrals(item, u, fields)
            )
        ]
        if self._writer is not None:
            for name, boundary, unit, value, _ in self._last:
                self._writer.writerow([repr(float(at)), name, boundary or "", unit, repr(value)])

    def keep(self, time: float | None) -> list[FaceEntry]:
        """Return the last instant's values, labelled with ``time`` (``None``: stationary)."""
        return [(name, place, unit, value, time) for name, place, unit, value, _ in self._last]

    # ------------------------------------------------------------------ places

    def _groups(self, item: BoundaryIntegral) -> dict[str | None, Any]:
        """Return the faces of each boundary on this process, then those of all (``None``)."""
        import numpy as np
        from mpi4py import MPI

        context = self._context
        found: dict[str | None, Any] = {}
        for name in item.boundaries:
            faces = context.faces(name, item.side)
            if context.mesh.comm.allreduce(len(faces), op=MPI.SUM) == 0:
                regions = (item.side,) if item.side is not None else context.regions()
                msg = (
                    f"boundary integral {item.name}: boundary {name} has no face on "
                    f"{', '.join(map(str, regions))}"
                )
                raise SimulationError(msg)
            found[str(name)] = faces
        found[None] = np.concatenate(list(found.values()))
        return found

    def _areas(self, item: BoundaryIntegral) -> dict[str | None, float]:
        """Return the measure of each group of faces, which a mean divides by."""
        context = self._context
        one = context.constant(Quantity.dimensionless(1))
        sizes: dict[str | None, float] = {}
        for label, faces in self._faces[str(item.name)].items():
            sizes[label] = self._sum(context.form(one * context.ds_of(faces)))
            if sizes[label] <= context.no_area():
                place = label or ", ".join(map(str, item.boundaries))
                msg = (
                    f"boundary integral {item.name}: {place} has no area to take the mean over; "
                    "a boundary on the axis of revolution has none: ask for max or min, or put a "
                    "line probe on it"
                )
                raise SimulationError(msg)
        return sizes

    # ------------------------------------------------------------- evaluation

    def _sum(self, form: Any) -> float:
        from dolfinx import fem
        from mpi4py import MPI

        local = float(fem.assemble_scalar(form))
        return float(self._context.mesh.comm.allreduce(local, op=MPI.SUM))

    def _value(self, item: BoundaryIntegral, fields: Mapping[str, Any]) -> Any:
        """UFL of the expression."""
        try:
            return self._context.value(item.expression, fields)
        except SimulationError as error:
            raise SimulationError(
                f"boundary integral {item.name}: {error}", error.location
            ) from error

    def _integrals(
        self, item: BoundaryIntegral, u: Any, fields: Mapping[str, Any]
    ) -> list[tuple[str | None, float]]:
        name = str(item.name)
        entries: list[tuple[str | None, float]] = []
        for label, faces in self._faces[name].items():
            cached = self._forms.get((name, label))
            if cached is None or cached[0] != id(u):
                form = self._value(item, fields) * self._context.ds_of(faces)
                cached = (id(u), self._context.form(form))
                self._forms[name, label] = cached
            value = self._sum(cached[1])
            if name in self._sizes:
                value /= self._sizes[name][label]
            entries.append((label, value))
        return entries

    def _extremes(
        self, item: BoundaryIntegral, u: Any, fields: Mapping[str, Any]
    ) -> list[tuple[str | None, float]]:
        """Largest or smallest value at the points of each face, in the cell it is read from."""
        import numpy as np
        import ufl
        from dolfinx import fem
        from mpi4py import MPI

        context = self._context
        name = str(item.name)
        degree = context.degree if item.points_degree is None else item.points_degree
        points, starts = face_points(context.mesh, degree)
        cached = self._forms.get((name, None))
        if cached is None or cached[0] != id(u):
            # a value that UFL folded to a number has no mesh: add a zero that reads the
            # coordinates
            zero = context.constant(Quantity.dimensionless(0))
            f = self._value(item, fields) + zero * ufl.SpatialCoordinate(context.mesh)[0]
            cached = (id(u), fem.Expression(f, points))
            self._forms[name, None] = cached
        largest = item.operation is IntegralOperation.MAX
        outside = -np.inf if largest else np.inf
        entries: list[tuple[str | None, float]] = []
        for label, faces in self._faces[name].items():
            best = outside
            if len(faces):
                values = cached[1].eval(context.mesh, faces[:, 0]).reshape(len(faces), -1)
                number = np.arange(len(points))
                first, last = starts[faces[:, 1]], starts[faces[:, 1] + 1]
                here = (number >= first[:, None]) & (number < last[:, None])
                best = float(values[here].max() if largest else values[here].min())
            found = context.mesh.comm.allreduce(best, op=MPI.MAX if largest else MPI.MIN)
            entries.append((label, float(found)))
        return entries


def face_points(mesh: Any, degree: int) -> tuple[Any, Any]:
    """Points of a Lagrange element on every face of the reference cell.

    Parameters
    ----------
    mesh : dolfinx.mesh.Mesh
        For the type of its cells.
    degree : int
        Degree of the element; 0 is the middle of the face.

    Returns
    -------
    tuple of ndarray
        The points, face after face, in the coordinates of the reference cell, and where
        those of each face start (one more entry than faces).
    """
    import basix
    import numpy as np

    cell = mesh.basix_cell()
    corners, faces = basix.geometry(cell), basix.topology(cell)[-2]
    types = {2: basix.CellType.interval, 3: basix.CellType.triangle}
    found = []
    for face in faces:
        at = corners[face]
        if len(face) == 1 or degree == 0:
            found.append(at.mean(axis=0, keepdims=True))
            continue
        kind = types.get(len(face), basix.CellType.quadrilateral)
        element = basix.create_element(
            basix.ElementFamily.P, kind, degree, basix.LagrangeVariant.gll_warped
        )
        sides = at[1 : 1 + element.points.shape[1]] - at[0]
        found.append(at[0] + element.points @ sides)
    starts = np.cumsum([0, *map(len, found)])
    return np.concatenate(found), starts


__all__ = ["FaceEntry", "FaceSeries", "boundary_integrals_file", "face_points"]
