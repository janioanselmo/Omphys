r"""The exchange of a cell with the heat equation, without the solver of the cell (ADR 0065).

A stand-in gives :math:`Q = Q_0 [1 + \beta (T - T_0)]`, with :math:`T` the temperature of the
window. In an insulated body the temperature stays uniform, and with one backward Euler step
per window its rise follows :math:`\theta_{n+1} = \theta_n + Q_0 (1 + \beta \theta_n) \Delta t_n
/ C` to round-off, with :math:`C = \rho c_p V`: the closed form of the whole path, from the
model file to the table and the manifest.

The equation is that of ``omphys-heat``, so the manufactured solutions are there and, for the
exchange with a region, in ``core/tests/integration/test_cosimulation_regions.py``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import pytest

from omphys_battery.domain import CellEnd, CellSettings, CellState
from omphys_battery.infrastructure.fenicsx import participant

pytestmark = pytest.mark.integration

T0, Q0, BETA = 298.15, 5.0, 0.03  # K, W, 1/K
RHO_CP = 2000.0 * 1000.0  # J/(m^3*K)
CAPACITY = 5.0  # A*h


class StandIn:
    """A cell whose heat follows its temperature; it ends at ``limit`` s."""

    capacity = CAPACITY
    volume = 2.0e-5
    solver = "stand-in"
    limit = math.inf
    made: tuple[Any, ...] = ()

    def __init__(self, settings: CellSettings) -> None:
        self.settings, self.now = settings, 0.0
        self.windows: list[float] = []
        type(self).made = (*type(self).made, self)

    def _state(self, temperature: float) -> CellState:
        used = self.settings.current * self.now / 3600 / CAPACITY
        heat = Q0 * (1 + BETA * (temperature - T0))
        return CellState(4.0 - self.now / 1000, self.settings.initial_soc - used, heat)

    def start(self, temperature: float) -> CellState | CellEnd:
        if self.limit <= 0:
            return CellEnd("minimum voltage", 0.0)
        return self._state(temperature)

    def advance(self, duration: float, temperature: float) -> CellState | CellEnd:
        if self.now + duration > self.limit:
            return CellEnd("minimum voltage", self.limit - self.now, 2.5)
        self.now += duration
        self.windows.append(duration)
        return self._state(temperature)


@pytest.fixture
def stand_in(monkeypatch: pytest.MonkeyPatch) -> type[StandIn]:
    """Put a stand-in, new for each test, in place of the solver of the cell."""
    kind = type("Fresh", (StandIn,), {})
    monkeypatch.setattr(participant, "ElectrochemicalCell", kind)
    return kind


BOX = (
    ("space: 2d_axisymmetric", "space: 3d"),
    (
        "primitive: rectangle, size: [10 mm, 70 mm]",
        "primitive: box, size: [10 mm, 20 mm, 70 mm]",
    ),
)


def _rises(steps: list[float], volume: float) -> list[float]:
    """Rise of the temperature (K) at the start and after each window."""
    rises = [0.0]
    for dt in steps:
        rises.append(rises[-1] + Q0 * (1 + BETA * rises[-1]) * dt / (RHO_CP * volume))
    return rises


@pytest.mark.parametrize("shape", ["axisymmetric", "box"])
def test_an_insulated_cell_follows_the_closed_form(
    shape: str,
    cell_model: Callable[..., str],
    run_cell: Callable[..., Any],
    stand_in: type[StandIn],
) -> None:
    from mpi4py import MPI

    volume = math.pi * 0.01**2 * 0.07 if shape == "axisymmetric" else 0.01 * 0.02 * 0.07
    changes = () if shape == "axisymmetric" else BOX
    result = run_cell(cell_model(*changes, ("end: 100 s", "end: 90 s")))
    steps = [20.0, 20.0, 20.0, 20.0, 10.0]  # the last window ends with the step
    rises = _rises(steps, volume)
    table = result.table
    print(f"{shape}: rise {rises[-1]:.6f} K, found {table['mean_temperature [K]'][-1] - T0:.6f}")
    assert rises[-1] > 5.0
    assert table["time [s]"] == [0.0, 20.0, 40.0, 60.0, 80.0, 90.0]
    assert [t - T0 for t in table["mean_temperature [K]"]] == pytest.approx(
        rises, rel=1e-9, abs=1e-9
    )
    heats = [Q0 * (1 + BETA * r) for r in rises]
    assert table["heat [W]"] == pytest.approx([heats[0], *heats[:-1]], rel=1e-9)
    assert table["state_of_charge"][-1] == pytest.approx(0.9 - 90 / 3600, rel=1e-12)
    assert set(table["current [A]"]) == {5.0}
    entry = result.cell
    assert entry["heat_given_J"] == pytest.approx(RHO_CP * volume * rises[-1], rel=1e-9)
    assert entry["volume_m3"] == pytest.approx(volume, rel=1e-12)
    assert entry["windows"] == 5
    assert entry["final"]["voltage_V"] == pytest.approx(3.91)
    assert (entry["model"], entry["parameters"], entry["solver"]) == (
        "SPMe",
        "Chen2020",
        "stand-in",
    )
    assert str(result.folder / "discharge_cell.csv") in result.report.manifest["files"]
    assert "files" not in entry
    assert any(
        "times the cell of Chen2020" in n for n in result.report.manifest["engine"]["notes"]
    )
    # the cell lives on process 0 only
    assert len(stand_in.made) == (1 if MPI.COMM_WORLD.rank == 0 else 0)


def test_adaptive_steps_solve_the_cell_once_per_window(
    cell_model: Callable[..., str], run_cell: Callable[..., Any], stand_in: type[StandIn]
) -> None:
    from mpi4py import MPI

    text = cell_model(
        (
            "span: {end: 100 s, step: 20 s}",
            "span: {end: 100 s, step: 20 s}, adaptive: {initial_step: 1 s}",
        )
    )
    result = run_cell(text)
    if MPI.COMM_WORLD.rank == 0:
        [cell] = stand_in.made
        assert cell.windows == [20.0] * 5
    assert result.report.manifest["engine"]["time_steps"] > 5
    # the heat is constant in a window, so the steps inside it change nothing
    rises = _rises([20.0] * 5, math.pi * 0.01**2 * 0.07)
    assert result.table["mean_temperature [K]"][-1] - T0 == pytest.approx(rises[-1], rel=1e-9)


def test_a_limit_ends_the_run_and_keeps_the_results(
    cell_model: Callable[..., str], run_cell: Callable[..., Any], stand_in: type[StandIn]
) -> None:
    stand_in.limit = 53.0
    result = run_cell(cell_model(), ok=False)
    [problem] = result.report.problems
    assert "battery cell cell reached its minimum voltage at t = 53 s, with 2.5 V" in str(
        problem.message
    )
    assert "results until t = 40 s are kept" in problem.message
    assert result.table["time [s]"] == [0.0, 20.0, 40.0]
    fields = (result.folder / "discharge_heat.xdmf").read_text(encoding="utf-8")
    assert fields.count("<Time Value=") == 3  # 0, 20 and 40 s


def test_a_cell_already_at_its_limit_does_not_start(
    cell_model: Callable[..., str], run_cell: Callable[..., Any], stand_in: type[StandIn]
) -> None:
    stand_in.limit = 0.0
    result = run_cell(cell_model(), ok=False)
    assert "reached its minimum voltage at t = 0 s, before" in result.report.problems[0].message


def test_a_failure_of_the_cell_reaches_every_process(
    cell_model: Callable[..., str],
    run_cell: Callable[..., Any],
    stand_in: type[StandIn],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fails(self: StandIn, duration: float, temperature: float) -> CellState:
        raise ValueError("no convergence")

    monkeypatch.setattr(stand_in, "advance", fails)
    result = run_cell(cell_model(), ok=False)
    assert "no convergence" in result.report.problems[0].message
