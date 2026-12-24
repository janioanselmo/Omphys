"""Advance, write and carry the state variables of a physics in a transient step (ADR 0038).

A formulation that defines ``state_variables`` (see
:class:`~omphys.infrastructure.fenicsx.context.StateVariables`) returns fields
it accumulates from the solution (a thermal damage). :class:`StateVariableOutput`
does for them what the backend does for the solved field: it starts them from
the previous step of the study, advances them after every accepted step, writes
them at the output instants to ``<stem>_<name>`` and reports their range and,
if they define ``region_quantities``, those quantities at the end of the step
(a lesion volume). Used
by the single-physics path and by coupled clusters. dolfinx is imported lazily.
"""

from __future__ import annotations

from collections.abc import MutableMapping, Sequence
from contextlib import ExitStack
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from omphys.application.ports.simulation import FieldSummary, SimulationError
from omphys.domain.physics import PhysicsSetup
from omphys.domain.results import OutputFormat
from omphys.infrastructure.fenicsx.context import FenicsxContext, StateVariable
from omphys.infrastructure.fenicsx.derived import DerivedOutput
from omphys.infrastructure.fenicsx.output import FieldOutput

STATE_SEPARATOR = ":"
"""Between the physics label and the variable name in the solved states (not in a label)."""


def state_key(label: str, name: str) -> str:
    """Key of a state variable in the solved states: ``<label>:<name>``."""
    return f"{label}{STATE_SEPARATOR}{name}"


def is_state_key(key: str) -> bool:
    """Whether a key of the solved states is a state variable's (not a physics' solution)."""
    return STATE_SEPARATOR in key


def state_variables_of(
    formulation: Any, context: FenicsxContext, setup: PhysicsSetup, u: Any
) -> list[StateVariable]:
    """Return the state variables the formulation asks for and the user's (ADR 0038, 0042).

    The user state variables :func:`~omphys.infrastructure.fenicsx.user_state.prepare_user_states`
    built for the context come last, their rates compiled with ``u``; ``[]`` if none.
    """
    from omphys.infrastructure.fenicsx.user_state import bind_user_states

    method = getattr(formulation, "state_variables", None)
    variables: list[StateVariable] = [] if method is None else list(method(context, setup, u))
    variables.extend(bind_user_states(context, u))
    return variables


def refuse_state_variables(
    formulation: Any, context: FenicsxContext, setup: PhysicsSetup, u: Any, why: str
) -> None:
    """Raise if the formulation asks for state variables where they are not available.

    Raises
    ------
    SimulationError
        Naming the variables and ``why`` (e.g. "with inertia").
    """
    variables = state_variables_of(formulation, context, setup, u)
    if variables:
        names = ", ".join(v.name for v in variables)
        msg = f"state variables ({names}) are not available {why} yet (ADR 0038)"
        raise SimulationError(msg)


class StateVariableOutput:
    """Start, advance, write and keep the state variables of one physics in one transient step.

    Use it as a context manager on every MPI process (the writers are
    collective). With no variable it does nothing.

    Parameters
    ----------
    variables : sequence of StateVariable
        The formulation's variables for this step.
    label : str
        Label of the physics.
    output_dir : Path
        Results folder.
    stem : str
        Stem of the solved field's files; each variable goes to ``<stem>_<name>``.
    formats : tuple of OutputFormat
        The model's output formats.
    states : mutable mapping
        The solved states of the study: the variables start from their entry
        there, if an earlier step left one, and :meth:`keep` stores them.
    points : ProbePoints or None, optional
        Probe points of the physics: the user's variables (ADR 0042) are sampled
        there at the output instants, to ``<stem>_<name>_probes.csv``.
    series : callable or None, optional
        ``series(name, unit, regions, stem)`` returns the
        :class:`~omphys.infrastructure.fenicsx.region_series.RegionSeries` of a
        user's variable (its region aggregates at the output instants, ADR 0041),
        or ``None`` when none is asked for.
    """

    def __init__(
        self,
        variables: Sequence[StateVariable],
        label: str,
        output_dir: Path,
        stem: str,
        formats: tuple[OutputFormat, ...],
        states: MutableMapping[str, Any],
        points: Any = None,
        series: Any = None,
    ) -> None:
        self._variables = list(variables)
        self._points = points
        self._series_of = series
        self._samplers: list[Any] = []
        self._series: list[Any] = []
        self._label = label
        self._output_dir = output_dir
        self._stem = stem
        self._formats = formats
        self._states = states
        self._outputs: list[FieldOutput] = []
        self._stack = ExitStack()

    def __bool__(self) -> bool:
        """Whether there is any variable."""
        return bool(self._variables)

    def __enter__(self) -> Self:
        """Open one output per variable."""
        for variable in self._variables:
            function = variable.function
            function.name = variable.name
            self._outputs.append(
                self._stack.enter_context(
                    FieldOutput(
                        self._output_dir,
                        f"{self._stem}_{variable.name}",
                        function.function_space,
                        variable.name,
                        self._formats,
                    )
                )
            )
            self._samplers.append(None)
            self._series.append(None)
            if not getattr(variable, "user_defined", False):
                continue
            stem = f"{self._stem}_{variable.name}"
            if self._points is not None:
                from omphys.infrastructure.fenicsx.probes import ProbeOutput

                self._samplers[-1] = self._stack.enter_context(
                    ProbeOutput(self._output_dir, stem, self._points, variable.name, variable.unit)
                )
            if self._series_of is not None:
                found = self._series_of(
                    variable.name, variable.unit, getattr(variable, "regions", ()), stem
                )
                if found:
                    self._series[-1] = self._stack.enter_context(found)
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the outputs."""
        self._stack.close()

    def start(self, time: float, u: Any) -> None:
        """Copy the values of the previous step, if any, then start every variable at ``time``."""
        for variable in self._variables:
            previous = self._states.get(state_key(self._label, variable.name))
            if previous is not None:
                variable.function.interpolate(previous)
                variable.function.x.scatter_forward()
            variable.start(time, u)

    def advance(self, time: float, u: Any) -> None:
        """Advance every variable to ``time`` (s), ``u`` the solution there."""
        for variable in self._variables:
            variable.advance(time, u)

    def write(self, time: float) -> None:
        """Write every variable at ``time`` (s)."""
        for variable, output, sampler, series in zip(
            self._variables, self._outputs, self._samplers, self._series, strict=True
        ):
            output.write(variable.function, time)
            if sampler is not None:
                sampler.write(variable.function, time)
            if series is not None:
                series.write(time, variable.function)

    def keep(self, instant: float | None) -> DerivedOutput:
        """Store the variables in the states for the next step; return files, ranges, quantities.

        Parameters
        ----------
        instant : float or None
            Time of the values, in s (the end of the span).
        """
        from mpi4py import MPI

        result = DerivedOutput()
        for variable, output, sampler, series in zip(
            self._variables, self._outputs, self._samplers, self._series, strict=True
        ):
            finish = getattr(variable, "finish", None)
            if finish is not None:
                finish()
            function = variable.function
            self._states[state_key(self._label, variable.name)] = function
            result.files.extend(output.files)
            if sampler is not None:
                result.files.append(sampler.file)
            if series is not None:
                result.files.extend(series.files)
                result.quantities.extend(series.keep(instant))
            space = function.function_space
            owned = space.dofmap.index_map.size_local * space.dofmap.index_map_bs
            local = function.x.array[:owned]
            comm = space.mesh.comm
            low = comm.allreduce(float(local.min(initial=float("inf"))), op=MPI.MIN)
            high = comm.allreduce(float(local.max(initial=float("-inf"))), op=MPI.MAX)
            result.summaries.append(
                FieldSummary(self._label, variable.name, variable.unit, low, high, instant)
            )
            report = getattr(variable, "region_quantities", None)
            if report is not None:
                result.quantities.extend(
                    (q.name, q.region, q.unit, q.value, instant) for q in report()
                )
        return result

    def once(self, time: float) -> DerivedOutput:
        """Write and keep the values of a stationary step, solved at ``time`` (s) (ADR 0061)."""
        if not self:
            return DerivedOutput()
        with self:
            self.write(time)
            return self.keep(None)
