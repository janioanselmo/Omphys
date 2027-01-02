"""Whether a property given by an expression leaves the values it may have (ADR 0090).

A constant or a table below the ``minimum`` that a physics declares for a property, or above its
``maximum``, is refused by ``omphys validate``; an expression is not, since what it gives depends
on the solution. With a conductivity that is linear in the temperature, Newton's method may then
converge to another solution, where the conductivity is negative, and nothing tells.

:class:`PropertySigns` evaluates those expressions in the solved fields, at the nodes of each
cell, for every state that the monitor of the tables sees
(:class:`~omphys.infrastructure.fenicsx.table_range.TableRangeMonitor`), and keeps the lowest
value and where and when it was. A steep field ripples from node to node in a run that is right,
so a property that is below its bound is worked out again with the fields that it reads a little
higher and lower, and told only if it is still below (:data:`CELL_RIPPLE`,
:data:`NODE_RIPPLE`). The bound is that of the module that declares the property, so one that
may be negative (a Seebeck coefficient, a thermal expansion, a coefficient of ``pde``)
has none and is never looked at. Of an anisotropic property each principal value is looked at:
its tensor is positive definite if they are all positive. Nothing is compiled
(:mod:`~omphys.infrastructure.fenicsx.pointwise`), and nothing is evaluated in a model whose
properties are constants and tables.

The parameters of the boundary conditions and of the sources that have a bound (a film
coefficient, an emissivity, a rate constant) are looked at in the same way, those of a condition
at the nodes of its faces.

dolfinx and numpy are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from omphys.application.ports.simulation import PropertyWarning, SimulationError
from omphys.domain.expressions import Dependence, Expression
from omphys.domain.materials import ExpressionModel, PrincipalModel
from omphys.domain.physics import (
    BoundaryCondition,
    BoundaryConditionType,
    ParameterSpec,
    Source,
    SourceType,
)
from omphys.domain.shared import Identifier, si_symbol
from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx.components import components_over
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.pointwise import (
    NotReadError,
    PointValues,
    lattice,
    nodes_of_facets,
    span,
)

__all__ = ["CELL_RIPPLE", "MARGIN", "NODE_RIPPLE", "PropertyDeparture", "PropertySigns", "below"]

MARGIN = 1e-3
"""Part of the largest distance to the bound, over a region, that a value may be below it: the
round-off and the tolerance of the solver."""


CELL_RIPPLE = 0.1
"""Part of the range of a field by which a right run may have a whole cell beyond the values that
the field should have: up to 0.073 ahead of a front (ADR 0090)."""

NODE_RIPPLE = 0.42
"""The same for one node of a cell: up to 0.37 in a right run, and from 0.47 in a wrong one that
jumps from node to node (ADR 0090)."""


def below(lowest: float, largest: float) -> bool:
    """Whether a property is below its bound, and not by round-off.

    Parameters
    ----------
    lowest : float
        Its least value less the bound, over a region.
    largest : float
        Its largest distance to the bound there, on either side.
    """
    return lowest < 0 and lowest < -MARGIN * largest


def _has_bound(spec: ParameterSpec) -> bool:
    return spec.minimum is not None or spec.maximum is not None


def _bounded(declared: BoundaryConditionType | SourceType) -> list[ParameterSpec]:
    """Return the parameters of a type of condition or source that have a bound."""
    return [spec for spec in declared.parameters if _has_bound(spec)]


def _expression(item: BoundaryCondition | Source, spec: ParameterSpec) -> Expression | None:
    """Return the expression that gives a parameter; ``None`` for a constant or without one."""
    if str(spec.name) not in item.parameters:
        return None
    given = item.parameters.value(spec.name)
    return given if isinstance(given, Expression) else None


@dataclass(frozen=True, slots=True)
class PropertyDeparture:
    """A property that went past its bound; see :class:`PropertyWarning` for the fields."""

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
    condition: str = ""
    above: bool = False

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
            self.condition,
            self.above,
        )


@dataclass(slots=True)
class _Part:
    """The cells of a region, or those at a boundary, and the lowest value found in them."""

    region: str  # or boundary
    cells: Any
    nodes: Any = None  # of a boundary: by cell and node, whether the node is on its face
    lowest: float = 0.0  # distance to the bound, negative past it, over every process
    place: tuple[int, int] | None = None  # cell and node, on the processes that have it
    time: float = 0.0
    since: float = 0.0
    found: bool = False


@dataclass(slots=True)
class _Value:
    """An expression that gives a property, and the regions or boundaries where it does."""

    material: str
    source: str
    condition: str
    name: str
    spec: ParameterSpec
    bound: float
    above: bool  # the bound is the greatest value, not the least
    expression: Expression
    parts: list[_Part] = field(default_factory=list)
    values: PointValues | None = None
    done: bool = False  # it reads only the coordinates: once is enough

    def distances(
        self, part: _Part, moved: tuple[Any, Any] | None = None, *, whole: bool = False
    ) -> Iterator[tuple[Any, Any]]:
        """Yield some cells of a part and how far from the bound it is there, negative past it.

        At a boundary, not a number at the nodes that are not on it, unless the ``whole``
        cells are asked for.
        """
        import numpy as np

        assert self.values is not None
        start = 0
        for cells, found in self.values(part.cells, moved):
            distance = self.bound - found if self.above else found - self.bound
            if part.nodes is not None and not whole:
                on = part.nodes[start : start + len(cells)]
                distance = np.where(on, distance, np.nan)
            start += len(cells)
            yield cells, distance


class PropertySigns:
    """Follow the properties given by expressions that have a least or a greatest value.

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
        self._fields: list[Any] = []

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
        comm = self._context.mesh.comm
        parts = [(v, part) for v in pending for part in v.parts]
        ends = np.zeros((2, len(parts)))  # the lowest and, with a minus, the largest distance
        places: list[tuple[int, int] | None] = []
        for column, (value, part) in enumerate(parts):
            places.append(None)
            for cells, found in value.distances(part):
                above = np.where(np.isfinite(found), found, np.inf)
                known = above[above < np.inf]
                if not len(known):
                    continue
                ends[1, column] = min(ends[1, column], -np.abs(known).max())
                cell, node = divmod(int(np.argmin(above)), above.shape[1])
                if above[cell, node] < ends[0, column]:
                    ends[0, column] = above[cell, node]
                    places[-1] = int(cells[cell]), node
        own = ends[0].copy()
        comm.Allreduce(MPI.IN_PLACE, ends, op=MPI.MIN)
        now = float(self._context.time.value)
        for (value, part), mine, place, (low, size) in zip(
            parts, own, places, ends.T, strict=True
        ):
            if not below(low, -size) or self._is_ripple(value, part, -size):
                continue
            if not part.found:
                part.found, part.since = True, now
            if low < part.lowest:
                part.lowest, part.time = float(low), now
                part.place = place if mine == low else None
        for value in pending:
            value.done = not value.expression.depends_on() - {Dependence.SPACE}

    def _is_ripple(self, value: _Value, part: _Part, largest: float) -> bool:
        """Whether a ripple of the fields it reads may be all that puts a property below.

        At a boundary the whole cells are those next to it, since the ripples were measured
        over cells.
        """
        import numpy as np
        from mpi4py import MPI

        assert value.values is not None
        spans = [
            (function, span(function))
            for function in value.values.functions
            if any(function is other for other in self._fields)
        ]
        if not spans:
            return False
        for ripple, whole in ((CELL_RIPPLE, True), (NODE_RIPPLE, False)):
            tries = [(f, sign * ripple * size) for f, size in spans for sign in (1, -1)]
            lowest = np.zeros(1)
            groups = [value.distances(part, t, whole=whole) for t in (None, *tries)]
            for some in zip(*groups, strict=True):
                found = np.array([values for _, values in some])
                best = np.where(np.isfinite(found), found, -np.inf).max(axis=0)
                best[~np.isfinite(found[0])] = np.nan  # it has no value there
                seen = best[~np.isnan(best).all(axis=1)]
                if len(seen):
                    least = np.nanmax(seen, axis=1) if whole else np.nanmin(seen, axis=1)
                    lowest[0] = min(lowest[0], least.min())
            self._context.mesh.comm.Allreduce(MPI.IN_PLACE, lowest, op=MPI.MIN)
            if below(float(lowest[0]), largest):
                return False
        return True

    def departures(self) -> list[PropertyDeparture]:
        """Return the properties that went past their bound, on all processes."""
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
                    value.bound + (-worst.lowest if value.above else worst.lowest),
                    self._position(value, worst.place),
                    worst.time if timed else None,
                    min(part.since for part in left) if timed else None,
                    value.condition,
                    value.above,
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
        """Return the expressions that give a property with a bound, by region or boundary."""
        context = self._context
        found: dict[Any, _Value] = {}

        def add(
            key: Any,
            names: tuple[str, str, str, str],
            spec: ParameterSpec,
            given: Any,
            part: _Part,
        ) -> None:
            for bound in (spec.minimum, spec.maximum):
                if bound is None:
                    continue
                above = bound is spec.maximum
                if (key, above) not in found:
                    value = _Value(*names, spec, bound.si_value, above, given)
                    found[key, above] = value
                found[key, above].parts.append(replace(part))

        def inside(region: Any) -> _Part:
            cells = context.region_cells(region)
            return _Part(str(region), cells[cells < self._cells()])

        setup = context.setup
        specs = self._specs()
        for number, condition in enumerate(setup.boundary_conditions, start=1):
            kind = str(condition.type)
            for spec in _bounded(setup.interface.boundary_condition_type(condition.type)):
                if (law := _expression(condition, spec)) is None:
                    continue
                for boundary in condition.boundaries:
                    names = ("", "", kind, str(spec.name))
                    part = self._beside(boundary)
                    add(("condition", number, str(spec.name)), names, spec, law, part)
        for number, source in enumerate(setup.sources, start=1):
            for spec in _bounded(setup.interface.source_type(source.type)):
                name = str(spec.name)
                if name in specs or (law := _expression(source, spec)) is None:
                    continue  # in place of a property of the material: below
                for region in source.regions or context.regions():
                    names = ("", str(source.type), "", name)
                    add(("source", number, name), names, spec, law, inside(region))
        for name, spec in specs.items():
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
                        names = ("", str(source.type), "", name)
                        add(("source", number, name), names, spec, given, inside(region))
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
                        part_of = f"{name}[{number}]" if several else name
                        names = (str(material.id), "", "", part_of)
                        add(names, names, spec, one.expression, inside(region))
        return list(found.values())

    def _beside(self, boundary: Identifier) -> _Part:
        """Return the cells with a face on a boundary, once for each face, and its nodes."""
        faces = self._context.faces(boundary)
        on = nodes_of_facets(self._context.mesh, self._points())
        return _Part(str(boundary), faces[:, 0], on[faces[:, 1]])

    def _points(self) -> Any:
        """Return the points of each cell where the expressions are evaluated."""
        return lattice(self._context.mesh, self._context.degree)

    def _specs(self) -> dict[str, ParameterSpec]:
        """Return what is declared of the properties the forms read that have a bound.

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
            if name in declared and _has_bound(declared[name])
        }

    def _cells(self) -> int:
        """Return how many cells this process owns."""
        mesh = self._context.mesh
        return int(mesh.topology.index_map(mesh.topology.dim).size_local)

    def _readable(self, state: Any) -> list[_Value]:
        """Return the expressions to follow; those that cannot be read here are left out."""
        import ufl
        from dolfinx import fem
        from ufl.algorithms import extract_coefficients

        values = self._values()
        if not values:
            return []
        context = self._context
        mesh = context.mesh
        points = self._points()
        fields: dict[str, Any] = {}
        if state is not None and any(v.expression.fields for v in values):
            # A copy: what observe is given may be another function each time.
            self._own = fem.Function(state.function_space)
            fields = components_over(
                context.fields, {self._variable: self._own}, context.coordinates
            )
        self._fields = [
            function
            for value in {**context.fields, **fields}.values()
            for function in extract_coefficients(ufl.as_ufl(value))
        ]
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
