r"""Battery cells stepped with the heat equation (ADR 0065).

It implements :class:`~omphys.infrastructure.fenicsx.TimeWindowParticipant`. A window is a step
of the study's span. Each cell takes the volume mean of the temperature over its regions and
is solved from the start of the window to its end; the heat equation then takes the mean heat of
the window, in W, divided by the volume of the regions in the mesh. So the heat a cell gives is
the heat the equations receive, whatever the exchange:

- **explicit**: the temperature is that of the start of the window, solved once;
- **implicit**: the window is solved again until the temperature the cells were solved at is
  that of its end, to a tolerance. Every repetition starts from the state of the cells at the
  start of the window, as the march restores the fields.

Both are of first order in the window, as backward Euler is. The cells see each other only
through the temperature. They live on process 0 and their answers go to the others.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.cosimulation import CoSimulationInterface
from omphys.domain.model import SimulationModel
from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx import ExternalScalar, RegionExchange, WindowOutcome
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys_battery.domain import BatterySettings, Cell, CellEnd, CellSettings, CellState
from omphys_battery.infrastructure.electrochemistry import ElectrochemicalCell

COLUMNS = (
    "time [s]",
    "current [A]",
    "voltage [V]",
    "state_of_charge",
    "heat [W]",
    "mean_temperature [K]",
)
"""Columns of a table: the values at ``time``, but the heat, the mean of the window before."""


class _Member:
    """A cell of the model, its regions and its table."""

    def __init__(self, interface: CoSimulationInterface, settings: CellSettings) -> None:
        self.interface = interface
        self.settings = settings
        self.cell: Cell | None = None  # on process 0 only
        self.temperature = 0.0  # that the cell is solved at, in K
        self.last = CellState(0.0, 0.0, 0.0)
        self.given = 0.0  # J
        self.entry: dict[str, Any] = {}
        self.file: Path | None = None
        self._stream: Any = None

    def bind(self, context: FenicsxContext, state: Any) -> None:
        """Find the regions and the scalar of the cell, and the temperature it starts at."""
        scalar = context.external[str(self.interface.reads[0].name)]
        assert isinstance(scalar, ExternalScalar)
        self.scalar = scalar
        self.exchange = RegionExchange(context, self.interface.regions)
        self.temperature = self.exchange.mean(state)

    def describe(
        self, capacity: float, volume: float | None, solver: str, notes: list[str]
    ) -> None:
        """Collect the manifest entry and note the two volumes."""
        settings, current, found = self.settings, self.settings.current, self.exchange.volume
        self.entry = {
            "regions": [str(r) for r in self.interface.regions],
            "model": settings.model,
            "parameters": settings.parameters,
            "solver": solver,
            "current_A": (
                {
                    "time_s": list(current.times),
                    "value": list(current.values),
                    "interpolation": "previous" if current.stepwise else "linear",
                }
                if current.times
                else current.value
            ),
            "initial_soc": settings.initial_soc,
            "capacity_Ah": capacity,
            "volume_m3": found,
            **({} if volume is None else {"parameters_volume_m3": volume}),
        }
        if volume is not None:
            notes.append(
                f"battery cell {settings.name}: its regions have {found:.4g} m^3 in the "
                f"mesh, {found / volume:.3g} times the cell of {settings.parameters} "
                f"({volume:.4g} m^3); the heat in W is that of the whole cell in both"
            )

    def open(self, folder: Path, study: str, here: bool) -> None:
        """Create the table; ``here`` is true on process 0, which writes it."""
        self.file = folder / f"{study}_{self.interface.name}.csv"
        if here:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self._stream = self.file.open("w", encoding="utf-8", newline="")
            csv.writer(self._stream).writerow(COLUMNS)

    def record(self, time: float, current: float) -> None:
        """Write the state at ``time`` (s); it stays if the run stops later."""
        if self._stream is None:
            return
        last = self.last
        csv.writer(self._stream).writerow(
            [time, current, last.voltage, last.state_of_charge, last.heat, self.temperature]
        )
        self._stream.flush()

    def close(self) -> None:
        """Close the table and let go of the cell."""
        if self._stream is not None:
            self._stream.close()
        self._stream = self.cell = None

    def report(self) -> dict[str, Any]:
        """Return the cell, what it gave and its last state."""
        return {
            **self.entry,
            "heat_given_J": self.given,
            "final": {
                "voltage_V": self.last.voltage,
                "state_of_charge": self.last.state_of_charge,
                "heat_W": self.last.heat,
                "mean_temperature_K": self.temperature,
            },
            **({} if self.file is None else {"table": self.file.name}),
        }


class CellParticipant:
    """The cells of the co-simulated step of a model.

    Parameters
    ----------
    model : SimulationModel
        The model; its co-simulation is of type ``battery_cell``.
    create : callable, optional
        Makes a cell from its settings, on process 0; without it, an
        :class:`~omphys_battery.infrastructure.electrochemistry.ElectrochemicalCell`.
    """

    def __init__(
        self,
        model: SimulationModel,
        create: Callable[[CellSettings], Cell] | None = None,
    ) -> None:
        """Keep the settings: the cells are made when the step starts."""
        assert model.co_simulation is not None
        settings = model.co_simulation.settings
        assert isinstance(settings, BatterySettings)
        self._scheme = settings.exchange
        self.implicit = settings.exchange.implicit
        self._study = str(model.co_simulation.study)
        self._members = [
            _Member(interface, cell)
            for interface, cell in zip(model.co_simulation.interfaces, settings.cells, strict=True)
        ]
        self._create = create or ElectrochemicalCell
        self._window = 0
        self._solved = False  # whether the cells were solved for the next pass of the window
        self._passes = 0  # of the window
        self._reached: tuple[_Member, CellEnd] | None = None  # the limit met in this pass

    # ------------------------------------------------------------ protocol

    def start(
        self, contexts: Mapping[str, FenicsxContext], states: Mapping[str, Any], t0: float
    ) -> float:
        """Make each cell at the mean temperature of its regions and solve the first window.

        Raises
        ------
        SimulationError
            If the solver of the cells is missing or fails, or a limit of a cell is reached.
        """
        [context] = contexts.values()  # one physics (the core refuses more)
        [self._state] = states.values()
        assert isinstance(context.step, Transient)
        self._times = context.step.span.times
        for member in self._members:
            member.bind(context, self._state)

        def begin(member: _Member) -> tuple[CellState | CellEnd, float, float | None, str]:
            member.cell = cell = self._create(member.settings)
            found = cell.start(t0, member.temperature)
            return found, cell.capacity, cell.volume, cell.solver

        try:
            for member, answer in zip(self._members, self._each(begin), strict=True):
                found, capacity, volume, solver = answer
                member.describe(capacity, volume, solver, context.notes)
                if isinstance(found, CellEnd):
                    raise self._limit(member, found, t0)
                member.last = found
            for member in self._members:
                if context.output_dir is not None:
                    here = context.mesh.comm.rank == 0
                    member.open(Path(context.output_dir), self._study, here)
                member.record(t0, member.settings.current.at(t0))
            self._solve()
        except BaseException:
            self.close()  # the march closes only what has started
            raise
        return self._times[1] - self._times[0]

    def bind(self, residuals: Mapping[str, Any], fixed: Mapping[str, Sequence[Any]]) -> None:
        """Do nothing: a cell takes no flow."""

    def max_step(self, now: float) -> float:
        """Return what is left of the window, in s."""
        return self._times[self._window + 1] - now

    def before_step(self, now: float, dt: float) -> None:
        """Solve the cells once per pass, when the results of the window before are written."""
        if not self._solved:
            self._solve()

    def after_solve(self, now: float, dt: float) -> None:
        """Do nothing: only the end of a window counts."""

    def after_step(self, now: float, dt: float) -> WindowOutcome:
        """Take the mean temperatures at the end of a window; repeat it if they moved.

        Raises
        ------
        SimulationError
            If an implicit window does not settle, or a cell ends inside the one that did.
        """
        begin, end = self._times[self._window : self._window + 2]
        if now < end and not math.isclose(now, end, rel_tol=0.0, abs_tol=1e-9 * (end - begin)):
            return WindowOutcome.ACCEPT
        means = [member.exchange.mean(self._state) for member in self._members]
        self._passes += 1
        if self.implicit and not self._settled(means, begin):
            for member, mean in zip(self._members, means, strict=True):
                member.temperature = mean
            self._solved = False
            return WindowOutcome.REPEAT_WINDOW
        if self._reached is not None:
            raise self._limit(*self._reached, begin)
        self._each(lambda member: member.cell.keep() if member.cell else None)
        for member, mean in zip(self._members, means, strict=True):
            member.temperature = mean
            member.given += member.last.heat * (end - begin)
            member.record(end, member.settings.current.pieces(begin, end)[-1].last)
        self._window += 1
        self._solved, self._passes = False, 0
        if self._window == len(self._times) - 1:
            return WindowOutcome.FINISHED
        return WindowOutcome.ACCEPT

    def close(self) -> None:
        """Close the tables and let go of the cells."""
        for member in self._members:
            member.close()

    def report(self) -> Mapping[str, Any]:
        """Return the exchange and the cells, by name, for the manifest."""
        scheme = self._scheme
        return {
            **(
                {"tolerance_K": scheme.tolerance, "max_iterations": scheme.max_iterations}
                if scheme.implicit
                else {}
            ),
            "heat_given_J": math.fsum(member.given for member in self._members),
            "cells": {member.settings.name: member.report() for member in self._members},
            "files": [member.file for member in self._members if member.file is not None],
        }

    # ------------------------------------------------------------ the cells

    def _each(self, compute: Callable[[_Member], Any]) -> list[Any]:
        """Call ``compute`` for every cell on process 0; return the results everywhere."""
        return list(
            self._members[0].exchange.from_root(lambda: [compute(m) for m in self._members])
        )

    def _solve(self) -> None:
        """Solve the cells over the window and give their mean heat to the equations.

        A limit reached ends the run, unless the temperature may still move: then the heat
        until the limit stands for that of the window, and what the settled pass finds counts.
        """
        begin, end = self._times[self._window : self._window + 2]

        def advance(member: _Member) -> CellState | CellEnd:
            assert member.cell is not None
            return member.cell.advance(end, member.temperature)

        self._reached = None
        for member, found in zip(self._members, self._each(advance), strict=True):
            if isinstance(found, CellState):
                member.last = found
                continue
            if self._reached is None or found.elapsed < self._reached[1].elapsed:
                self._reached = member, found
            if found.state is not None:
                member.last = found.state
        if self._reached is not None and (not self.implicit or self._reached[1].state is None):
            raise self._limit(*self._reached, begin)
        for member in self._members:
            member.scalar.set(member.exchange.density(member.last.heat))
        self._solved = True

    def _settled(self, means: Sequence[float], begin: float) -> bool:
        """Whether the cells were solved at the temperatures the window ended with."""
        moved = [abs(t - m.temperature) for t, m in zip(means, self._members, strict=True)]
        if all(change <= self._scheme.tolerance for change in moved):
            return True
        if self._passes < self._scheme.max_iterations:
            return False
        worst = max(range(len(moved)), key=moved.__getitem__)
        msg = (
            f"the exchange with the battery cells did not settle in {self._passes} iterations of "
            f"the window from t = {begin:g} s: the temperature of cell "
            f"{self._members[worst].settings.name} still moves by {moved[worst]:.3g} K "
            f"(tolerance {self._scheme.tolerance:g} K). Shorten the step of the span"
        )
        raise SimulationError(msg)

    def _limit(self, member: _Member, found: CellEnd, begin: float) -> SimulationError:
        """Return the error of a limit reached after ``begin`` (s), which ends the run."""
        voltage = "" if found.state is None else f", with {found.state.voltage:.4g} V"
        kept = "" if member.file is None else f"; the results until t = {begin:g} s are kept"
        table = "" if member.file is None else f" (the cell's in {member.file.name})"
        return SimulationError(
            f"battery cell {member.interface.name} reached its {found.limit} at "
            f"t = {begin + found.elapsed:g} s{voltage}, before the end of the step "
            f"({self._times[-1]:g} s): the run stops there{kept}{table}. End the step earlier, or "
            "change the current or initial_soc"
        )
