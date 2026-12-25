r"""A battery cell stepped with the heat equation (ADR 0065).

It implements :class:`~omphys.infrastructure.fenicsx.TimeWindowParticipant` with an explicit
exchange. A window is a step of the study's span. At its start the cell takes the volume
mean of the temperature over its regions and is solved to its end; the heat equation then
takes the mean heat of the window, in W, divided by the volume of the regions in the mesh.
So the heat the cell gives is the heat the equations receive, and the error is of first
order in the window.

The cell lives on process 0 and its answers go to the others.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx import ExternalScalar, RegionExchange, WindowOutcome
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys_battery.domain import Cell, CellEnd, CellSettings, CellState
from omphys_battery.infrastructure.electrochemistry import ElectrochemicalCell

COLUMNS = (
    "time [s]",
    "current [A]",
    "voltage [V]",
    "state_of_charge",
    "heat [W]",
    "mean_temperature [K]",
)
"""Columns of the table: the values at ``time``, but the heat, the mean of the window before."""


class CellParticipant:
    """The cell of the co-simulated step of a model.

    Parameters
    ----------
    model : SimulationModel
        The model; its co-simulation is of type ``battery_cell``.
    create : callable, optional
        Makes the cell from its settings, on process 0; without it, an
        :class:`~omphys_battery.infrastructure.electrochemistry.ElectrochemicalCell`.
    """

    implicit = False

    def __init__(
        self,
        model: SimulationModel,
        create: Callable[[CellSettings], Cell] | None = None,
    ) -> None:
        """Keep the settings: the cell is made when the step starts."""
        assert model.co_simulation is not None
        assert isinstance(model.co_simulation.settings, CellSettings)
        [self._interface] = model.co_simulation.interfaces
        self._settings: CellSettings = model.co_simulation.settings
        self._create = create or ElectrochemicalCell
        self._cell: Cell | None = None
        self._file: Path | None = None
        self._stream: Any = None
        self._window = 0
        self._solved = 0  # windows the cell has been solved for
        self._given = 0.0
        self._entry: dict[str, Any] = {}

    # ------------------------------------------------------------ protocol

    def start(
        self, contexts: Mapping[str, FenicsxContext], states: Mapping[str, Any], t0: float
    ) -> float:
        """Make the cell at the mean temperature of its regions and solve its first window.

        Raises
        ------
        SimulationError
            If the solver of the cell is missing or fails, or a limit of the cell is reached.
        """
        [context] = contexts.values()  # one physics (the core refuses more)
        [self._state] = states.values()
        self._context = context
        assert isinstance(context.step, Transient)
        self._times = context.step.span.times
        scalar = context.external[str(self._interface.reads[0].name)]
        assert isinstance(scalar, ExternalScalar)
        self._scalar = scalar
        self._exchange = RegionExchange(context, self._interface.regions)
        self._temperature = self._exchange.mean(self._state)

        def begin() -> tuple[CellState | CellEnd, float, float | None, str]:
            self._cell = cell = self._create(self._settings)
            found = cell.start(self._temperature)
            return found, cell.capacity, cell.volume, cell.solver

        found, capacity, volume, solver = self._exchange.from_root(begin)
        self._describe(capacity, volume, solver)
        try:
            self._open()
            self._last = self._going(found, t0)
            self._record(t0)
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
        """Solve the cell once per window, when the results of the one before are written."""
        if self._solved == self._window:
            self._solve()

    def after_solve(self, now: float, dt: float) -> None:
        """Do nothing: only the end of a window counts."""

    def after_step(self, now: float, dt: float) -> WindowOutcome:
        """Take the mean temperature at the end of a window."""
        begin, end = self._times[self._window : self._window + 2]
        if now < end and not math.isclose(now, end, rel_tol=0.0, abs_tol=1e-9 * (end - begin)):
            return WindowOutcome.ACCEPT
        self._temperature = self._exchange.mean(self._state)
        self._given += self._last.heat * (end - begin)
        self._record(end)
        self._window += 1
        if self._window == len(self._times) - 1:
            return WindowOutcome.FINISHED
        return WindowOutcome.ACCEPT

    def close(self) -> None:
        """Close the table and let go of the cell."""
        if self._stream is not None:
            self._stream.close()
        self._stream = self._cell = None

    def report(self) -> Mapping[str, Any]:
        """Return the cell, what it gave and its last state, for the manifest."""
        return {
            **self._entry,
            "heat_given_J": self._given,
            "final": {
                "voltage_V": self._last.voltage,
                "state_of_charge": self._last.state_of_charge,
                "heat_W": self._last.heat,
                "mean_temperature_K": self._temperature,
            },
            **({} if self._file is None else {"table": self._file.name, "files": [self._file]}),
        }

    # ------------------------------------------------------------ the cell

    def _solve(self) -> None:
        """Advance the cell over the window and give its mean heat to the equations."""
        begin, end = self._times[self._window : self._window + 2]

        def advance() -> CellState | CellEnd:
            assert self._cell is not None
            return self._cell.advance(end - begin, self._temperature)

        self._last = self._going(self._exchange.from_root(advance), begin)
        self._solved += 1
        self._scalar.set(self._exchange.density(self._last.heat))

    def _going(self, found: CellState | CellEnd, begin: float) -> CellState:
        """Return a state of the cell, or end the run at a limit reached after ``begin`` (s)."""
        if isinstance(found, CellState):
            return found
        voltage = "" if found.voltage is None else f", with {found.voltage:.4g} V"
        kept = "" if self._file is None else f"; the results until t = {begin:g} s are kept"
        table = "" if self._file is None else f" (the cell's in {self._file.name})"
        msg = (
            f"battery cell {self._interface.name} reached its {found.limit} at "
            f"t = {begin + found.elapsed:g} s{voltage}, before the end of the step "
            f"({self._times[-1]:g} s): the run stops there{kept}{table}. End the step earlier, or "
            "change the current or initial_soc"
        )
        raise SimulationError(msg)

    # ------------------------------------------------------------ results

    def _describe(self, capacity: float, volume: float | None, solver: str) -> None:
        """Collect the manifest entry and note the two volumes."""
        settings, exchange = self._settings, self._exchange
        ratio = None if volume is None else exchange.volume / volume
        self._entry = {
            "cell": settings.name,
            "regions": [str(r) for r in self._interface.regions],
            "model": settings.model,
            "parameters": settings.parameters,
            "solver": solver,
            "current_A": settings.current,
            "initial_soc": settings.initial_soc,
            "capacity_Ah": capacity,
            "volume_m3": exchange.volume,
            **({} if volume is None else {"parameters_volume_m3": volume}),
        }
        if ratio is not None:
            self._context.notes.append(
                f"battery cell {settings.name}: its regions have {exchange.volume:.4g} m^3 in the "
                f"mesh, {ratio:.3g} times the cell of {settings.parameters} ({volume:.4g} m^3); "
                "the heat in W is that of the whole cell in both"
            )

    def _open(self) -> None:
        """Create the table, on process 0."""
        context = self._context
        if context.output_dir is None:
            return
        setup = context.model.co_simulation
        assert setup is not None
        self._file = Path(context.output_dir) / f"{setup.study}_{self._interface.name}.csv"
        if context.mesh.comm.rank == 0:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            self._stream = self._file.open("w", encoding="utf-8", newline="")
            csv.writer(self._stream).writerow(COLUMNS)

    def _record(self, time: float) -> None:
        """Write the state at ``time`` (s); it stays if the run stops later."""
        if self._stream is None:
            return
        last = self._last
        csv.writer(self._stream).writerow(
            [
                time,
                self._settings.current,
                last.voltage,
                last.state_of_charge,
                last.heat,
                self._temperature,
            ]
        )
        self._stream.flush()
