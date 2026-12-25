"""A cell solved by PyBaMM: the only file that knows it (ADR 0065).

The cell is isothermal for PyBaMM, at the temperature given for each window: conduction,
heat capacity and cooling are those of the thermal model. PyBaMM is imported inside the
functions, with its usage data turned off first.
"""

from __future__ import annotations

import os
import re
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys_battery.domain import CellEnd, CellSettings, CellState

INSTALL = 'pip install "omphys-battery[pybamm]"'

TELEMETRY = "PYBAMM_DISABLE_TELEMETRY"
"""Environment variable that stops PyBaMM from asking for and sending usage data."""

TEMPERATURE = "Ambient temperature [K]"
"""The temperature of an isothermal cell, an input of each window."""
HEAT = "Total heating [W]"
GIVEN = "Heat given by the cell [J]"
"""Integral of the heat: one more equation, so the solver controls its error."""

TOLERANCE = 1e-8
"""Relative and absolute tolerance of the solver of the cell."""

AT_START = "non-positive at initial conditions"
"""What the solver says of a limit already passed when a window starts."""


def load_pybamm() -> Any:
    """Import PyBaMM without usage data.

    It asks for them when it is imported and sends them when a model is solved, so the
    variable is set before, whatever its value was. If the program imported PyBaMM earlier,
    what it may already have created is turned off too.

    Raises
    ------
    SimulationError
        If it is not installed, with the command that installs it.
    """
    os.environ[TELEMETRY] = "true"
    try:
        import pybamm
    except ImportError as error:
        msg = (
            f"co-simulation of type battery_cell needs PyBaMM, which is not installed ({error}). "
            f"Install it in the engine's environment: {INSTALL}"
        )
        raise SimulationError(msg) from error
    pybamm.telemetry.disable()
    return pybamm


class ElectrochemicalCell:
    """A lithium-ion cell with a constant current (see :class:`~omphys_battery.domain.Cell`).

    Parameters
    ----------
    settings : CellSettings
        Its model, parameters, current and initial state of charge.

    Attributes
    ----------
    capacity, volume, solver
        As in the protocol; ``capacity`` is known after :meth:`start`.

    Raises
    ------
    SimulationError
        If PyBaMM is missing or has no such parameter set.
    """

    def __init__(self, settings: CellSettings) -> None:
        """Load PyBaMM and the parameter set."""
        self._library = pybamm = load_pybamm()
        self.solver = f"PyBaMM {pybamm.__version__}"
        self._settings = settings
        if settings.parameters not in pybamm.parameter_sets:
            listed = ", ".join(sorted(pybamm.parameter_sets))
            msg = f"unknown parameter set {settings.parameters!r}; sets: {listed}"
            raise SimulationError(msg)
        self._values = pybamm.ParameterValues(settings.parameters)
        volume = self._values.get("Cell volume [m3]")
        self.volume: float | None = None if volume is None else float(volume)
        self.capacity = 0.0
        self._simulation: Any = None
        self._solution: Any = pybamm.EmptySolution()
        self._given = 0.0

    def start(self, temperature: float) -> CellState | CellEnd:
        """Build the model with its initial state at ``temperature`` (K); see the protocol.

        The state of charge is that between the voltage limits of the parameter set, at
        this temperature.
        """
        pybamm, settings = self._library, self._settings
        try:
            model = getattr(pybamm.lithium_ion, settings.model)(
                {
                    "thermal": "isothermal",
                    "calculate heat source for isothermal models": "true",
                    "heat of mixing": "true",  # the default of 26.12; named so it stays
                }
            )
            given = pybamm.Variable(GIVEN)
            model.rhs[given] = model.variables[HEAT]
            model.initial_conditions[given] = pybamm.Scalar(0)
            model.variables[GIVEN] = given
            values = self._values
            values["Current function [A]"] = settings.current
            values["Initial temperature [K]"] = temperature
            values[TEMPERATURE] = temperature
            limits = pybamm.lithium_ion.ElectrodeSOHSolver(
                values, param=model.param, options=model.options
            ).get_min_max_stoichiometries()
            lithium = float(values.evaluate(model.param.n.prim.Q_init))
            self.capacity = lithium * float(limits[1] - limits[0])
            values.set_initial_state(
                settings.initial_soc, param=model.param, options=model.options
            )
            values[TEMPERATURE] = "[input]"
            self._simulation = pybamm.Simulation(
                model,
                parameter_values=values,
                solver=pybamm.IDAKLUSolver(rtol=TOLERANCE, atol=TOLERANCE),
            )
            self._simulation.build()
        except Exception as error:
            msg = (
                f"the parameter set {settings.parameters} could not be used with the model "
                f"{settings.model}: {error}"
            )
            raise SimulationError(msg) from error
        # The first instant of a short step that is then thrown away.
        found = self._step(1e-3, temperature)
        if isinstance(found, CellEnd):
            return found
        return self._state(found, 0, float(found[HEAT].entries[0]))

    def advance(self, duration: float, temperature: float) -> CellState | CellEnd:
        """Solve a window from the end of the last one; see the protocol."""
        found = self._step(duration, temperature)
        if isinstance(found, CellEnd):
            return found
        given = float(found[GIVEN].entries[-1])
        heat = (given - self._given) / duration
        self._solution, self._given = found, given
        return self._state(found, -1, heat)

    def _state(self, solution: Any, index: int, heat: float) -> CellState:
        """Read an instant of a solution."""
        used = float(solution["Discharge capacity [A.h]"].entries[index]) / self.capacity
        voltage = float(solution["Voltage [V]"].entries[index])
        return CellState(voltage, self._settings.initial_soc - used, heat)

    def _step(self, duration: float, temperature: float) -> Any:
        """Solve ``duration`` s from the last window, which is left as it was."""
        try:
            found = self._simulation.step(
                duration,
                starting_solution=self._solution,
                save=False,
                inputs={TEMPERATURE: temperature},
            )
        except self._library.SolverError as error:
            if passed := re.search(r"Events \['([^']+)'.*" + AT_START, str(error)):
                return CellEnd(_limit(passed[1]), 0.0)
            msg = f"the model {self._settings.model} of the cell could not be solved: {error}"
            raise SimulationError(msg) from error
        if found.termination == "final time":
            return found
        begin = float(self._solution.t[-1])
        return CellEnd(
            _limit(found.termination.removeprefix("event: ")),
            float(found.t[-1]) - begin,
            float(found["Voltage [V]"].entries[-1]),
        )


def _limit(event: str) -> str:
    """Name of an event for the messages: ``Minimum voltage [V]`` is ``minimum voltage``."""
    name = re.sub(r"\s*\[[^\]]*\]$", "", event)
    return name[:1].lower() + name[1:]
