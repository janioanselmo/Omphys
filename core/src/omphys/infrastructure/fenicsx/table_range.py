"""Whether a solved field left the tables and validity ranges of its materials (ADR 0024, §5).

Outside a table the backend holds the end values (``extrapolation: constant``),
and a property's ``valid_for`` range is advice from its source: neither stops
a run, but the run manifest says when the field went there.

:class:`TableRangeMonitor` follows the range of the solved field over the cells
of each material's regions, for every property the formulation asked for
(:attr:`FenicsxContext.used_properties`) that is tabulated in that field or has
a ``valid_for`` range in it. :func:`departures` compares a range with a
property; it is pure Python. dolfinx is imported inside the methods.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from omphys.domain.materials import Property, TabulatedModel, scalar_parts
from omphys.infrastructure.fenicsx.context import FenicsxContext

EXTRAPOLATED = "extrapolated"
"""Kind of departure: the field went past the first or last point of a table."""
OUTSIDE_VALID_FOR = "outside_valid_for"
"""Kind of departure: the field left the property's ``valid_for`` range."""
RELATIVE_TOLERANCE = 1e-9
"""Slack on the bounds, relative to their size: round-off at a prescribed end value is no
departure."""


def _outside(low: float, high: float, lower: float, upper: float) -> bool:
    """Whether ``[low, high]`` leaves ``[lower, upper]`` by more than the round-off slack."""
    slack = RELATIVE_TOLERANCE * max(abs(lower), abs(upper), upper - lower)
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
        when the field stays inside both.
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
        if _outside(low, high, lower, upper):
            found.append((OUTSIDE_VALID_FOR, (lower, upper)))
    return found


def watched(prop: Property, variable: str) -> bool:
    """Whether a property depends on, or is valid in a range of, the field ``variable``."""
    tabulated = any(
        isinstance(model, TabulatedModel) and str(model.variable) == variable
        for model in scalar_parts(prop.model)
    )
    return tabulated or any(str(r.variable) == variable for r in prop.valid_for)


@dataclass(frozen=True, slots=True)
class TableDeparture:
    """A material property whose table or validity range the solved field left.

    Parameters
    ----------
    material : str
        Material name.
    property : str
        Property name.
    regions : tuple of str
        Regions of the physics made of the material.
    kind : str
        :data:`EXTRAPOLATED` or :data:`OUTSIDE_VALID_FOR`.
    limits : tuple of float
        First and last table points, or the bounds of ``valid_for``, in SI.
    minimum, maximum : float
        Range of the field over ``regions``, in SI.
    """

    material: str
    property: str
    regions: tuple[str, ...]
    kind: str
    limits: tuple[float, float]
    minimum: float
    maximum: float


@dataclass(slots=True)
class _Watch:
    """A property of one material and the local degrees of freedom of its regions."""

    material: str
    prop: Property
    regions: list[str]
    cells: list[Any]
    dofs: Any = None
    low: float = float("inf")
    high: float = float("-inf")


class TableRangeMonitor:
    """Follow the range of a solved field over each material's regions, for its tables.

    The watched properties are fixed at the first :meth:`observe`, from those
    the formulation has asked for by then, so the monitor must be first
    observed after the forms are built. :meth:`observe` is local and cheap (a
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
    """

    def __init__(self, context: FenicsxContext, variable: str, unit: str) -> None:
        """Store the inputs; the watched properties are chosen at the first observation."""
        self.context = context
        self.variable = variable
        self.unit = unit
        self._watches: list[_Watch] | None = None

    def _build(self, space: Any) -> list[_Watch]:
        """One watch per (material, property) tabulated in the field or valid in a range of it."""
        import numpy as np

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
        cell_dofs = space.dofmap.list
        for watch in watches.values():
            cells = np.concatenate(watch.cells) if watch.cells else np.empty(0, np.int32)
            watch.dofs = np.unique(cell_dofs[cells].ravel())
        return list(watches.values())

    def observe(self, state: Any) -> None:
        """Widen the local ranges with the current values of the field (dolfinx function)."""
        if self._watches is None:
            self._watches = self._build(state.function_space)
        if not self._watches:
            return
        state.x.scatter_forward()  # the ghost values of the regions' nodes
        values = state.x.array
        for watch in self._watches:
            if watch.dofs.size:
                some = values[watch.dofs]
                watch.low = min(watch.low, float(some.min()))
                watch.high = max(watch.high, float(some.max()))

    def departures(self) -> list[TableDeparture]:
        """Return the tables and validity ranges the field left, on all processes (collective)."""
        import numpy as np
        from mpi4py import MPI

        watches = self._watches or []
        if not watches:
            return []
        comm = self.context.mesh.comm
        local = np.array([w.low for w in watches] + [-w.high for w in watches])
        reduced = np.empty_like(local)
        comm.Allreduce(local, reduced, op=MPI.MIN)
        count = len(watches)
        found: list[TableDeparture] = []
        for index, watch in enumerate(watches):
            low, high = float(reduced[index]), -float(reduced[count + index])
            if low > high:  # pragma: no cover - a region always has nodes somewhere
                continue
            for kind, limits in departures(watch.prop, self.variable, self.unit, low, high):
                found.append(
                    TableDeparture(
                        watch.material,
                        str(watch.prop.name),
                        tuple(watch.regions),
                        kind,
                        limits,
                        low,
                        high,
                    )
                )
        return found
