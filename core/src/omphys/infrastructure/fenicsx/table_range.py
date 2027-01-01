"""Whether a solved field left the tables and validity ranges of its materials (ADR 0024, §5).

Outside a table the backend holds the end values (``extrapolation: constant``),
and a property's ``valid_for`` range is advice from its source: neither stops
a run, but the run manifest says when the field went there.

:class:`TableRangeMonitor` follows the range of the solved field over the cells
of each material's regions, for every property the formulation asked for
(:attr:`FenicsxContext.used_properties`) that is tabulated in that field or has
a ``valid_for`` range in it. :func:`departures` compares a range with a
property; it is pure Python. :class:`CouplingTableMonitor` does the same for the
tables that a coupling declares (:class:`~.coupling.CouplingTable`). The monitor of a physics
also follows the scalar fields of other physics in which its materials are tabulated or have a
``valid_for`` range (a stiffness, constant or not, in the temperature), with one departure per
property. It also has the properties given by expressions looked at, which have no table
(:mod:`~omphys.infrastructure.fenicsx.property_signs`). dolfinx is imported inside the methods.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from omphys.application.ports.simulation import FieldSummary, SimulationError
from omphys.domain.coupling import CouplingSetup
from omphys.domain.materials import Property, TabulatedModel, scalar_parts
from omphys.domain.model import SimulationModel
from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.coupling import CoupledGroup, CouplingTable, load_coupling
from omphys.infrastructure.fenicsx.property_signs import PropertyDeparture, PropertySigns

EXTRAPOLATED = "extrapolated"
"""Kind of departure: the field went past the first or last point of a table."""
OUTSIDE_VALID_FOR = "outside_valid_for"
"""Kind of departure: the field left the property's ``valid_for`` range."""
RELATIVE_TOLERANCE = 1e-9
"""Slack on the bounds, relative to their size: round-off at a prescribed end value is no
departure."""
SINGLE_TEMPERATURE_SLACK = 10.0
"""Slack, in K, around a value given at one temperature (``valid_for: [20 degC, 20 degC]``): such
a value is used near it, so a warning at any other temperature would come in almost every run. A
choice of use, not a bound on the error. A range with two different bounds has no such slack."""


def _outside(low: float, high: float, lower: float, upper: float, unit: str = "") -> bool:
    """Whether ``[low, high]`` leaves ``[lower, upper]``, in ``unit``, by more than the slack."""
    slack = RELATIVE_TOLERANCE * max(abs(lower), abs(upper), upper - lower)
    if lower == upper and unit == "K":
        slack += SINGLE_TEMPERATURE_SLACK
    return low < lower - slack or high > upper + slack


def departures(
    prop: Property, variable: str, unit: str, low: float, high: float
) -> list[tuple[str, tuple[float, float]]]:
    """Ways in which a field's range leaves a property's table and validity range.

    Parameters
    ----------
    prop : Property
        The material property.
    variable : str
        Name of the field (e.g. ``temperature``).
    unit : str
        SI unit of the field; tables and ranges in another dimension are not compared.
    low, high : float
        Range of the field, in ``unit``.

    Returns
    -------
    list of (str, (float, float))
        :data:`EXTRAPOLATED` with the first and last table points, and/or
        :data:`OUTSIDE_VALID_FOR` with the bounds of the range, in SI; empty
        when the field stays inside both, or within :data:`SINGLE_TEMPERATURE_SLACK` of a
        value given at one temperature.
    """
    found: list[tuple[str, tuple[float, float]]] = []
    for model in scalar_parts(prop.model):  # each principal value of a tensor (ADR 0048)
        if (
            isinstance(model, TabulatedModel)
            and str(model.variable) == variable
            and model.points[0].si_unit == unit
        ):
            first, last = model.points[0].si_value, model.points[-1].si_value
            if _outside(low, high, first, last) and (EXTRAPOLATED, (first, last)) not in found:
                found.append((EXTRAPOLATED, (first, last)))
    for valid in prop.valid_for:
        if str(valid.variable) != variable or valid.minimum.si_unit != unit:
            continue
        lower, upper = valid.minimum.si_value, valid.maximum.si_value
        if _outside(low, high, lower, upper, unit):
            found.append((OUTSIDE_VALID_FOR, (lower, upper)))
    return found


def watched(prop: Property, variable: str) -> bool:
    """Whether a property depends on, or is valid in a range of, the field ``variable``."""
    return tabulated_in(prop, variable) or any(str(r.variable) == variable for r in prop.valid_for)


def tabulated_in(prop: Property, variable: str) -> bool:
    """Whether a property (or a principal value) has a table in the field ``variable``."""
    return any(
        isinstance(model, TabulatedModel) and str(model.variable) == variable
        for model in scalar_parts(prop.model)
    )


@dataclass(frozen=True, slots=True)
class TableDeparture:
    """A table or validity range that a field left: a material property's or a coupling's.

    Parameters
    ----------
    material : str
        Material name; empty for a table of a coupling.
    property : str
        Property name, or the name the coupling gives its table.
    regions : tuple of str
        Regions of the physics made of the material, or those of the coupling.
    kind : str
        :data:`EXTRAPOLATED` or :data:`OUTSIDE_VALID_FOR`.
    limits : tuple of float
        First and last table points, or the bounds of ``valid_for``, in SI.
    minimum, maximum : float
        Range of the field over ``regions``, in SI.
    coupling : str, optional
        Label of the coupling that reads the table, if it is not a material's.
    field, unit : str, optional
        Name and SI unit of the field, if another physics solves it.
    """

    material: str
    property: str
    regions: tuple[str, ...]
    kind: str
    limits: tuple[float, float]
    minimum: float
    maximum: float
    coupling: str = ""
    field: str = ""
    unit: str = ""


Departure = TableDeparture | PropertyDeparture
"""What a monitor finds of a physics: a field out of a table, or a property below its bound."""


@dataclass(slots=True, kw_only=True)
class _Range:
    """Range of a field at the local degrees of freedom of some regions."""

    dofs: Any = None
    low: float = float("inf")
    high: float = float("-inf")

    def widen(self, values: Any) -> None:
        """Take in the current values of the field, ghost values included."""
        if self.dofs.size:
            some = values[self.dofs]
            self.low = min(self.low, float(some.min()))
            self.high = max(self.high, float(some.max()))


def _dofs_of(space: Any, cells: Sequence[Any]) -> Any:
    """Local degrees of freedom of a scalar space on the given groups of cells."""
    import numpy as np

    some = np.concatenate(cells) if cells else np.empty(0, np.int32)
    return np.unique(space.dofmap.list[some].ravel())


def _over_processes(comm: Any, ranges: Sequence[_Range]) -> list[tuple[float, float]]:
    """Global minimum and maximum of each range, in one reduction (collective)."""
    import numpy as np
    from mpi4py import MPI

    local = np.array([r.low for r in ranges] + [-r.high for r in ranges])
    reduced = np.empty_like(local)
    comm.Allreduce(local, reduced, op=MPI.MIN)
    count = len(ranges)
    return [(float(reduced[i]), -float(reduced[count + i])) for i in range(count)]


@dataclass(slots=True)
class _Watch(_Range):
    """A property of one material and the cells of its regions."""

    material: str
    prop: Property
    regions: list[str]
    cells: list[Any]
    field: str = ""  # with its unit and function, when another physics solves it
    unit: str = ""
    source: Any = None


class TableRangeMonitor:
    """Follow the range of a solved field over each material's regions, for its tables.

    The watched properties are fixed at the first :meth:`observe`, from those
    the formulation has asked for by then, so the monitor must be first
    observed after the forms are built. :meth:`observe` is collective and cheap (a
    minimum and a maximum over a few degrees of freedom); :meth:`departures`
    reduces over the processes once. A process that owns no cell of a region
    contributes the neutral elements (``inf``, ``-inf``).

    The values compared are the nodal values on the cells of the regions,
    ghost cells included, so a node on a region's border counts for the
    region even when another process owns it. Between the nodes of a
    higher-order field the field may go slightly further: the check is on the
    nodal values, as the field summaries are.

    Parameters
    ----------
    context : FenicsxContext
        Context of the physics.
    variable : str
        Name of the solved field (e.g. ``temperature``).
    unit : str
        SI unit of the field.
    read : bool, optional
        Follow the fields of other physics and the properties too. Not for the second field of a
        physics with several (the pressure of a flow): the monitor of the first one does.
    """

    def __init__(
        self, context: FenicsxContext, variable: str, unit: str, *, read: bool = True
    ) -> None:
        """Store the inputs; the watched properties are chosen at the first observation."""
        self.context = context
        self.read = read
        self.variable = variable
        self.unit = unit
        self._watches: list[_Watch] | None = None
        self._signs = PropertySigns(context, variable) if read else None  # ADR 0090

    def _build(self, space: Any) -> list[_Watch]:
        """One watch per (material, property) tabulated in the field or valid in a range of it."""
        context = self.context
        watches: dict[tuple[str, str], _Watch] = {}
        for name in context.used_properties:
            for region in context.regions():
                material = context.model.material_of(region)
                if material is None or not material.has_property(name):
                    continue
                prop = material.get_property(name)
                if not watched(prop, self.variable):
                    continue
                key = (str(material.id), name)
                watch = watches.setdefault(key, _Watch(str(material.id), prop, [], []))
                watch.regions.append(str(region))
                watch.cells.append(context.cell_tags.find(context.region_tag(region)))
        if space.dofmap.index_map_bs != 1:  # a vector field: no table is in it
            return []
        for watch in watches.values():
            watch.dofs = _dofs_of(space, watch.cells)
        return list(watches.values())

    def _build_read(self) -> list[_Watch]:
        """One watch per (material, property) with a table or range in another physics' field."""
        import numpy as np

        from omphys.infrastructure.fenicsx.field_conditions import cells_between

        context, model = self.context, self.context.model
        found: list[_Watch] = []
        for field, source in context.fields.items():
            space = getattr(source, "function_space", None)
            if space is None or source.ufl_shape != ():
                continue  # a component or a vector: no table or range is in it
            unit = next(
                (
                    variable.si_unit
                    for solver in model.solvers_of(field)
                    for variable in model.physics_setup(solver).interface.variables
                    if str(variable.name) == field
                ),
                "",
            )
            if not unit:
                continue  # an imposed or exchanged field
            pairs = None
            if space.mesh is not context.mesh:
                pairs = cells_between(space.mesh, context.mesh, context.entity_maps)
                if pairs is None:
                    continue
            watches: dict[tuple[str, str], _Watch] = {}
            for name in context.used_properties:
                for region in context.regions():
                    material = model.material_of(region)
                    if material is None or not material.has_property(name):
                        continue
                    prop = material.get_property(name)
                    if not watched(prop, field):
                        continue
                    cells = context.cell_tags.find(context.region_tag(region))
                    if pairs is not None:
                        cells = pairs[0][np.isin(pairs[1], cells)]
                    watch = watches.setdefault(
                        (str(material.id), name),
                        _Watch(str(material.id), prop, [], [], field, unit, source),
                    )
                    watch.regions.append(str(region))
                    watch.cells.append(cells)
            for watch in watches.values():
                watch.dofs = _dofs_of(space, watch.cells)
            found.extend(watches.values())
        return found

    def observe(self, state: Any) -> None:
        """Widen the local ranges with the current values of the field (dolfinx function)."""
        if self._signs is not None:
            self._signs.observe(state)
        if self._watches is None:
            self._watches = self._build(state.function_space)
            if self.read:
                self._watches += self._build_read()
        if not self._watches:
            return
        state.x.scatter_forward()  # the ghost values of the regions' nodes
        for watch in self._watches:
            if watch.source is None:
                watch.widen(state.x.array)
            else:
                watch.source.x.scatter_forward()
                watch.widen(watch.source.x.array)

    def departures(self) -> list[Departure]:
        """Return the tables and validity ranges the field left, on all processes (collective).

        And the properties below the least value they may have (ADR 0090).
        """
        found: list[Departure] = []
        if self._signs is not None:
            found.extend(self._signs.departures())
        watches = self._watches or []
        if not watches:
            return found
        spans = _over_processes(self.context.mesh.comm, watches)
        for watch, (low, high) in zip(watches, spans, strict=True):
            if low > high:  # pragma: no cover - a region always has nodes somewhere
                continue
            variable, unit = watch.field or self.variable, watch.unit or self.unit
            left = departures(watch.prop, variable, unit, low, high)
            if watch.field:  # one per property: the table says more than its range
                left = left[:1]
            for kind, limits in left:
                found.append(
                    TableDeparture(
                        watch.material,
                        str(watch.prop.name),
                        tuple(watch.regions),
                        kind,
                        limits,
                        low,
                        high,
                        field=watch.field,
                        unit=watch.unit,
                    )
                )
        return found


@dataclass(slots=True)
class _CouplingWatch(_Range):
    """A table of a coupling and the field it is in."""

    coupling: str
    table: CouplingTable
    regions: tuple[str, ...]
    physics: str
    field: str
    unit: str
    u: Any


def _coupling_watch(
    model: SimulationModel,
    coupling: CouplingSetup,
    group: CoupledGroup,
    table: CouplingTable,
    regions: Sequence[Identifier],
) -> _CouplingWatch:
    """Find the field of a table and its degrees of freedom on the coupling's regions."""
    part = group[table.role]
    variable = model.physics_setup(part.label).interface.variables[0]
    space = part.u.function_space
    if space.dofmap.index_map_bs != 1:
        msg = (
            f"coupling {coupling.label}: the table {table.name} is in {variable.name}, "
            "which is not a scalar field"
        )
        raise SimulationError(msg)
    context = part.context
    cells = [context.cell_tags.find(context.region_tag(region)) for region in regions]
    return _CouplingWatch(
        str(coupling.label),
        table,
        tuple(str(region) for region in regions),
        part.label,
        str(variable.name),
        variable.si_symbol,
        part.u,
        dofs=_dofs_of(space, cells),
    )


class CouplingTableMonitor:
    """Follow the fields in which the couplings of a cluster have tables (ADR 0064).

    A coupling whose FEniCSx terms define ``tables`` (see
    :class:`~.coupling.FenicsxCoupling`) declares the tables its terms read. The range of
    each field is that of its nodal values over the coupling's regions, taken at every
    :meth:`observe`, as :class:`TableRangeMonitor` does for the tables of materials. The field
    may also be the result of an earlier step.

    Parameters
    ----------
    model : SimulationModel
        The model, for the regions of each coupling.
    couplings : sequence of (CouplingSetup, CoupledGroup)
        The couplings of the cluster, with the physics they bind.

    Raises
    ------
    SimulationError
        If a table is in a field that is not a scalar.
    """

    def __init__(
        self, model: SimulationModel, couplings: Sequence[tuple[CouplingSetup, CoupledGroup]]
    ) -> None:
        """Ask each coupling for its tables."""
        self._watches: list[_CouplingWatch] = []
        for coupling, group in couplings:
            declared = getattr(load_coupling(str(coupling.interface.name)), "tables", None)
            if declared is None:
                continue
            regions = model.coupling_regions(coupling)
            self._watches.extend(
                _coupling_watch(model, coupling, group, table, table.regions or regions)
                for table in declared(group, coupling)
            )

    def observe(self) -> None:
        """Widen the local ranges with the current values of the fields."""
        for watch in self._watches:
            watch.u.x.scatter_forward()
            watch.widen(watch.u.x.array)

    def departures(self) -> list[tuple[FieldSummary, TableDeparture]]:
        """Return the tables left, each with its field, on all processes (collective)."""
        if not self._watches:
            return []
        comm = self._watches[0].u.function_space.mesh.comm
        found = []
        spans = _over_processes(comm, self._watches)
        for watch, (low, high) in zip(self._watches, spans, strict=True):
            if low > high or not _outside(low, high, *watch.table.limits, watch.unit):
                continue
            left = TableDeparture(
                "",
                watch.table.name,
                watch.regions,
                OUTSIDE_VALID_FOR if watch.table.constant else EXTRAPOLATED,
                watch.table.limits,
                low,
                high,
                watch.coupling,
            )
            found.append((FieldSummary(watch.physics, watch.field, watch.unit, low, high), left))
        return found
