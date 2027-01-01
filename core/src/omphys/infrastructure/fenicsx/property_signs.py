"""Whether a property given by an expression falls below the least value it may have (ADR 0090).

A constant or a table below the ``minimum`` that a physics declares for a property is refused by
``omphys validate``; an expression is not, since what it gives depends on the solution. With a
conductivity that is linear in the temperature, Newton's method may then converge to another
solution, where the conductivity is negative, and nothing tells.

:class:`PropertySigns` evaluates those expressions in the solved fields, at the nodes of each
cell, for every state that the monitor of the tables sees
(:class:`~omphys.infrastructure.fenicsx.table_range.TableRangeMonitor`), and keeps the lowest
value and where and when it was. A steep field ripples from node to node in a run that is right,
so a property that reads a field is told where a whole cell is below its bound, or a node is far
below it (:func:`below`). The bound is that of the module that declares the property, so one that
may be negative (a Seebeck coefficient, a thermal expansion, a coefficient of ``pde``)
has none and is never looked at. Of an anisotropic property each principal value is looked at:
its tensor is positive definite if they are all positive. Nothing is compiled
(:mod:`~omphys.infrastructure.fenicsx.pointwise`), and nothing is evaluated in a model whose
properties are constants and tables.

dolfinx and numpy are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from omphys.application.ports.simulation import PropertyWarning, SimulationError
from omphys.domain.expressions import Dependence, Expression
from omphys.domain.materials import ExpressionModel, PrincipalModel
from omphys.domain.physics import ParameterSpec
from omphys.domain.shared import si_symbol
from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx.components import components_over
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.pointwise import NotReadError, PointValues, lattice

__all__ = ["MARGIN", "RIPPLE", "PropertyDeparture", "PropertySigns", "below"]

MARGIN = 1e-3
"""Part of the largest distance to the bound, over a region, that a value may be below it: the
round-off and the tolerance of the solver."""


RIPPLE = 0.5
"""Part of the largest distance that one node may be below the bound in a cell that is not below it
as a whole. Ahead of a front, a right run has nodes some 0.2 below; a wrong one, 0.9 (ADR 0090)."""


def below(lowest: float, whole: float, largest: float) -> bool:
    """Whether a property is below its bound, and not by round-off or by a ripple of its field.

    Parameters
    ----------
    lowest : float
        Its least value less the bound, over a region.
    whole : float
        The least, over the cells, of the largest value in each less the bound: it is negative
        if a whole cell is below. The same as ``lowest`` for a property that reads no field,
        which has no ripple.
    largest : float
        Its largest distance to the bound there, on either side.
    """
    return lowest < 0 and (whole < -MARGIN * largest or lowest < -RIPPLE * largest)


@dataclass(frozen=True, slots=True)
class PropertyDeparture:
    """A property that went below its bound; see :class:`PropertyWarning` for the fields."""

    material: str
    source: str
    property: str
    regions: tuple[str, ...]
    unit: str
    bound: float
    lowest: float
    point: tuple[tuple[str, float], ...]
    time: float | None
    since: float | None

    def warning(self, study: str, step: int, physics: str) -> PropertyWarning:
        """Label it with its study, step and physics."""
        return PropertyWarning(
            study,
            step,
            physics,
            self.material,
            self.property,
            self.regions,
            self.unit,
            self.bound,
            self.lowest,
            self.point,
            self.time,
            self.since,
            self.source,
        )


@dataclass(slots=True)
class _Part:
    """The cells of a region and the lowest value found in them."""

    region: str
    cells: Any
    lowest: float = 0.0  # less the bound, over every process
    place: tuple[int, int] | None = None  # cell and node, on the processes that have it
    time: float = 0.0
    since: float = 0.0
    found: bool = False


@dataclass(slots=True)
class _Value:
    """An expression that gives a property, and the regions where it does."""

    material: str
    source: str
    name: str
    spec: ParameterSpec
    bound: float
    expression: Expression
    parts: list[_Part] = field(default_factory=list)
    values: PointValues | None = None
    done: bool = False  # it reads only the coordinates: once is enough


class PropertySigns:
    """Follow the properties given by expressions that have a least value.

    Every method is collective. The values looked at are those at the nodes of a Lagrange
    element of the degree of the physics, in each cell on its own, so a property that jumps
    between two regions is read on each side.

    Parameters
    ----------
    context : FenicsxContext
        Context of the physics, whose forms are built before the first :meth:`observe`.
    variable : str
        Name of the field that :meth:`observe` is given.
    """

    def __init__(self, context: FenicsxContext, variable: str) -> None:
        """Store the inputs; what to follow is chosen at the first observation."""
        self._context = context
        self._variable = variable
        self._watched: list[_Value] | None = None
        self._own: Any = None

    def observe(self, state: Any = None) -> None:
        """Evaluate the properties with the present fields; ``state`` is the physics' own."""
        import numpy as np
        from mpi4py import MPI

        if self._watched is None:
            self._watched = self._readable(state)
        pending = [v for v in self._watched if not v.done]
        if not pending:
            return
        if self._own is not None:
            self._own.x.array[:] = state.x.array
        fresh: list[Any] = []
        for value in pending:
            assert value.values is not None
            for function in value.values.functions:
                if not any(function is other for other in fresh):
                    function.x.scatter_forward()
                    fresh.append(function)
        parts = [(v, part) for v in pending for part in v.parts]
        # The lowest value, that of a whole cell and, with a minus, the largest distance.
        ends = np.zeros((3, len(parts)))
        places: list[tuple[int, int] | None] = []
        for column, (value, part) in enumerate(parts):
            places.append(None)
            assert value.values is not None
            for cells, found in value.values(part.cells):
                above = np.where(np.isfinite(found), found - value.bound, np.inf)
                known = above[above < np.inf]
                if not len(known):
                    continue
                ends[2, column] = min(ends[2, column], -np.abs(known).max())
                if Dependence.FIELD in value.expression.depends_on():
                    highest = np.where(np.isfinite(found), above, -np.inf).max(axis=1)
                    ends[1, column] = min(ends[1, column], highest[np.isfinite(highest)].min())
                cell, node = divmod(int(np.argmin(above)), above.shape[1])
                if above[cell, node] < ends[0, column]:
                    ends[0, column] = above[cell, node]
                    places[-1] = int(cells[cell]), node
            if Dependence.FIELD not in value.expression.depends_on():
                ends[1, column] = ends[0, column]
        own = ends[0].copy()
        self._context.mesh.comm.Allreduce(MPI.IN_PLACE, ends, op=MPI.MIN)
        now = float(self._context.time.value)
        for (_, part), mine, place, (low, whole, size) in zip(
            parts, own, places, ends.T, strict=True
        ):
            if not below(low, whole, -size):
                continue
            if not part.found:
                part.found, part.since = True, now
            if low < part.lowest:
                part.lowest, part.time = float(low), now
                part.place = place if mine == low else None
        for value in pending:
            value.done = not value.expression.depends_on() - {Dependence.SPACE}

    def departures(self) -> list[PropertyDeparture]:
        """Return the properties that went below their bound, on all processes."""
        timed = isinstance(self._context.step, Transient)
        found = []
        for value in self._watched or []:
            left = [part for part in value.parts if part.found]
            if not left:
                continue
            worst = min(left, key=lambda part: part.lowest)
            found.append(
                PropertyDeparture(
                    value.material,
                    value.source,
                    value.name,
                    tuple(part.region for part in left),
                    si_symbol(value.spec.unit),
                    value.bound,
                    worst.lowest + value.bound,
                    self._position(value, worst.place),
                    worst.time if timed else None,
                    min(part.since for part in left) if timed else None,
                )
            )
        return found

    def _position(
        self, value: _Value, place: tuple[int, int] | None
    ) -> tuple[tuple[str, float], ...]:
        """Return the coordinates of a node of a cell, known to one process at least."""
        assert value.values is not None
        mesh = self._context.mesh
        own = None if place is None else [float(c) for c in value.values.position(*place)]
        at = next(x for x in mesh.comm.allgather(own) if x is not None)
        return tuple(zip(self._context.coordinates, at, strict=False))

    def _values(self) -> list[_Value]:
        """Return the expressions that give a property with a least value, by region."""
        context = self._context
        found: dict[Any, _Value] = {}

        def add(
            key: Any, names: tuple[str, str, str], spec: ParameterSpec, given: Any, region: Any
        ) -> None:
            assert spec.minimum is not None
            if key not in found:
                found[key] = _Value(*names, spec, spec.minimum.si_value, given)
            cells = context.region_cells(region)
            found[key].parts.append(_Part(str(region), cells[cells < self._cells()]))

        for name, spec in self._specs().items():
            replaced = {  # by the last source with a parameter of this name
                region: (number, source)
                for number, source in enumerate(context.setup.sources, start=1)
                if any(
                    str(p.name) == name
                    for p in context.setup.interface.source_type(source.type).parameters
                )
                for region in source.regions or context.regions()
            }
            for region in context.regions():
                if region in replaced:
                    number, source = replaced[region]
                    given = source.parameters.value(name)
                    if isinstance(given, Expression):
                        add((number, name), ("", str(source.type), name), spec, given, region)
                    continue
                material = context.model.material_of(region)
                if material is None or not material.has_property(name):
                    continue
                model = material.get_property(name).model
                several = isinstance(model, PrincipalModel)
                models: Sequence[Any] = (
                    model.values[: context.dimension] if several else (model,)  # type: ignore[union-attr]
                )
                for number, one in enumerate(models, start=1):
                    if isinstance(one, ExpressionModel):
                        names = (str(material.id), "", f"{name}[{number}]" if several else name)
                        add(names, names, spec, one.expression, region)
        return list(found.values())

    def _specs(self) -> dict[str, ParameterSpec]:
        """Return what is declared of the properties the forms read that have a least value.

        By the physics or, for one that it does not declare, by a coupling it takes part in; not
        if another physics declares it too, since that one is told of it.
        """
        context = self._context
        declared = {str(s.name): s for s in context.setup.interface.material_properties}
        others = {
            str(s.name) for p in context.model.physics for s in p.interface.material_properties
        }
        for coupling in context.model.couplings:
            for slot in coupling.slots:
                if slot.physics == context.setup.label:
                    for spec in slot.role.material_properties:
                        if str(spec.name) not in others:
                            declared.setdefault(str(spec.name), spec)
        return {
            name: declared[name]
            for name in context.used_properties
            if name in declared and declared[name].minimum is not None
        }

    def _cells(self) -> int:
        """Return how many cells this process owns."""
        mesh = self._context.mesh
        return int(mesh.topology.index_map(mesh.topology.dim).size_local)

    def _readable(self, state: Any) -> list[_Value]:
        """Return the expressions to follow; those that cannot be read here are left out."""
        from dolfinx import fem

        values = self._values()
        if not values:
            return []
        context = self._context
        mesh = context.mesh
        points = lattice(mesh, context.degree)
        fields: dict[str, Any] = {}
        if state is not None and any(v.expression.fields for v in values):
            # A copy: what observe is given may be another function each time.
            self._own = fem.Function(state.function_space)
            fields = components_over(
                context.fields, {self._variable: self._own}, context.coordinates
            )
        kept = []
        for value in values:
            try:
                expression = context.value(value.expression, fields)
                value.values = PointValues(expression, mesh, points, self._same_cells)
            except (SimulationError, NotReadError):  # it reads what only the forms have
                continue
            kept.append(value)
        return kept

    def _same_cells(self, other: Any) -> Any:
        """Return the cell of another mesh of the family that is each cell of this one."""
        import numpy as np

        from omphys.infrastructure.fenicsx.field_conditions import cells_between

        mesh = self._context.mesh
        pairs = cells_between(other, mesh, self._context.entity_maps)
        if pairs is None:
            return None
        cells = mesh.topology.index_map(mesh.topology.dim)
        found = np.full(cells.size_local + cells.num_ghosts, -1, dtype=np.int32)
        found[pairs[1]] = pairs[0]
        return found
