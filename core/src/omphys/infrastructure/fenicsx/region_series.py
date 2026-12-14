r"""Region aggregates and region integrals at every instant a field is written (ADR 0041).

:class:`RegionSeries` follows one physics in one study step. Each time the
backend writes the solved field (the output instants of a transient step, the
end of a stationary one) it evaluates:

- the **region aggregates** of the field, if ``output.region_aggregates`` asks
  for it (ADR 0040): ``<field>_min`` and ``<field>_max`` over the degrees of
  freedom of the cells of each region of the physics, and ``<field>_mean``,
  :math:`\int_R f \, dx / \int_R dx`;
- the **region integrals** evaluated with this physics
  (``output.region_integrals``, :meth:`SimulationModel.integral_physics`):
  :math:`\int_R f \, dx` or the mean, for the expression :math:`f` (UFL of
  :meth:`FenicsxContext.value`, with the physics' field, the fields of the other
  physics it sees and ``t`` at the instant written), or its largest or smallest
  value at the interpolation points of a discontinuous Lagrange element in every
  cell of the region (the cells of the region only, so a gradient on a face
  between two regions is the one-sided value of the region asked for);

for each region and for all of them (``region: None``), with the context's
measure (weighted by :math:`2 \pi r` on axisymmetric models). Every instant goes
to ``<stem>_regions.csv`` (rank 0), in a long format::

    time[s], quantity, region, unit, value

(an empty region is the total), and :meth:`RegionSeries.keep` returns the values
of the last instant for the manifest. The forms are compiled once per field
object. dolfinx is imported lazily.
"""

from __future__ import annotations

import csv
from collections.abc import Mapping
from pathlib import Path
from types import TracebackType
from typing import Any, Self, TextIO

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.domain.physics import PhysicsSetup
from omphys.domain.results import IntegralOperation, RegionIntegral
from omphys.domain.shared import Identifier, Quantity
from omphys.infrastructure.fenicsx.context import FenicsxContext

RegionEntry = tuple[str, str | None, str, float, float | None]
"""A region quantity before it is labelled: name, region (``None``: total), unit, value, time."""


def regions_file(directory: Path, stem: str) -> Path:
    """CSV file with the region series of the field written to ``<stem>.xdmf``."""
    return directory / f"{stem}_regions.csv"


class RegionSeries:
    """Region aggregates of a solved field and region integrals, at every instant written.

    Use it as a context manager on every MPI process (the assemblies are
    collective). With nothing to evaluate it does nothing and writes no file.

    Parameters
    ----------
    model : SimulationModel
        The model; its ``output`` says what to evaluate.
    context : FenicsxContext
        Context of the physics (mesh, measures, time, the other fields).
    setup : PhysicsSetup
        The physics.
    field_name, unit : str
        Name and SI unit of the solved field.
    output_dir : Path
        Results folder.
    stem : str
        Stem of the solved field's files.
    regions : tuple of Identifier, optional
        Regions of the aggregates; the physics' when empty. A state variable
        of the user (ADR 0042) gives its own.
    integrals : bool, optional
        Whether the region integrals evaluated with this physics belong here
        (``True``, the solved field's series) or not (a state variable's).
    """

    def __init__(
        self,
        model: SimulationModel,
        context: FenicsxContext,
        setup: PhysicsSetup,
        field_name: str,
        unit: str,
        output_dir: Path,
        stem: str,
        *,
        regions: tuple[Identifier, ...] = (),
        integrals: bool = True,
    ) -> None:
        self._model = model
        self._regions = tuple(regions)
        self._context = context
        self._field = field_name
        self._unit = unit or "1"
        self._aggregate = model.output.aggregates(field_name)
        self._integrals: list[RegionIntegral] = [
            item
            for item in model.output.region_integrals
            if integrals and model.integral_physics(item).label == setup.label
        ]
        self._units = {str(item.name): model.integral_unit(item) for item in self._integrals}
        self.file = regions_file(output_dir, stem)
        self._stream: TextIO | None = None
        self._writer: Any = None
        self._last: list[RegionEntry] = []
        self._forms: dict[tuple[str, str | None], tuple[int, Any, Any]] = {}
        self._cells: dict[str, Any] = {}

    def __bool__(self) -> bool:
        """Whether there is anything to evaluate."""
        return self._aggregate or bool(self._integrals)

    def __enter__(self) -> Self:
        """Open the file on rank 0, if there is anything to write."""
        if self and self._context.mesh.comm.rank == 0:
            self._stream = self.file.open("w", encoding="utf-8", newline="")
            self._writer = csv.writer(self._stream)
            self._writer.writerow(["time [s]", "quantity", "region", "unit", "value"])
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

    @property
    def files(self) -> list[Path]:
        """The CSV file, if one was written."""
        return [self.file] if self else []

    def write(self, at: float, u: Any, fields: Mapping[str, Any] | None = None) -> None:
        """Evaluate everything at time ``at`` (s) with the solved field ``u``.

        ``fields`` are fields of other physics solved with this one (a coupled
        group), over the context's own.
        """
        if not self:
            return
        entries: list[RegionEntry] = []
        if self._aggregate and getattr(u, "ufl_shape", None) == ():
            entries.extend(self._aggregates(u, at))
        if self._integrals:
            clock = self._context.time
            before = float(clock.value)
            clock.value = at
            try:
                for item in self._integrals:
                    entries.extend(self._integral(item, u, fields or {}, at))
            finally:
                clock.value = before
        self._last = entries
        if self._writer is not None:
            for name, region, unit, value, _ in entries:
                self._writer.writerow([repr(float(at)), name, region or "", unit, repr(value)])

    def keep(self, time: float | None) -> list[RegionEntry]:
        """Return the last instant's values, labelled with ``time`` (``None``: stationary)."""
        return [(name, region, unit, value, time) for name, region, unit, value, _ in self._last]

    # ------------------------------------------------------------ evaluation

    def _groups(self, regions: tuple[Identifier, ...]) -> list[tuple[str | None, tuple[Any, ...]]]:
        """Each region on its own, then all of them (``None``)."""
        chosen = regions or self._context.regions()
        return [*((str(r), (r,)) for r in chosen), (None, tuple(chosen))]

    def _cells_of(self, label: str | None, members: tuple[Identifier, ...]) -> Any:
        """Local cells of some regions (cached per group label)."""
        import numpy as np

        key = ",".join(str(m) for m in members)
        if key not in self._cells:
            context = self._context
            found = [context.cell_tags.find(context.region_tag(r)) for r in members]
            self._cells[key] = (
                np.concatenate(found).astype(np.int32) if found else np.empty(0, np.int32)
            )
        return self._cells[key]

    def _compiled(self, key: tuple[str, str | None], u: Any, build: Any) -> tuple[Any, Any]:
        """Compiled forms of a key for the field object ``u``, built once per object."""
        cached = self._forms.get(key)
        if cached is None or cached[0] != id(u):
            total, measure = build()
            context = self._context
            cached = (
                id(u),
                context.form(total),
                None if measure is None else context.form(measure),
            )
            self._forms[key] = cached
        return cached[1], cached[2]

    def _sum(self, form: Any) -> float:
        from dolfinx import fem
        from mpi4py import MPI

        comm = self._context.mesh.comm
        return float(comm.allreduce(fem.assemble_scalar(form), op=MPI.SUM))

    def _aggregates(self, u: Any, at: float) -> list[RegionEntry]:
        import numpy as np
        from mpi4py import MPI

        context = self._context
        comm = context.mesh.comm
        dofmap = u.function_space.dofmap.list
        values = u.x.array
        one = context.constant(Quantity.dimensionless(1))
        entries: list[RegionEntry] = []
        for label, members in self._groups(self._regions):
            cells = self._cells_of(label, members)
            local = values[np.unique(dofmap[cells].ravel())] if len(cells) else np.empty(0)
            low = comm.allreduce(float(local.min(initial=np.inf)), op=MPI.MIN)
            high = comm.allreduce(float(local.max(initial=-np.inf)), op=MPI.MAX)

            def build(members: tuple[Identifier, ...] = members) -> tuple[Any, Any]:
                dx = context.dx(members)
                return u * dx, one * dx

            total, measure = self._compiled(("\0aggregate", label), u, build)
            size = self._sum(measure)
            mean = self._sum(total) / size if size > 0 else float("nan")
            for suffix, value in (("min", low), ("max", high), ("mean", mean)):
                entries.append((f"{self._field}_{suffix}", label, self._unit, value, at))
        return entries

    def _extreme(
        self, item: RegionIntegral, u: Any, fields: Mapping[str, Any], at: float
    ) -> list[RegionEntry]:
        """Largest or smallest value of the expression at the Lagrange points of each cell."""
        import numpy as np
        import ufl
        from dolfinx import fem
        from mpi4py import MPI

        context = self._context
        name = str(item.name)
        key = (name, "\0extreme")
        cached = self._forms.get(key)
        if cached is None or cached[0] != id(u):
            try:
                f = context.value(item.expression, {**fields, self._field: u})
            except SimulationError as error:
                raise SimulationError(f"region integral {name}: {error}") from error
            if getattr(f, "ufl_shape", ()) != ():
                msg = f"region integral {name}: the expression must be a scalar"
                raise SimulationError(msg)
            degree = context.degree if item.points_degree is None else item.points_degree
            space = fem.functionspace(context.mesh, ("DG", degree))
            # A value UFL folded to a number has no mesh to compile on: add a zero
            # that reads the coordinates.
            zero = context.constant(Quantity.dimensionless(0))
            nothing = zero * ufl.SpatialCoordinate(context.mesh)[0]
            compiled = fem.Expression(f + nothing, space.element.interpolation_points)
            cached = (id(u), fem.Function(space), compiled)
            self._forms[key] = cached
        target, compiled = cached[1], cached[2]
        largest = item.operation is IntegralOperation.MAX
        comm = context.mesh.comm
        dofmap = target.function_space.dofmap.list
        entries: list[RegionEntry] = []
        for label, members in self._groups(item.regions):
            cells = self._cells_of(label, members)
            if len(cells):
                target.interpolate(compiled, cells0=cells)
                local = target.x.array[np.unique(dofmap[cells].ravel())]
            else:
                local = np.empty(0)
            if largest:
                value = comm.allreduce(float(local.max(initial=-np.inf)), op=MPI.MAX)
            else:
                value = comm.allreduce(float(local.min(initial=np.inf)), op=MPI.MIN)
            if not np.isfinite(value):
                value = float("nan")
            entries.append((name, label, self._units[name], float(value), at))
        return entries

    def _integral(
        self, item: RegionIntegral, u: Any, fields: Mapping[str, Any], at: float
    ) -> list[RegionEntry]:
        if item.operation.extreme:
            return self._extreme(item, u, fields, at)
        context = self._context
        name = str(item.name)
        mean = item.operation is IntegralOperation.MEAN
        one = context.constant(Quantity.dimensionless(1))
        entries: list[RegionEntry] = []
        for label, members in self._groups(item.regions):

            def build(members: tuple[Identifier, ...] = members) -> tuple[Any, Any]:
                try:
                    f = context.value(item.expression, {**fields, self._field: u})
                except SimulationError as error:
                    raise SimulationError(f"region integral {name}: {error}") from error
                dx = context.dx(members)
                return f * dx, (one * dx if mean else None)

            total, measure = self._compiled((name, label), u, build)
            value = self._sum(total)
            if measure is not None:
                size = self._sum(measure)
                value = value / size if size > 0 else float("nan")
            entries.append((name, label, self._units[name], value, at))
        return entries
