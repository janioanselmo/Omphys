r"""Co-simulation: the time march of a physics in windows shared with another program (ADR 0053).

A co-simulated transient step advances in **time windows**. At the end of each
one a :class:`TimeWindowParticipant` (published by a module, in the entry-point
group :data:`COSIMULATION_ENTRY_POINT_GROUP`) exchanges data with the other
program and says whether the window is accepted or must be solved again. This
module holds what the march needs for that and knows no coupling library:

- :class:`ExternalFunction`, a field the participant fills and the conditions read;
- :class:`ExternalScalar`, one number for the regions of an interface, which the sources
  read, and :class:`RegionExchange`, the volume of those regions and the means over them
  (ADR 0065);
- :class:`WindowMarch`, which bounds the steps by the windows, takes a checkpoint
  at the start of each one, restores it when the window is repeated, and lets the
  outputs see only the steps of accepted windows.

**External fields in time.** Between the start :math:`t_n` and the end
:math:`t_{n+1}` of a step the forms read

.. math::

    E(t) = (1 - w) E^n + w E^{n+1}, \qquad w = \frac{t - t_n}{t_{n+1} - t_n},

written with the context's time constant. The time scheme already evaluates the
data at both levels by replacing that constant (Crank-Nicolson's old load, the
consistent boundary flows), so it needs to know nothing about external fields:
:math:`w` is exactly 0 and 1 there. For the same reason a bilinear form that reads
one is refused like any other that depends on time.

dolfinx and ufl are imported inside the functions.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterable, Mapping, Sequence
from enum import Enum
from pathlib import Path
from typing import Any, Protocol

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.domain.physics import Finding
from omphys.domain.shared import Identifier
from omphys.domain.study import StepController, Transient
from omphys.infrastructure.fenicsx import progress
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.events import SAME_INSTANT, merge_instants
from omphys.infrastructure.fenicsx.nonlinear import restore, snapshot
from omphys.infrastructure.plugins.installed import entry_points

COSIMULATION_ENTRY_POINT_GROUP = "omphys.fenicsx.cosimulation"
"""Entry-point group of the participant factories, by co-simulation type."""


class WindowOutcome(Enum):
    """What the participant answers after a step.

    Attributes
    ----------
    ACCEPT
        Go on: inside a window, to its next step; at its end, to the next window.
    REPEAT_WINDOW
        Restore the start of the window and solve it again (only at its end, and
        only from an implicit participant).
    FINISHED
        The window is accepted and it was the last one: it ends with the span, or at the
        participant's :attr:`~StoppingParticipant.stop`.
    """

    ACCEPT = "accept"
    REPEAT_WINDOW = "repeat_window"
    FINISHED = "finished"


class TimeWindowParticipant(Protocol):
    """The other side of a co-simulation, as the time march sees it (ADR 0053, decision 2).

    Every method is called on all MPI processes; the lengths and outcomes returned
    must be the same on all of them. Times are in s, data in SI units.

    Attributes
    ----------
    implicit : bool
        Whether a window may be repeated; read after :meth:`start`. The march takes
        checkpoints and buffers the outputs only then.
    """

    implicit: bool

    def start(
        self, contexts: Mapping[str, FenicsxContext], states: Mapping[str, Any], t0: float
    ) -> float:
        """Prepare the exchange at ``t0`` and return the length of the first window.

        ``contexts`` and ``states`` (dolfinx functions, updated in place by the march)
        are by physics label. The external fields are in
        :attr:`FenicsxContext.external`; their values at ``t0`` are set here. Those of an
        interface of regions are :class:`ExternalScalar` objects, set to the same number on
        every process (see :class:`RegionExchange`).
        """
        ...

    def bind(self, residuals: Mapping[str, Any], fixed: Mapping[str, Sequence[Any]]) -> None:
        """Receive the residual and the fixed values of each physics, by label, once.

        Called before the first step, with the UFL residual of a step and the Dirichlet
        conditions of the solve. The residual's functions and constants are those of the
        last solve, so after a step it gives the consistent flow through a boundary (see
        :mod:`~omphys.infrastructure.fenicsx.reaction`): with the theta scheme, that of
        the instant ``now - (1 - theta) dt``. With inertia it is the balance of ``now``,
        inertia and damping included.
        """
        ...

    def max_step(self, now: float) -> float:
        """Return the longest step allowed from ``now``: what is left of the window.

        At the start of a window (but the first) that is the window's length.
        """
        ...

    def before_step(self, now: float, dt: float) -> None:
        """Fill the external fields with their values at ``now + dt``.

        Called before every solve: adaptive stepping tries steps, and halves of
        them, that it may then reject.
        """
        ...

    def after_solve(self, now: float, dt: float) -> None:
        """See a solve of ``dt`` that reached ``now``, before anything else is solved.

        A step may take two: the halves of the Crank-Nicolson start-up, or those of an
        adaptive step, whose first attempt, with the whole step, is thrown away. The
        solves of a step are the last ones that add up to it.
        """
        ...

    def after_step(self, now: float, dt: float) -> WindowOutcome:
        """Exchange data after a step of ``dt`` that reached ``now``.

        Called before the state variables advance, so the residual still is the one solved.
        """
        ...

    def close(self) -> None:
        """End the exchange: once, after the last step or after an error."""
        ...

    def report(self) -> Mapping[str, Any]:
        """Return the participant's entries of the run manifest (after :meth:`close`).

        Under ``files``, if there, the paths of the files it wrote: they are listed with
        those of the run.
        """
        ...


class StoppingParticipant(TimeWindowParticipant, Protocol):
    """A participant that may end the step before the end of its span (ADR 0065).

    A participant without :attr:`may_stop` is held to the end of the span.

    Attributes
    ----------
    may_stop : bool
        Whether it may; read after :meth:`start`. The length of a window is then asked again
        when the window is repeated.
    stop : float or None
        Instant (s) at which the step ends, or ``None`` while there is none. Read after
        :meth:`start` and after every :meth:`max_step` at the start of a window: either that
        window ends there, and is answered with :attr:`WindowOutcome.FINISHED`, or it is the
        start of the window itself, and the step ends with what was already accepted.
    """

    may_stop: bool
    stop: float | None


def load_participant(
    model: SimulationModel, group: str = COSIMULATION_ENTRY_POINT_GROUP
) -> TimeWindowParticipant:
    """Create the participant of the model's co-simulation.

    The entry point named as its ``type`` is a callable that takes the model.

    Raises
    ------
    SimulationError
        If no installed module provides the type.
    """
    assert model.co_simulation is not None
    kind = model.co_simulation.type
    found = {ep.name: ep for ep in entry_points(group=group)}
    if kind not in found:
        listed = ", ".join(sorted(found)) or "none"
        msg = f"no installed module provides the co-simulation type {kind!r}; installed: {listed}"
        raise SimulationError(msg)
    participant: TimeWindowParticipant = found[kind].load()(model)
    return participant


def participant_files(
    model: SimulationModel, folder: Path, group: str = COSIMULATION_ENTRY_POINT_GROUP
) -> list[Finding]:
    """Return what the files of the model's co-simulation say against it, without its library.

    A participant type may have a ``check_files(model, folder)`` that reads them (the
    configuration of preCICE); the findings have paths under ``co_simulation``. Nothing for a
    type without one, or that no installed module provides.
    """
    if model.co_simulation is None:
        return []
    found = {ep.name: ep for ep in entry_points(group=group)}
    if model.co_simulation.type not in found:
        return []
    check = getattr(found[model.co_simulation.type].load(), "check_files", None)
    return [] if check is None else list(check(model, folder))


class ExternalFunction:
    """An external field on a physics' mesh, between two time levels (see the module).

    Parameters
    ----------
    context : FenicsxContext
        Context of the physics that reads it.
    name : str
        Name in the expressions.

    Attributes
    ----------
    function : Any
        dolfinx function (Lagrange, the physics' degree) with the values at the new
        level: the participant sets its owned degrees of freedom on the interface.
    value : Any
        UFL expression the forms read.
    """

    def __init__(self, context: FenicsxContext, name: str) -> None:
        """Create the two levels, both zero."""
        from dolfinx import default_scalar_type, fem

        space = context.function_space(("Lagrange", context.degree))
        self.name = name
        self.function = fem.Function(space, name=name)
        self.old = fem.Function(space, name=f"{name}_old")
        self._start = fem.Constant(context.mesh, default_scalar_type(0.0))
        self._end = fem.Constant(context.mesh, default_scalar_type(1.0))
        weight = (context.time - self._start) / (self._end - self._start)
        self.value = (1 - weight) * self.old + weight * self.function

    def between(self, start: float, end: float) -> None:
        """Set the instants (s) of the two levels."""
        self._start.value = start
        self._end.value = end

    def level(self) -> Any:
        """Return a copy of the values at the new level."""
        return self.function.x.array.copy()

    def set_old(self, values: Any) -> None:
        """Set the old level to values :meth:`level` returned."""
        self.old.x.array[:] = values

    def sync(self) -> None:
        """Send the owned values of the new level to the other processes."""
        self.function.x.scatter_forward()


class ExternalScalar:
    """One number given to the regions of an interface, between two time levels (ADR 0065).

    The same in space, so it is a constant of the forms and not a function: nothing is
    owned by a process, and a run does not depend on their number as long as the
    participant sets the same value on all of them (:meth:`RegionExchange.from_root`).
    In time it is read as :class:`ExternalFunction` is.

    Parameters
    ----------
    context : FenicsxContext
        Context of the physics that reads it.
    name : str
        Name in the expressions.

    Attributes
    ----------
    value : Any
        UFL expression the forms read.
    """

    def __init__(self, context: FenicsxContext, name: str) -> None:
        """Create the two levels, both zero."""
        from dolfinx import default_scalar_type, fem

        self.name = name
        self._new = fem.Constant(context.mesh, default_scalar_type(0.0))
        self._old = fem.Constant(context.mesh, default_scalar_type(0.0))
        self._start = fem.Constant(context.mesh, default_scalar_type(0.0))
        self._end = fem.Constant(context.mesh, default_scalar_type(1.0))
        weight = (context.time - self._start) / (self._end - self._start)
        self.value = (1 - weight) * self._old + weight * self._new

    def set(self, value: float) -> None:
        """Set the value at the new level, in the SI unit of the field."""
        self._new.value = value

    def between(self, start: float, end: float) -> None:
        """Set the instants (s) of the two levels."""
        self._start.value = start
        self._end.value = end

    def level(self) -> float:
        """Return the value at the new level."""
        return float(self._new.value)

    def set_old(self, values: float) -> None:
        """Set the old level to a value :meth:`level` returned."""
        self._old.value = values

    def sync(self) -> None:
        """Do nothing: every process holds the value."""


class RegionExchange:
    """The regions of an interface as a program without space sees them (ADR 0065).

    It gives the mean of a field over the regions and turns a total into the uniform
    density that adds up to it. Both use the measure of the physics' forms
    (:meth:`FenicsxContext.dx`, with the weight ``2 pi r`` on axisymmetric models), so
    the integral of the density over the mesh is the total given: exactly on straight
    cells, and to the error of the quadrature on curved ones.

    Parameters
    ----------
    context : FenicsxContext
        Context of the physics of the interface.
    regions : iterable of Identifier
        The regions of the interface.

    Attributes
    ----------
    volume : float
        Measure of the regions in the mesh, in :attr:`unit`.
    unit : str
        SI unit of ``volume``: ``m^3`` in 3D and on axisymmetric models, ``m^2`` in 2D
        (per metre of depth, as every total there) and ``m`` in 1D (per square metre).
    """

    def __init__(self, context: FenicsxContext, regions: Iterable[Identifier]) -> None:
        """Measure the regions."""
        from dolfinx import default_scalar_type, fem

        self._context = context
        self._dx = context.dx(tuple(regions))
        self._forms: dict[int, tuple[Any, Any]] = {}
        self.unit = context.volume_measure_unit
        one = fem.Constant(context.mesh, default_scalar_type(1.0))
        self.volume = self._total(context.form(one * self._dx))
        if not self.volume > 0.0:
            msg = "the regions of a co-simulation interface have no cells in the mesh"
            raise SimulationError(msg)

    def _total(self, form: Any) -> float:
        """Assemble a scalar over all processes."""
        from dolfinx import fem
        from mpi4py import MPI

        return float(self._context.mesh.comm.allreduce(fem.assemble_scalar(form), op=MPI.SUM))

    def integral(self, function: Any) -> float:
        """Return the integral of a scalar function over the regions (its SI unit times ``unit``).

        The same on every process; the ghost values of the function are updated first.
        """
        function.x.scatter_forward()
        kept = self._forms.get(id(function))
        if kept is None or kept[0] is not function:  # the function is kept: its id is its own
            kept = (function, self._context.form(function * self._dx))
            self._forms[id(function)] = kept
        return self._total(kept[1])

    def mean(self, function: Any) -> float:
        """Return the volume mean of a scalar function over the regions, in its SI unit."""
        return self.integral(function) / self.volume

    def density(self, total: float) -> float:
        """Return the uniform density whose integral over the regions is ``total``.

        E.g. a heat in W (W/m in 2D) gives a power density in W/m^3.
        """
        return total / self.volume

    def from_root(self, compute: Callable[[], Any]) -> Any:
        """Call ``compute`` on process 0 only and return its result on every process.

        For a program that runs once per model (ADR 0065, decision 6): the result must be
        picklable.

        Raises
        ------
        SimulationError
            On every process, if ``compute`` fails: the others would wait for ever.
        """
        comm = self._context.mesh.comm
        result, failure, cause = None, "", None
        if comm.rank == 0:
            try:
                result = compute()
            except Exception as error:  # noqa: BLE001 (raised again below, on every process)
                failure, cause = str(error) or type(error).__name__, error
        failure = comm.bcast(failure, root=0)
        if failure:
            raise SimulationError(failure) from cause
        return comm.bcast(result, root=0)


def external_functions(model: SimulationModel, context: FenicsxContext) -> None:
    """Create the external fields a physics reads, in ``context.external``.

    A field on the boundaries of an interface; one number for an interface of regions.
    """
    assert model.co_simulation is not None
    for interface in model.co_simulation.interfaces:
        if interface.physics == context.setup.label:
            for external in interface.reads:
                name = str(external.name)
                context.external[name] = (
                    ExternalScalar(context, name)
                    if interface.on_regions
                    else ExternalFunction(context, name)
                )


@dataclasses.dataclass(slots=True)
class _Pending:
    """A solved step whose outputs wait for its window to be accepted."""

    time: float
    dt: float
    index: int
    saved: Any


class WindowMarch:
    """March one physics window by window; :func:`~.transient.integrate` drives it.

    Parameters
    ----------
    participant : TimeWindowParticipant
        The other side.
    context : FenicsxContext
        Context of the physics, with its external fields.
    watch : callable, optional
        Called with ``(time, state)`` for every step of an accepted window. Unlike the
        march's ``observe``, which advances the state variables and is called as soon
        as a step is solved, it never sees a window that is then repeated.
    variables : sequence, optional
        The state variables that ``observe`` advances. With an implicit participant
        each must have ``snapshot()`` and ``restore(saved)``.
    """

    def __init__(
        self,
        participant: TimeWindowParticipant,
        context: FenicsxContext,
        watch: Callable[[float, Any], None] | None = None,
        variables: Sequence[Any] = (),
    ) -> None:
        self.participant = participant
        self.notes: list[str] = []
        self._external: list[ExternalFunction | ExternalScalar] = list(context.external.values())
        self._context = context
        self._watch = watch
        self._variables = list(variables)
        self._windows: list[int] = []  # solves of each accepted window
        self._repeated: dict[str, int] = {}
        self._solves = 1
        self._pending: list[_Pending] = []
        self._outputs = 0
        self._taken = 0
        self._begun = False
        self._controller: StepController | None = None
        self._written: float | None = None  # last instant given to ``write``
        self.finished = False
        """Whether the step has ended; the march goes no further."""
        self.end = 0.0
        """Instant (s) of the last accepted step."""

    # ------------------------------------------------------------ set-up

    def start(self, state: Any, t0: float) -> None:
        """Start the participant with the initial ``state`` at ``t0`` (s).

        Raises
        ------
        SimulationError
            If it is implicit and a state variable cannot be restored.
        """
        label = str(self._context.setup.label)
        for external in self._external:  # both levels read the values of t0 until a step
            external.between(t0 - 1.0, t0)
        self._length: float | None = float(
            self.participant.start({label: self._context}, {label: state}, t0)
        )
        self._may_stop = bool(getattr(self.participant, "may_stop", False))
        self.end = t0
        if self.participant.implicit:
            for variable in self._variables:
                if not hasattr(variable, "snapshot") or not hasattr(variable, "restore"):
                    msg = (
                        f"state variable {variable.name} cannot be restored at the start of a "
                        "time window; use an explicit coupling scheme"
                    )
                    raise SimulationError(msg)
        self._sync()
        self._accepted = (t0, self._levels())
        self._last = self._accepted

    def attach(
        self,
        stepper: Any,
        state: Any,
        step: Transient,
        write: Callable[[float, Any], None] | None,
        observe: Callable[[float, Any], None] | None,
        instants: Sequence[float],
        fixed_step: float | None,
        counters: Sequence[tuple[Any, Mapping[str, str | None]]],
        motion: Any = None,
    ) -> Any:
        """Take what the march works on; return the stepper it must use.

        Parameters
        ----------
        stepper, state, step, write, observe, instants
            As in :func:`~omphys.infrastructure.fenicsx.transient.integrate`.
        fixed_step : float or None
            Step (s) the stepper is always given, for a quasi-static physics.
        counters : sequence
            ``(object, {attribute: name})`` of the counts of work done, put back when a
            window is repeated; what is taken off adds up under ``name`` in the report.
        motion : optional
            For a physics with inertia, what the march carries besides ``state``, with the
            ``snapshot`` and ``restore`` of a state variable.
        """
        times = step.span.times
        self._times = times
        self._interval = step.span.step.si_value
        self._tolerance = SAME_INSTANT * self._interval
        self._targets = merge_instants(times, instants, self._interval)
        self._every = step.output_every
        self._adaptive = step.adaptive is not None and fixed_step is None
        self._state = state
        self._write = write
        self._observe = observe
        self._counters = list(counters)
        if motion is not None:
            self._variables.append(motion)
        if self._watch is not None:
            self._watch(times[0], state)
        label = str(self._context.setup.label)
        residual = stepper.residual if motion is None else stepper.balance
        self.participant.bind({label: residual}, {label: stepper.bcs})
        return _ReadingSteps(self, stepper, fixed_step)  # not kept: it refers to the march

    def __enter__(self) -> WindowMarch:
        """Enter the march of the step."""
        return self

    def __exit__(self, *_: object) -> None:
        """Close the participant and let go of what the march worked on.

        Only the notes and the report remain.

        The callbacks may refer to the march. In that cycle the Newton problem would wait
        for the garbage collector, which runs at different moments on different processes;
        its destruction is collective, so a parallel run would hang.
        """
        self.participant.close()
        self._write = self._observe = self._watch = None
        self._state = self._controller = None
        self._counters = []
        self._variables = []
        self._pending.clear()

    def follow(self, controller: StepController) -> None:
        """Keep the adaptive controller in the checkpoints."""
        self._controller = controller

    # ------------------------------------------------------------ marching

    def march(self, stepper: Any, theta: float | None = None, startup: int = 0) -> None:
        """March the span with fixed steps, cut at the ends of the windows.

        ``stepper`` is the one :meth:`attach` returned. ``startup`` steps are taken as
        two backward Euler halves (Crank-Nicolson). ``theta`` is ``None`` with inertia.
        """
        now = self._times[0]
        while not self.finished:
            new = self.bound(now)
            if new is None:
                break
            dt = new - now
            if self._taken < startup:
                stepper.advance(now + dt / 2, dt / 2, 1.0)
                stepper.advance(new, dt / 2, 1.0)
            else:
                stepper.advance(new, dt, theta)
            now = self.accept(new, dt)

    def bound(self, now: float) -> float | None:
        """Return the instant (s) the next step from ``now`` may not pass; ``None`` for no step.

        The next output or event instant, the end of the window, or the longest step
        the participant allows. At the start of a window the checkpoint is taken. If the
        participant stops right there, the step has ended and there is no next one.
        """
        if not self._begun:
            self._begin(now)
            if self.finished:
                return None
            longest = self._end
        else:
            longest = min(self._end, self._snap(now + float(self.participant.max_step(now))))
        if not longest > now:
            msg = f"the co-simulation allows no step from t = {now:g} s"
            raise SimulationError(msg)
        target = next(t for t in self._targets if t > now)
        return min(target, longest)

    def accept(self, new: float, dt: float) -> float:
        """Take a solved step of ``dt`` that reached ``new``; return where the march is now.

        That is ``new``, or the start of the window when it must be solved again.
        """
        self._taken += 1
        self._accepted = (new, self._levels())
        implicit = self.participant.implicit
        outcome = self.participant.after_step(new, dt)
        at_end = new >= self._end
        if outcome is WindowOutcome.REPEAT_WINDOW:
            if not implicit or not at_end:
                msg = f"the co-simulation asked to repeat a window at t = {new:g} s, " + (
                    "inside it" if implicit else "but its coupling is explicit"
                )
                raise SimulationError(msg)
            return self._repeat()
        if self._observe is not None:
            self._observe(new, self._state)
        self._pending.append(_Pending(new, dt, self._taken, self._capture() if implicit else None))
        self.end = new
        self.finished = outcome is WindowOutcome.FINISHED
        if self.finished != (new >= self._times[-1] or (at_end and self._stop() is not None)):
            msg = (
                f"the co-simulation {'ended' if self.finished else 'goes on'} at t = {new:g} s, "
                f"but the span of the step ends at {self._times[-1]:g} s; give both the same end"
            )
            raise SimulationError(msg)
        if at_end or not implicit:
            self._release()
        if at_end:
            self._windows.append(self._solves)
            self._solves = 1
            self._begun = False
        return new

    def _begin(self, now: float) -> None:
        """Start a window at ``now``: its end and, if it may be repeated, the checkpoint."""
        length, self._length = self._length, None  # that of the first window came from start
        if length is None:
            length = float(self.participant.max_step(now))
        stop = self._stop()
        if stop is not None and stop - now <= self._tolerance:
            self.finished = True
            if self._write is not None and self._written != now:  # not an instant of output_every
                self._write(now, self._state)
            return
        end = self._snap(now + length)
        if not end > now or end > self._times[-1]:
            msg = (
                f"the co-simulation window from t = {now:g} s has a length of {length:g} s, "
                f"which does not fit in the span of the step (it ends at {self._times[-1]:g} s)"
            )
            raise SimulationError(msg)
        shorter = self._interval > (end - now) + self._tolerance
        if shorter and not self._adaptive and stop is None:  # a window cut by a stop is no choice
            note = (
                f"co-simulation: the step of the span ({self._interval:g} s) is longer than the "
                "time window; steps are cut at the ends of the windows"
            )
            if note not in self.notes:
                self.notes.append(note)
        self._begun = True
        self._end = end
        self._start = now
        if self.participant.implicit:
            controller = self._controller
            self._checkpoint = (
                self._capture(),
                self._accepted,
                self._taken,
                self._counts(),
                None
                if controller is None
                else (controller.step, dataclasses.replace(controller.statistics)),
            )

    def _repeat(self) -> float:
        """Go back to the checkpoint; the outputs of the window are dropped."""
        saved, self._accepted, self._taken, counts, adaptive = self._checkpoint
        self._put_back(saved)
        self._pending.clear()
        self._solves += 1
        for (target, names), saved_counts in zip(self._counters, counts, strict=True):
            for name, before in saved_counts.items():
                if (key := names[name]) is not None:
                    undone = getattr(target, name) - before
                    self._repeated[key] = self._repeated.get(key, 0) + undone
                setattr(target, name, before)
        if adaptive is not None:
            assert self._controller is not None
            self._controller.step = adaptive[0]
            self._controller.statistics = dataclasses.replace(adaptive[1])
        if self._may_stop:  # the window may have another length now
            self._begun = False
        return self._start

    def _stop(self) -> float | None:
        """Return the instant (s) at which the participant ends the step early, if any."""
        if not self._may_stop:
            return None
        stop: float | None = self.participant.stop  # type: ignore[attr-defined]
        return stop

    def may_end_at(self, instant: float) -> bool:
        """Whether an instant just solved may be the last one, before the end of the span.

        Any instant of the span, since the participant may stop when it is asked for the next
        window, and the end of a window it has cut.
        """
        if not self._may_stop:
            return False
        return instant in self._times or (self._stop() is not None and instant == self._end)

    def _release(self) -> None:
        """Give the accepted steps to the outputs, in order."""
        last = len(self._times) - 1
        final = self._pending[-1].saved
        for record in self._pending:
            if record.saved is not None and record.saved is not final:
                self._put_back(record.saved)
            output = record.time in self._times
            self._outputs += output
            if self._adaptive:
                progress.time_step(record.index, None, record.time, record.dt, self._times[-1])
            elif output:
                progress.time_step(self._outputs, last, record.time, record.dt, self._times[-1])
            if self._watch is not None:
                self._watch(record.time, self._state)
            due = output and (self._outputs % self._every == 0 or self._outputs == last)
            if self.finished and record is self._pending[-1]:  # an early stop is written too
                due = True
            if self._write is not None and due:
                self._write(record.time, self._state)
                self._written = record.time
            if record.saved is not None and record.saved is not final:
                self._put_back(final)
        self._pending.clear()

    # ------------------------------------------------------------ state

    def _snap(self, instant: float) -> float:
        """Return the target or window end ``instant`` rounds to, or ``instant`` itself."""
        near = [*self._targets, *([self._end] if self._begun else [])]
        return next((t for t in near if abs(t - instant) <= self._tolerance), instant)

    def _capture(self) -> Any:
        return snapshot(self._state), [v.snapshot() for v in self._variables]

    def _put_back(self, saved: Any) -> None:
        fields, variables = saved
        restore(self._state, fields)
        for variable, values in zip(self._variables, variables, strict=True):
            variable.restore(values)

    def _counts(self) -> list[dict[str, int]]:
        return [
            {name: getattr(target, name) for name in names} for target, names in self._counters
        ]

    def _levels(self) -> list[Any]:
        return [e.level() for e in self._external]

    def _sync(self) -> None:
        for external in self._external:
            external.sync()

    def read(self, new: float, dt: float) -> None:
        """Set both levels of the external fields for a solve of ``dt`` that ends at ``new``.

        The old level is the values already read for that instant: those of the last
        accepted step or, for the second half of a step, those of the first.
        """
        start = new - dt
        _, values = min((self._accepted, self._last), key=lambda level: abs(level[0] - start))
        for external, old in zip(self._external, values, strict=True):
            external.set_old(old)
            external.between(start, new)
        self.participant.before_step(start, dt)
        self._sync()
        self._last = (new, self._levels())

    def report(self) -> dict[str, Any]:
        """Return the manifest entry: windows, coupling iterations and the participant's own."""
        solves = sum(self._windows)
        early = self.finished and self.end < self._times[-1]
        return {
            "implicit": self.participant.implicit,
            "windows": len(self._windows),
            "iterations": solves,
            "iterations_mean": round(solves / len(self._windows), 3) if self._windows else 0.0,
            "iterations_max": max(self._windows, default=0),
            **self._repeated,
            **({"stopped_at_s": self.end} if early else {}),
            **self.participant.report(),
        }


class _ReadingSteps:
    """A stepper that reads the external fields before each solve."""

    def __init__(self, march: WindowMarch, stepper: Any, fixed_step: float | None) -> None:
        self._march = march
        self._stepper = stepper
        self._fixed_step = fixed_step

    def __getattr__(self, name: str) -> Any:
        """Read the wrapped stepper's attributes (``newton``, ``residual``, ...)."""
        return getattr(self._stepper, name)

    def advance(self, new_time: float, dt: float, theta: float | None = None) -> Any:
        """Read the external fields, solve the step and show it to the participant."""
        self._march.read(new_time, dt)
        if self._fixed_step is not None:
            solved = self._stepper.advance(new_time, self._fixed_step)
        elif theta is None:
            solved = self._stepper.advance(new_time, dt)
        else:
            solved = self._stepper.advance(new_time, dt, theta)
        self._march.participant.after_solve(new_time, dt)
        return solved
