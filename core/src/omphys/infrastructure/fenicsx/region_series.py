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
object.

:class:`CouplingSeries` does the same for the quantities the couplings of a
cluster report per region (the Joule power), which belong to a coupling and not
to one physics: they go to the manifest's ``coupling`` entry.

The integrals over boundaries (ADR 0093) are in :mod:`.boundary_integrals`; the series of a
physics evaluates them at the same instants. dolfinx is
imported lazily.
"""

from __future__ import annotations

import csv
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import TracebackType
from typing import Any, Self, TextIO

from omphys.application.ports.simulation import SimulationError
from omphys.domain.coupling import CouplingSetup
from omphys.domain.model import SimulationModel
from omphys.domain.physics import PhysicsSetup
from omphys.domain.results import IntegralOperation, RegionIntegral
from omphys.domain.shared import Identifier, Quantity
from omphys.infrastructure.fenicsx.boundary_integrals import FaceSeries
from omphys.infrastructure.fenicsx.components import components_over
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.coupling import (
    BoundaryIntegrals,
    CoupledGroup,
    RegionIntegrand,
    load_coupling,
)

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
        self.faces = FaceSeries(
            model,
            context,
            model.boundary_integrals_of(setup) if integrals else (),
            output_dir,
            stem,
        )
        """The boundary integrals evaluated with this physics (ADR 0093)."""
        self.file = regions_file(output_dir, stem)
        self._stream: TextIO | None = None
        self._writer: Any = None
        self._last: list[RegionEntry] = []
        self._forms: dict[tuple[str, str | None], tuple[int, Any, Any]] = {}
        self._cells: dict[str, Any] = {}

    def __bool__(self) -> bool:
        """Whether there is anything to evaluate."""
        return self._over_regions or bool(self.faces)

    @property
    def _over_regions(self) -> bool:
        return self._aggregate or bool(self._integrals)

    def __enter__(self) -> Self:
        """Open the files on rank 0, if there is anything to write."""
        self.faces.open()
        if self._over_regions and self._context.mesh.comm.rank == 0:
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
        """Close the files."""
        self.faces.close()
        if self._stream is not None:
            self._stream.close()

    @property
    def files(self) -> list[Path]:
        """The CSV files written."""
        return [*([self.file] if self._over_regions else []), *self.faces.files]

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
        if self._integrals or self.faces:
            clock = self._context.time
            before = float(clock.value)
            clock.value = at
            try:
                for item in self._integrals:
                    entries.extend(self._integral(item, u, fields or {}, at))
                if self.faces:
                    self.faces.write(at, u, self._read(u, fields or {}))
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

    def _read(self, u: Any, fields: Mapping[str, Any]) -> dict[str, Any]:
        """Return the fields given, over the context's, with the components of the vector ones."""
        context = self._context
        base = {**context.fields, **context.state_fields}
        return components_over(base, {**fields, self._field: u}, context.coordinates)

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
                f = context.value(item.expression, self._read(u, fields))
            except SimulationError as error:
                raise SimulationError(
                    f"region integral {name}: {error}", error.location
                ) from error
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
                    f = context.value(item.expression, self._read(u, fields))
                except SimulationError as error:
                    raise SimulationError(
                        f"region integral {name}: {error}", error.location
                    ) from error
                dx = context.dx(members)
                return f * dx, (one * dx if mean else None)

            total, measure = self._compiled((name, label), u, build)
            value = self._sum(total)
            if measure is not None:
                size = self._sum(measure)
                value = value / size if size > 0 else float("nan")
            entries.append((name, label, self._units[name], value, at))
        return entries


_Item = RegionIntegrand | BoundaryIntegrals
"""What a coupling reports, per region or per boundary."""


@dataclass(slots=True)
class _CouplingQuantity:
    """One quantity of a coupling: its compiled integral per place and its values so far."""

    coupling: str
    item: RegionIntegrand | BoundaryIntegrals
    context: FenicsxContext
    forms: list[tuple[str, Any]]
    values: list[list[float]] = field(default_factory=list)
    """Per instant: the value of each place, in the order of ``forms``, then the total."""

    def evaluate(self) -> None:
        """Integrate over each region or boundary, on every process."""
        from dolfinx import fem
        from mpi4py import MPI

        comm = self.context.mesh.comm
        found = [
            float(comm.allreduce(float(fem.assemble_scalar(form)), op=MPI.SUM))
            for _, form in self.forms
        ]
        self.values.append([*found, sum(found)])

    def series(self) -> list[tuple[_Item, list[str], list[list[float]]]]:
        """Return the quantity, its regions or boundaries and its values."""
        return [(self.item, [place for place, _ in self.forms], self.values)]


class _CouplingTable:
    """Several quantities of one coupling, integrated cell by cell in one assembly."""

    def __init__(
        self,
        coupling: str,
        items: Sequence[RegionIntegrand],
        context: FenicsxContext,
        regions: Sequence[Identifier],
    ) -> None:
        """Compile the integrals of every quantity over each cell, and list the cells by region."""
        import ufl
        from dolfinx import fem

        self.coupling = coupling
        self.context = context
        self._items = tuple(items)
        self._regions = [str(region) for region in regions]
        self._values: list[list[list[float]]] = [[] for _ in items]
        space = fem.functionspace(context.mesh, ("DG", 0, (len(items),)))
        test = ufl.TestFunction(space)
        dx = context.dx(regions)
        self._form = context.form(
            sum(item.integrand * test[i] * dx for i, item in enumerate(items))
        )
        owned = context.mesh.topology.index_map(context.mesh.topology.dim).size_local
        cells = [context.cell_tags.find(context.region_tag(region)) for region in regions]
        self._dofs = [space.dofmap.list[found[found < owned], 0] for found in cells]

    def evaluate(self) -> None:
        """Assemble once and add up the cells of each region, on every process."""
        import numpy as np
        from dolfinx import fem
        from mpi4py import MPI

        cells = fem.assemble_vector(self._form).array.reshape(-1, len(self._items))
        local = np.array([cells[dofs].sum(axis=0) for dofs in self._dofs])
        total = self.context.mesh.comm.allreduce(local, op=MPI.SUM)
        for i, rows in enumerate(self._values):
            found = [float(value) for value in total[:, i]]
            rows.append([*found, sum(found)])

    def series(self) -> list[tuple[_Item, list[str], list[list[float]]]]:
        """Return each quantity, the regions and its values."""
        return [
            (item, self._regions, values)
            for item, values in zip(self._items, self._values, strict=True)
        ]


class CouplingSeries:
    """The couplings' ``region_quantities`` over each of their regions, and the total.

    Those of ``boundary_integrals`` are recorded with them, by boundary.

    A coupling whose FEniCSx terms define ``region_quantities`` (see
    :class:`~omphys.infrastructure.fenicsx.coupling.FenicsxCoupling`) gives
    integrands, such as the Joule power density; each is integrated with the
    receiving physics' ``dx`` (the first one's, if several) over every region of the
    coupling, at each call of :meth:`evaluate` (the output instants of a transient step,
    the end of a stationary one). The forms read the fields the group solves, so they are
    compiled once; several quantities of one coupling are one form, tested with a
    function per quantity and cell and added up by region, since a form for each one
    and region would take long to compile (the rates of a mechanism). The sums are over
    every process: evaluate on all of them.

    Parameters
    ----------
    model : SimulationModel
        The model, for the regions of each coupling.
    couplings : sequence of (CouplingSetup, CoupledGroup)
        The couplings of the cluster, with the physics they bind.
    """

    def __init__(
        self, model: SimulationModel, couplings: Sequence[tuple[CouplingSetup, CoupledGroup]]
    ) -> None:
        """Compile the integrals of every quantity."""
        self.times: list[float] = []
        """Instants evaluated, in s."""
        self._quantities: list[_CouplingQuantity | _CouplingTable] = []
        for coupling, group in couplings:
            terms_of = load_coupling(str(coupling.interface.name))
            on_boundaries = getattr(terms_of, "boundary_integrals", None)
            if on_boundaries is not None:
                context = group[coupling.written_slots[0].name].context
                for found in on_boundaries(group, coupling):
                    compiled = [(name, context.form(form)) for name, form in found.forms.items()]
                    self._quantities.append(
                        _CouplingQuantity(str(coupling.label), found, context, compiled)
                    )
            report = getattr(terms_of, "region_quantities", None)
            if report is None:
                continue
            context = group[coupling.written_slots[0].name].context
            items: list[RegionIntegrand] = report(group, coupling)
            if len(items) > 1:
                regions = model.coupling_regions(coupling)
                self._quantities.append(
                    _CouplingTable(str(coupling.label), items, context, regions)
                )
                continue
            for item in items:
                forms = [
                    (str(region), context.form(item.integrand * context.dx([region])))
                    for region in model.coupling_regions(coupling)
                ]
                self._quantities.append(
                    _CouplingQuantity(str(coupling.label), item, context, forms)
                )

    def __bool__(self) -> bool:
        """Whether some coupling reports a quantity."""
        return bool(self._quantities)

    def evaluate(self, at: float) -> None:
        """Integrate every quantity with the current fields, at time ``at`` (s)."""
        if not self:
            return
        self.times.append(float(at))
        for quantity in self._quantities:
            clock = quantity.context.time
            before = float(clock.value)
            clock.value = at
            try:
                quantity.evaluate()
            finally:
                clock.value = before

    def _entries(self) -> list[tuple[dict[str, Any], list[float]]]:
        """Labels of each quantity and place (``None``: the total), and its values in time."""
        entries: list[tuple[dict[str, Any], list[float]]] = []
        for quantity in self._quantities:
            for item, places, values in quantity.series():
                kind = "boundary" if isinstance(item, BoundaryIntegrals) else "region"
                for column, place in enumerate([*places, None]):
                    labels = {
                        "coupling": quantity.coupling,
                        "name": item.name,
                        **({"description": item.description} if item.description else {}),
                        kind: place,
                        "unit": item.unit,
                    }
                    entries.append((labels, [row[column] for row in values]))
        return entries

    def last(self) -> list[dict[str, Any]]:
        """Return the manifest's ``quantities``: the values of the last instant evaluated."""
        return [{**labels, "value": values[-1]} for labels, values in self._entries() if values]

    def report(self) -> dict[str, Any]:
        """Return the manifest's ``quantity_series``: every value, at ``times_s``."""
        return {
            "times_s": list(self.times),
            "series": [{**labels, "values": values} for labels, values in self._entries()],
        }
