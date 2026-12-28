"""Global variables and events in a transient step (ADR 0043).

:class:`GlobalValues` holds the value of every global variable of the model during
a study, and one dolfinx constant per mesh and name that the forms, the rates of
the state variables (ADR 0042) and the region integrals read
(:attr:`FenicsxContext.global_fields`); :meth:`GlobalValues.set` updates them all.

:class:`EventRunner` follows the events of one physics in one transient step: it
gives the stepper the event instants inside the span (it lands on them, as on the
output instants) and, after the step that reaches an instant is accepted and the
state variables are advanced, evaluates each event's expression at its probe or
over its region and sets its global variable. The state variables then record their
coefficients again at that instant, so the next step's predictor and update use the
new value. dolfinx, ufl and numpy are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.domain.physics import Aggregate, Event, PhysicsSetup
from omphys.domain.shared import Quantity
from omphys.infrastructure.fenicsx.components import components_over
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.user_state import user_states

SAME_INSTANT = 1e-9
"""Relative tolerance (of the span's step) within which two instants are the same."""


@dataclass(slots=True)
class GlobalValues:
    """The global variables of a model during one study, in SI units.

    Parameters
    ----------
    values : dict of str to float
        Current value of each global variable.
    """

    values: dict[str, float] = field(default_factory=dict)
    _constants: dict[tuple[int, str], Any] = field(default_factory=dict)
    history: list[tuple[str, str, float, float]] = field(default_factory=list)
    """Every change: (event, variable, time in s, new value in SI)."""

    @classmethod
    def of(cls, model: SimulationModel) -> GlobalValues:
        """Start every global variable of the model at its initial value."""
        return cls({str(g.name): g.initial.si_value for g in model.global_variables})

    def fields_for(self, mesh: Any) -> dict[str, Any]:
        """One dolfinx constant per global variable on ``mesh``, by name (created once)."""
        from dolfinx import default_scalar_type, fem

        found = {}
        for name, value in self.values.items():
            key = (id(mesh), name)
            if key not in self._constants:
                self._constants[key] = fem.Constant(mesh, default_scalar_type(value))
            found[name] = self._constants[key]
        return found

    def set(self, name: str, value: float, event: str = "", time: float = 0.0) -> None:
        """Set a global variable and every constant that holds it."""
        self.values[name] = value
        for (_, held), constant in self._constants.items():
            if held == name:
                constant.value = value
        self.history.append((event, name, time, value))


class EventRunner:
    """The events of one physics in one transient step (see the module).

    Parameters
    ----------
    model : SimulationModel
        The model.
    setup : PhysicsSetup
        The physics.
    context : FenicsxContext
        Its context (mesh, fields, measures, time).
    values : GlobalValues
        The study's global variables.
    points : ProbePoints or None
        The physics' located probes, for events read at a probe.
    """

    def __init__(
        self,
        model: SimulationModel,
        setup: PhysicsSetup,
        context: FenicsxContext,
        values: GlobalValues,
        points: Any = None,
    ) -> None:
        self._model = model
        self._context = context
        self._values = values
        self._points = points
        self._events: list[Event] = model.events_of(setup.label)
        self._due: list[tuple[float, Event]] = []
        self._compiled: dict[str, Any] = {}

    def __bool__(self) -> bool:
        """Whether the physics has events."""
        return bool(self._events)

    def instants(self, first: float, last: float, step: float) -> list[float]:
        """Event instants in ``(first, last]``, sorted, those of several events merged (s)."""
        found: list[tuple[float, Event]] = []
        for event in self._events:
            found.extend((t, event) for t in event.when.within(first, last))
        found.sort(key=lambda item: item[0])
        self._due = found
        merged: list[float] = []
        for t, _ in found:
            if not merged or t - merged[-1] > SAME_INSTANT * step:
                merged.append(t)
        return merged

    def apply(self, at: float, u: Any, step: float, states: Sequence[Any] = ()) -> None:
        """Apply the events due at ``at`` (s), ``u`` the solution there.

        ``states`` are the state variables to record again at ``at`` afterwards.
        """
        due = [e for t, e in self._due if abs(t - at) <= SAME_INSTANT * max(step, abs(at))]
        if not due:
            return
        for event in due:
            value = self._evaluate(event, u)
            self._values.set(str(event.target), value, str(event.name), at)
        for variable in states:
            variable.advance(at, u)  # same instant: records the coefficients again

    def _evaluate(self, event: Event, u: Any) -> float:
        """Value of the event's expression at its probe or aggregated over its region."""
        import numpy as np
        from dolfinx import fem
        from mpi4py import MPI

        context = self._context
        own = str(context.setup.interface.variables[0].name)
        name = str(event.name)
        if name not in self._compiled:
            space = fem.functionspace(context.mesh, ("DG", context.degree))
            try:
                current = {v.name: v.function for v in user_states(context)}
                driver = fem.Function(u.function_space)
                base = {**context.fields, **context.state_fields, **current}
                solved = components_over(base, {own: driver}, context.coordinates)
                ufl_value = context.value(event.value, {**current, **solved})
            except SimulationError as error:
                raise SimulationError(f"event {name}: {error}", error.location) from error
            import ufl

            zero = context.constant(Quantity.dimensionless(0))
            nothing = zero * ufl.SpatialCoordinate(context.mesh)[0]
            expression = fem.Expression(ufl_value + nothing, space.element.interpolation_points)
            cells = None
            if event.region is not None:
                cells = context.cell_tags.find(context.region_tag(event.region))
            self._compiled[name] = (fem.Function(space), expression, cells, driver)
        target, expression, cells, driver = self._compiled[name]
        driver.x.array[:] = u.x.array
        driver.x.scatter_forward()
        comm = context.mesh.comm
        target.x.array[:] = 0.0
        if cells is None:
            target.interpolate(expression)
            target.x.scatter_forward()
            assert self._points is not None
            values = self._points.evaluate(target)
            row = next(
                i for i, (probe, _) in enumerate(self._points.rows) if probe == str(event.probe)
            )
            result = float(values[row][0])
            if np.isnan(result):
                msg = f"event {name}: probe {event.probe} is outside physics {event.physics}"
                raise SimulationError(msg)
            return result
        target.interpolate(expression, cells0=cells)
        dofs = np.unique(target.function_space.dofmap.list[cells].ravel())
        local = target.x.array[dofs]
        if event.aggregate is Aggregate.MAX:
            return float(comm.allreduce(float(local.max(initial=-np.inf)), op=MPI.MAX))
        if event.aggregate is Aggregate.MIN:
            return float(comm.allreduce(float(local.min(initial=np.inf)), op=MPI.MIN))
        assert event.region is not None
        dx = context.dx([event.region])
        one = context.constant(Quantity.dimensionless(1))
        total = comm.allreduce(fem.assemble_scalar(context.form(target * dx)), op=MPI.SUM)
        size = comm.allreduce(fem.assemble_scalar(context.form(one * dx)), op=MPI.SUM)
        return float(total / size)


def merge_instants(span: Sequence[float], extra: Sequence[float], step: float) -> list[float]:
    """Return the span's instants and the event instants inside it, sorted, merged."""
    merged = sorted({*span, *(t for t in extra if span[0] < t < span[-1])})
    result: list[float] = []
    for t in merged:
        if result and t - result[-1] <= SAME_INSTANT * step:
            if t in span:
                result[-1] = t  # keep the span's own instant
            continue
        result.append(t)
    return result


def event_rows(values: GlobalValues) -> list[Mapping[str, Any]]:
    """Return the changes of the global variables, for the run manifest."""
    return [
        {"event": event, "variable": name, "time_s": time, "value": value}
        for event, name, time, value in values.history
    ]
