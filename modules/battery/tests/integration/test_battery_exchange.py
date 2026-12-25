r"""The exchange of a cell with the heat equation, without the solver of the cell (ADR 0065).

A stand-in gives :math:`Q = Q_0 [1 + \beta (T - T_0)]`, with :math:`T` the temperature of the
window. In an insulated body the temperature stays uniform, and with one backward Euler step
per window its rise follows :math:`\theta_{n+1} = \theta_n + Q_0 (1 + \beta \theta_n) \Delta t_n
/ C` to round-off, with :math:`C = \rho c_p V`: the closed form of the whole path, from the
model file to the table and the manifest.

With the implicit exchange the heat is that of the end of the window, :math:`\theta_{n+1} =
(\theta_n + Q_0 \Delta t_n / C) / (1 - \beta Q_0 \Delta t_n / C)`, which is what backward Euler
gives for a source that is the law itself, written as an expression: both are compared.

The equation is that of ``omphys-heat``, so the manufactured solutions are there and, for the
exchange with a region, in ``core/tests/integration/test_cosimulation_regions.py``.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable
from typing import Any

import pytest

from omphys_battery.domain import CellEnd, CellSettings, CellState
from omphys_battery.infrastructure.fenicsx import participant

pytestmark = pytest.mark.integration

T0, Q0, BETA = 298.15, 5.0, 0.03  # K, W at 5 A, 1/K
RHO_CP = 2000.0 * 1000.0  # J/(m^3*K)
CAPACITY = 5.0  # A*h


class StandIn:
    """A cell whose heat follows its temperature and its current; it ends at ``limit`` s."""

    capacity = CAPACITY
    volume = 2.0e-5
    solver = "stand-in"
    limit = math.inf
    beta = BETA
    made: tuple[Any, ...] = ()

    def __init__(self, settings: CellSettings) -> None:
        self.settings, self.kept, self.solved = settings, 0.0, 0.0
        self.windows: list[float] = []
        self.solves = 0
        type(self).made = (*type(self).made, self)

    def _state(self, now: float, temperature: float) -> CellState:
        used = self.settings.current.value * now / 3600 / CAPACITY
        heat = Q0 * self.settings.current.value / 5 * (1 + self.beta * (temperature - T0))
        return CellState(4.0 - now / 1000, self.settings.initial_soc - used, heat)

    def start(self, time: float, temperature: float) -> CellState | CellEnd:
        self.kept = time
        if self.limit <= time:
            return CellEnd("minimum voltage", 0.0)
        return self._state(time, temperature)

    def advance(self, end: float, temperature: float) -> CellState | CellEnd:
        self.solves += 1
        self.solved = min(end, self.limit)
        state = self._state(self.solved, temperature)
        if end > self.limit:
            return CellEnd("minimum voltage", self.limit - self.kept, state)
        return state

    def keep(self) -> None:
        self.windows.append(self.solved - self.kept)
        self.kept = self.solved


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


AXIS = math.pi * 0.01**2 * 0.07  # m^3, the volume of the model file
IMPLICIT = (
    "  type: battery_cell\n",
    "  type: battery_cell\n  exchange: {scheme: implicit, tolerance: 1e-9 K}\n",
)


def _implicit_rises(steps: list[float], volume: float) -> list[float]:
    """Rise of the temperature (K) with the heat of the end of each window."""
    rises = [0.0]
    for dt in steps:
        a = Q0 * dt / (RHO_CP * volume)
        rises.append((rises[-1] + a) / (1 - BETA * a))
    return rises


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
    assert result.exchange["windows"] == 5
    assert entry["final"]["voltage_V"] == pytest.approx(3.91)
    assert (entry["model"], entry["parameters"], entry["solver"]) == (
        "SPMe",
        "Chen2020",
        "stand-in",
    )
    assert str(result.folder / "discharge_cell.csv") in result.report.manifest["files"]
    assert "files" not in result.exchange
    assert result.exchange["heat_given_J"] == entry["heat_given_J"]
    assert any(
        "times the cell of Chen2020" in n for n in result.report.manifest["engine"]["notes"]
    )
    # the cell lives on process 0 only
    assert len(stand_in.made) == (1 if MPI.COMM_WORLD.rank == 0 else 0)


@pytest.mark.parametrize("cooling", ["10 W/(m^2*K)", "1000 W/(m^2*K)"])
def test_the_largest_difference_inside_a_cell(
    cooling: str,
    cell_model: Callable[..., str],
    run_cell: Callable[..., Any],
    stand_in: type[StandIn],
) -> None:
    """A cylinder cooled at its side comes to rest with q R^2 / (4 k) from the axis to the side.

    Elements of degree 2 hold that parabola. Below 1 K, with the higher conductivity, there
    is no note.
    """
    stand_in.beta = 0.0
    conductivity = 1.0 if cooling.startswith("1000") else 10.0
    text = cell_model(
        ("thermal_conductivity: 1 W", f"thermal_conductivity: {conductivity} W"),
        ("end: 100 s, step: 20 s", "end: 4e5 s, step: 2e4 s"),
        (
            "    sources:\n",
            "    discretization: {degree: 2}\n"
            "    boundary_conditions:\n"
            "      - type: convection\n"
            "        boundaries: side\n"
            f"        heat_transfer_coefficient: {cooling}\n"
            "        external_temperature: 298.15 K\n"
            "    sources:\n",
        ),
    )
    result = run_cell(text)
    expected = Q0 / AXIS * 0.01**2 / (4 * conductivity)
    found = result.cell["largest_temperature_difference"]
    print(f"k = {conductivity}: {found} K, {expected} K at rest")
    assert found["value_K"] == pytest.approx(expected, rel=1e-6)
    assert 0 < found["time_s"] <= 4e5
    notes = [n for n in result.report.manifest["engine"]["notes"] if "differed by up to" in n]
    assert len(notes) == (1 if expected >= 1 else 0)
    if notes:
        assert "battery cell cell: the temperature" in notes[0]
        assert "up to 5.68 K" in notes[0]


def test_the_difference_is_that_of_the_regions_of_the_cell(
    pair_model: Callable[..., str], run_cell: Callable[..., Any], stand_in: type[StandIn]
) -> None:
    """Two insulated cells apart are each at one temperature, though not at the same."""
    result = run_cell(pair_model(100, "ab"))
    for name, entry in result.exchange["cells"].items():
        assert entry["largest_temperature_difference"]["value_K"] < 1e-6, name
    assert not any("differed by" in n for n in result.report.manifest["engine"]["notes"])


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
    assert "battery cell cell reached its minimum voltage at t = 53 s, with 3.947 V" in str(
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
    def fails(self: StandIn, end: float, temperature: float) -> CellState:
        raise ValueError("no convergence")

    monkeypatch.setattr(stand_in, "advance", fails)
    result = run_cell(cell_model(), ok=False)
    assert "no convergence" in result.report.problems[0].message


@pytest.mark.parametrize("shape", ["axisymmetric", "box"])
def test_the_implicit_exchange_is_the_law_written_as_an_expression(
    shape: str,
    cell_model: Callable[..., str],
    run_cell: Callable[..., Any],
    stand_in: type[StandIn],
) -> None:
    """The windows repeated leave no trace: one row, one step and one advance of the cell each."""
    from mpi4py import MPI

    volume = AXIS if shape == "axisymmetric" else 0.01 * 0.02 * 0.07
    changes = (() if shape == "axisymmetric" else BOX, ("end: 100 s", "end: 90 s"))
    changes = (*changes[0], changes[1])
    result = run_cell(cell_model(*changes, IMPLICIT), "cell")
    text = cell_model(*changes)
    law = f"{Q0 / volume!r}[W/m^3]*(1 + {BETA}[1/K]*(temperature - {T0}[K]))"
    text = text[: text.index("co_simulation:")].replace(
        "expression: q_cell", f'expression: "{law}"'
    )
    written = run_cell(text, "law")
    [last], [expected] = (r.report.result.fields for r in (result, written))
    steps = [20.0, 20.0, 20.0, 20.0, 10.0]
    rises = _implicit_rises(steps, volume)
    found = result.table["mean_temperature [K]"]
    print(
        f"{shape}: rise {rises[-1]!r} K; cell {last.maximum - T0!r}, law "
        f"{expected.maximum - T0!r}; {result.exchange['iterations']} iterations"
    )
    assert last.maximum - T0 == pytest.approx(expected.maximum - T0, rel=1e-9)
    assert last.minimum - T0 == pytest.approx(expected.minimum - T0, rel=1e-9)
    assert [t - T0 for t in found] == pytest.approx(rises, rel=1e-9, abs=1e-9)
    assert result.table["time [s]"] == [0.0, 20.0, 40.0, 60.0, 80.0, 90.0]
    heats = [Q0, *(Q0 * (1 + BETA * r) for r in rises[1:])]
    assert result.table["heat [W]"] == pytest.approx(heats, rel=1e-9)
    assert result.table["state_of_charge"][-1] == pytest.approx(0.9 - 90 / 3600, rel=1e-12)
    assert result.cell["heat_given_J"] == pytest.approx(RHO_CP * volume * rises[-1], rel=1e-9)
    assert result.exchange["implicit"] is True
    assert result.exchange["windows"] == 5
    assert result.exchange["iterations"] > 10  # at least three passes of a window
    assert result.exchange["tolerance_K"] == pytest.approx(1e-9)
    assert result.report.manifest["engine"]["time_steps"] == 5
    fields = (result.folder / "discharge_heat.xdmf").read_text(encoding="utf-8")
    assert fields.count("<Time Value=") == 6
    if MPI.COMM_WORLD.rank == 0:
        [cell] = stand_in.made
        assert cell.windows == pytest.approx(steps)
        assert cell.solves == result.exchange["iterations"]


def test_both_exchanges_are_of_first_order_in_the_window(
    cell_model: Callable[..., str], run_cell: Callable[..., Any], stand_in: type[StandIn]
) -> None:
    rate = BETA * Q0 / (RHO_CP * AXIS)
    exact = (math.exp(rate * 160.0) - 1) / BETA
    for name, changes in (("explicit", ()), ("implicit", (IMPLICIT,))):
        errors = []
        for step in (20, 10, 5):
            span = ("end: 100 s, step: 20 s", f"end: 160 s, step: {step} s")
            table = run_cell(cell_model(span, *changes), f"{name}{step}").table
            errors.append(table["mean_temperature [K]"][-1] - T0 - exact)
        rates = [math.log2(a / b) for a, b in itertools.pairwise(errors)]
        print(f"{name}: exact rise {exact:.4f} K, errors {errors}, rates {rates}")
        assert (errors[-1] > 0) is (name == "implicit")  # the two bracket the solution
        assert rates[-1] == pytest.approx(1.0, abs=0.06)


def test_an_implicit_window_with_adaptive_steps(
    cell_model: Callable[..., str], run_cell: Callable[..., Any], stand_in: type[StandIn]
) -> None:
    adaptive = (
        "span: {end: 100 s, step: 20 s}",
        "span: {end: 100 s, step: 20 s}, adaptive: {initial_step: 1 s}",
    )
    result = run_cell(cell_model(adaptive, IMPLICIT))
    rises = _implicit_rises([20.0] * 5, AXIS)
    found = [t - T0 for t in result.table["mean_temperature [K]"]]
    assert found == pytest.approx(rises, rel=1e-9, abs=1e-9)
    assert result.exchange["windows"] == 5


def test_an_implicit_window_that_does_not_settle_ends_the_run(
    cell_model: Callable[..., str], run_cell: Callable[..., Any], stand_in: type[StandIn]
) -> None:
    stand_in.beta = 1.0  # the change of a window is multiplied by 2.3 at each pass
    result = run_cell(cell_model(IMPLICIT), ok=False)
    [problem] = result.report.problems
    assert "did not settle in 20 iterations of the window from t = 0 s" in problem.message
    assert "Shorten the step of the span" in problem.message
    assert result.table["time [s]"] == [0.0]


def test_a_limit_counts_only_in_the_settled_pass(
    cell_model: Callable[..., str],
    run_cell: Callable[..., Any],
    stand_in: type[StandIn],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """At the temperature of the start the cell ends in the window; at that of its end, not."""
    text = cell_model(("end: 100 s, step: 20 s", "end: 40 s, step: 20 s"), IMPLICIT)
    plain = run_cell(text, "plain")
    advance = stand_in.advance

    def cold(self: StandIn, end: float, temperature: float) -> CellState | CellEnd:
        self.limit = 33.0 if end > 20 and temperature < T0 + 3.0 else math.inf
        return advance(self, end, temperature)

    monkeypatch.setattr(stand_in, "advance", cold)
    result = run_cell(text, "cold")
    assert plain.table["mean_temperature [K]"][1] < T0 + 3.0
    assert result.exchange["iterations"] >= plain.exchange["iterations"]
    for column, values in plain.table.items():
        assert result.table[column] == pytest.approx(values, rel=1e-10), column


def test_a_limit_of_an_implicit_window_ends_the_run(
    cell_model: Callable[..., str], run_cell: Callable[..., Any], stand_in: type[StandIn]
) -> None:
    stand_in.limit = 53.0
    result = run_cell(cell_model(IMPLICIT), ok=False)
    assert "reached its minimum voltage at t = 53 s" in result.report.problems[0].message
    assert result.table["time [s]"] == [0.0, 20.0, 40.0]


@pytest.mark.parametrize("changes", [(), (IMPLICIT,)], ids=["explicit", "implicit"])
def test_two_cells_apart_are_two_runs(
    changes: tuple[tuple[str, str], ...],
    pair_model: Callable[..., str],
    run_cell: Callable[..., Any],
    stand_in: type[StandIn],
) -> None:
    both = run_cell(pair_model(100, "ab", *changes), "both")
    alone = {
        "cell": run_cell(pair_model(100, "a", *changes), "a"),
        "second": run_cell(pair_model(100, "b", *changes), "b"),
    }
    assert set(both.tables) == set(both.exchange["cells"]) == {"cell", "second"}
    for name, run in alone.items():
        assert set(run.tables) == {name}
        for column, values in run.tables[name].items():
            assert both.tables[name][column] == pytest.approx(values, rel=1e-10), (name, column)
        given = run.exchange["heat_given_J"]
        assert both.exchange["cells"][name]["heat_given_J"] == pytest.approx(given, rel=1e-10)
        assert str(both.folder / f"discharge_{name}.csv") in both.report.manifest["files"]
    rises = {k: t["mean_temperature [K]"][-1] - T0 for k, t in both.tables.items()}
    print(f"rises {rises} K")
    assert abs(rises["cell"] - rises["second"]) > 0.05


@pytest.mark.parametrize("changes", [(), (IMPLICIT,)], ids=["explicit", "implicit"])
def test_two_cells_in_contact_keep_the_energy(
    changes: tuple[tuple[str, str], ...],
    pair_model: Callable[..., str],
    run_cell: Callable[..., Any],
    stand_in: type[StandIn],
) -> None:
    """The heat of each cell is its own; that of both is stored in the two regions."""
    better = ("thermal_conductivity: 1 W/(m*K)", "thermal_conductivity: 100 W/(m*K)")
    result = run_cell(pair_model(70, "ab", better, *changes))
    apart = run_cell(pair_model(100, "ab", better, *changes), "apart")
    volumes = {"cell": AXIS, "second": AXIS * 3 / 7}
    stored = 0.0
    for name, volume in volumes.items():
        table, entry = result.tables[name], result.exchange["cells"][name]
        given = sum(q * 20.0 for q in table["heat [W]"][1:])
        assert entry["heat_given_J"] == pytest.approx(given, rel=1e-12)
        stored += RHO_CP * volume * (table["mean_temperature [K]"][-1] - T0)
        moved = table["mean_temperature [K]"][-1] - apart.tables[name]["mean_temperature [K]"][-1]
        print(f"{name}: given {given:.6f} J, {moved:+.4f} K for the other")
        assert abs(moved) > 0.01
    total = result.exchange["heat_given_J"]
    print(f"given {total:.9f} J, stored {stored:.9f} J")
    assert total == pytest.approx(stored, rel=1e-9)


def test_the_first_cell_to_end_is_the_one_reported(
    pair_model: Callable[..., str],
    run_cell: Callable[..., Any],
    stand_in: type[StandIn],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start = stand_in.start

    def begin(self: StandIn, time: float, temperature: float) -> CellState | CellEnd:
        self.limit = {"cell": 55.0, "second": 47.0}[self.settings.name]
        return start(self, time, temperature)

    monkeypatch.setattr(stand_in, "start", begin)
    result = run_cell(pair_model(100, "ab"), ok=False)
    message = result.report.problems[0].message
    assert "battery cell second reached its minimum voltage at t = 47 s" in message
    assert {len(t["time [s]"]) for t in result.tables.values()} == {3}


STOP = ("  type: battery_cell\n", "  type: battery_cell\n  at_limit: stop\n")
STOP_IMPLICIT = (STOP[0], STOP[1] + "  exchange: {scheme: implicit, tolerance: 1e-9 K}\n")


def _field_times(result: Any) -> int:
    """Number of instants in the file of the temperature."""
    text = (result.folder / "discharge_heat.xdmf").read_text(encoding="utf-8")
    return int(text.count("<Time Value="))


@pytest.mark.parametrize("adaptive", [False, True], ids=["fixed", "adaptive"])
@pytest.mark.parametrize("exchange", ["explicit", "implicit"])
def test_a_limit_may_end_the_step_as_a_finished_run(
    exchange: str,
    adaptive: bool,
    cell_model: Callable[..., str],
    run_cell: Callable[..., Any],
    stand_in: type[StandIn],
) -> None:
    """The last window is cut at the limit; the run has its manifest and every last value."""
    stand_in.limit = 53.0
    span = "span: {end: 100 s, step: 20 s}"
    stepping = ", adaptive: {initial_step: 1 s}" if adaptive else ""
    result = run_cell(
        cell_model((span, span + stepping), STOP if exchange == "explicit" else STOP_IMPLICIT)
    )
    recursion = _rises if exchange == "explicit" else _implicit_rises
    rises = recursion([20.0, 20.0, 13.0], AXIS)
    table, entry, engine = result.table, result.exchange, result.report.manifest["engine"]
    assert table["time [s]"] == [0.0, 20.0, 40.0, 53.0]
    found = [t - T0 for t in table["mean_temperature [K]"]]
    assert found == pytest.approx(rises, rel=1e-9, abs=1e-9)
    assert table["voltage [V]"][-1] == pytest.approx(3.947)
    assert entry["stopped"] == {
        "cell": "cell", "limit": "minimum voltage", "time_s": 53.0,
        "voltage_V": pytest.approx(3.947),
    }  # fmt: skip
    assert entry["stopped_at_s"] == 53.0
    assert entry["windows"] == 3
    assert entry["heat_given_J"] == pytest.approx(RHO_CP * AXIS * rises[-1], rel=1e-9)
    assert any("the step ends there and not at 100 s" in note for note in engine["notes"])
    # The short window is the doing of the limit, not of the settings.
    assert not any("longer than the time window" in note for note in engine["notes"])
    [field] = result.report.result.fields
    assert field.time == 53.0
    assert field.maximum - T0 == pytest.approx(rises[-1], rel=1e-9)
    assert _field_times(result) == 4
    if not adaptive:
        assert engine["time_steps"] == 3


@pytest.mark.parametrize("stop", [STOP, STOP_IMPLICIT], ids=["explicit", "implicit"])
def test_a_limit_at_the_start_of_a_window_ends_the_step_before_it(
    stop: tuple[str, str],
    cell_model: Callable[..., str],
    run_cell: Callable[..., Any],
    stand_in: type[StandIn],
) -> None:
    """Nothing is left to solve then, and the last instant is written whatever output_every."""
    stand_in.limit = 40.0
    span = "span: {end: 100 s, step: 20 s}"
    cooled = (
        "    sources:\n",
        "    boundary_conditions:\n"
        "      - {type: heat_flux, boundaries: side, heat_flux: -100 W/m^2}\n"
        "    sources:\n",
    )
    text = cell_model((span, span + ", output_every: 3"), cooled, stop)
    result = run_cell(text + "output: {boundary_series: true}\n")
    assert result.table["time [s]"] == [0.0, 20.0, 40.0]
    assert result.exchange["stopped"] == {
        "cell": "cell", "limit": "minimum voltage", "time_s": 40.0, "voltage_V": 3.96
    }  # fmt: skip
    [field] = result.report.result.fields
    assert field.time == 40.0
    assert field.maximum == pytest.approx(result.table["mean_temperature [K]"][-1], abs=1.0)
    assert _field_times(result) == 2  # the start and the end
    assert result.report.manifest["engine"]["time_steps"] == 2
    assert {s.outputs for s in result.report.result.boundary_series} == {(40.0,)}


def test_the_energy_of_a_step_that_ends_early(
    cell_model: Callable[..., str], run_cell: Callable[..., Any], stand_in: type[StandIn]
) -> None:
    """Heat given = stored + lost through the side, with the flow of the window that was cut."""
    stand_in.limit = 53.0
    cooled = (
        "    sources:\n",
        "    boundary_conditions:\n"
        "      - type: convection\n"
        "        boundaries: side\n"
        "        heat_transfer_coefficient: 100 W/(m^2*K)\n"
        "        external_temperature: 298.15 K\n"
        "    sources:\n",
    )
    result = run_cell(cell_model(cooled, STOP) + "output: {boundary_series: true}\n")
    [flow] = [s for s in result.report.result.boundary_series if s.name == "heat_flow"]
    assert flow.outputs == (20.0, 40.0, 53.0)
    lost = sum(q * dt for q, dt in zip(flow.values, flow.intervals, strict=True))
    stored = RHO_CP * AXIS * (result.table["mean_temperature [K]"][-1] - T0)
    given = result.exchange["heat_given_J"]
    print(f"given {given:.6f} J, stored {stored:.6f} J, lost {lost:.6f} J")
    assert lost > 0.05 * given
    assert given == pytest.approx(stored + lost, rel=1e-8)


def test_every_cell_ends_with_the_first(
    pair_model: Callable[..., str],
    run_cell: Callable[..., Any],
    stand_in: type[StandIn],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start = stand_in.start

    def begin(self: StandIn, time: float, temperature: float) -> CellState | CellEnd:
        self.limit = {"cell": 55.0, "second": 47.0}[self.settings.name]
        return start(self, time, temperature)

    monkeypatch.setattr(stand_in, "start", begin)
    result = run_cell(pair_model(100, "ab", STOP))
    assert result.exchange["stopped"]["cell"] == "second"
    assert result.tables["cell"]["time [s]"] == [0.0, 20.0, 40.0, 47.0]
    assert result.tables["second"]["time [s]"] == [0.0, 20.0, 40.0, 47.0]
    rises = _rises([20.0, 20.0, 7.0], AXIS)
    assert result.table["mean_temperature [K]"][-1] - T0 == pytest.approx(rises[-1], rel=1e-9)
    assert result.table["state_of_charge"][-1] == pytest.approx(0.9 - 47 / 3600, rel=1e-12)


def test_a_limit_that_no_temperature_settles(
    cell_model: Callable[..., str],
    run_cell: Callable[..., Any],
    stand_in: type[StandIn],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Beyond its limit at once when warm, not when cold: the window is solved once, cold."""
    advance = stand_in.advance

    def warm(self: StandIn, end: float, temperature: float) -> CellState | CellEnd:
        self.limit = math.inf
        if end > 40:
            self.limit = 53.0 if temperature < T0 + 6.5 else 40.0
        found = advance(self, end, temperature)
        return CellEnd("minimum voltage", 0.0) if self.limit == 40.0 else found

    monkeypatch.setattr(stand_in, "advance", warm)
    result = run_cell(cell_model(STOP_IMPLICIT))
    rises = _implicit_rises([20.0, 20.0], AXIS)
    assert rises[-1] < 6.5
    rises.append(rises[-1] + Q0 * (1 + BETA * rises[-1]) * 13.0 / (RHO_CP * AXIS))
    assert rises[-1] > 6.5
    found = [t - T0 for t in result.table["mean_temperature [K]"]]
    assert result.table["time [s]"] == [0.0, 20.0, 40.0, 53.0]
    assert found == pytest.approx(rises, rel=1e-8, abs=1e-9)


def test_a_cell_that_starts_at_its_limit_is_an_error_even_so(
    cell_model: Callable[..., str], run_cell: Callable[..., Any], stand_in: type[StandIn]
) -> None:
    stand_in.limit = 0.0
    result = run_cell(cell_model(STOP), ok=False)
    assert "reached its minimum voltage at t = 0 s, before" in result.report.problems[0].message
