r"""A cell solved by PyBaMM in a thermal model (ADR 0065, verification 3 and 4).

- **Lumped cell.** A body with a very high conductivity and the heat capacity and cooling of
  the lumped thermal model of PyBaMM is that model: temperature and voltage tend to its own
  as the window shrinks, at first order.
- **Energy.** With a real conductivity and a cooled side, the heat the cell gives is the heat
  stored plus the heat lost.
- The adapter: state of charge, history across windows, limits, usage data.

Also run under ``mpirun -n 2``: the cell is solved on process 0.
"""

from __future__ import annotations

import csv
import itertools
import math
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from omphys.domain.expressions import Interpolation, Table
from omphys.domain.shared import Quantity
from omphys_battery.domain import CellEnd, CellSettings, CellState, Current
from omphys_battery.infrastructure.electrochemistry import (
    TELEMETRY,
    ElectrochemicalCell,
    load_pybamm,
)

pytestmark = pytest.mark.battery

os.environ[TELEMETRY] = "true"  # before the import below, as the adapter does
pytest.importorskip("pybamm")

T_AIR = 298.15  # K


def _lumped(model: str, end: float, times: list[float]) -> tuple[list[float], list[float], Any]:
    """Solve the lumped cell; return its temperature and voltage and the parameter values."""
    pybamm = load_pybamm()
    cell = getattr(pybamm.lithium_ion, model)({"thermal": "lumped", "heat of mixing": "true"})
    values = pybamm.ParameterValues("Chen2020")
    values.set_initial_state(0.9, param=cell.param, options=cell.options)
    simulation = pybamm.Simulation(
        cell, parameter_values=values, solver=pybamm.IDAKLUSolver(rtol=1e-9, atol=1e-9)
    )
    solution = simulation.solve([0, end], t_interp=times)
    temperature = solution["Volume-averaged cell temperature [K]"](times)
    capacity = float(values.evaluate(cell.param.rho_c_p_eff(pybamm.Scalar(T_AIR))))
    constants = {
        "capacity": capacity * values["Cell volume [m3]"],
        "conductance": values["Total heat transfer coefficient [W.m-2.K-1]"]
        * values["Cell cooling surface area [m2]"],
    }
    return list(temperature), list(solution["Voltage [V]"](times)), constants


@pytest.mark.parametrize(
    ("model", "exchange"), [("SPMe", "explicit"), ("DFN", "explicit"), ("SPMe", "implicit")]
)
def test_a_body_that_conducts_well_is_the_lumped_cell(
    model: str, exchange: str, cell_model: Callable[..., str], run_cell: Callable[..., Any]
) -> None:
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    end, windows = 1200.0, (120.0, 60.0, 30.0)
    found = _lumped(model, end, [600.0, end]) if comm.rank == 0 else None
    temperature, voltage, constants = comm.bcast(found, root=0)
    volume, area = math.pi * 0.01**2 * 0.07, 2 * math.pi * 0.01 * 0.07
    errors_t, errors_v = [], []
    for window in windows:
        text = cell_model(
            ("1 W/(m*K)", "1e6 W/(m*K)"),
            ("density: 2000 kg/m^3", "density: 1000 kg/m^3"),
            ("1000 J/(kg*K)", f"{constants['capacity'] / volume / 1000!r} J/(kg*K)"),
            ("model: SPMe", f"model: {model}"),
            ("  type: battery_cell\n", f"  type: battery_cell\n  exchange: {exchange}\n"),
            ("end: 100 s, step: 20 s", f"end: {end} s, step: {window} s"),
            (
                "    sources:\n",
                "    boundary_conditions:\n"
                "      - type: convection\n"
                "        boundaries: side\n"
                f"        heat_transfer_coefficient: {constants['conductance'] / area!r} "
                "W/(m^2*K)\n"
                f"        external_temperature: {T_AIR} K\n"
                "    sources:\n",
            ),
        )
        table = run_cell(text, f"w{window:g}").table
        middle = table["time [s]"].index(600.0)
        rows = (middle, -1)
        errors_t.append(
            [
                abs(table["mean_temperature [K]"][i] - t)
                for i, t in zip(rows, temperature, strict=True)
            ]
        )
        errors_v.append(
            [abs(table["voltage [V]"][i] - v) for i, v in zip(rows, voltage, strict=True)]
        )
    rise = [float(t - T_AIR) for t in temperature]
    print(f"{model}, {exchange}: lumped rise {rise} K, voltage {voltage} V")
    for name, errors in (("temperature [K]", errors_t), ("voltage [V]", errors_v)):
        rates = [[math.log2(a / b) for a, b in zip(*pair, strict=True)]
                 for pair in itertools.pairwise(errors)]  # fmt: skip
        print(f"  {name}: errors {errors}, rates {rates}")
        assert rates[-1] == pytest.approx([1.0, 1.0], abs=0.15)
    assert temperature[-1] - T_AIR > 3.0
    assert max(errors_t[-1]) < 0.02 * (temperature[-1] - T_AIR)
    assert max(errors_v[-1]) < 1e-3


@pytest.mark.parametrize("space", ["2d_axisymmetric", "3d"])
def test_the_heat_of_the_cell_is_stored_or_lost(
    space: str, cell_model: Callable[..., str], run_cell: Callable[..., Any]
) -> None:
    from mpi4py import MPI

    volume = math.pi * 0.01**2 * 0.07
    changes: list[tuple[str, str]] = [
        (
            "    sources:\n",
            "    boundary_conditions:\n"
            "      - type: convection\n"
            "        boundaries: side\n"
            "        heat_transfer_coefficient: 100 W/(m^2*K)\n"
            "        external_temperature: 298.15 K\n"
            "    sources:\n",
        ),
        ("end: 100 s", "end: 400 s"),
    ]
    if space == "3d":
        volume = 0.01 * 0.02 * 0.07
        changes += [
            ("space: 2d_axisymmetric", "space: 3d"),
            (
                "primitive: rectangle, size: [10 mm, 70 mm]",
                "primitive: box, size: [10 mm, 20 mm, 70 mm]",
            ),
        ]
    result = run_cell(cell_model(*changes) + "output: {boundary_series: true}\n")
    given = result.cell["heat_given_J"]
    rise = result.cell["final"]["mean_temperature_K"] - 298.15
    stored = 2000.0 * 1000.0 * volume * rise
    lost = None
    if MPI.COMM_WORLD.rank == 0:
        path = result.folder / "discharge_heat_boundaries.csv"
        with path.open(encoding="utf-8", newline="") as stream:
            rows = [r for r in csv.DictReader(stream) if r["quantity"] == "heat_flow"]
        lost = sum(float(r["value"]) * float(r["interval [s]"]) for r in rows if r["interval [s]"])
    lost = MPI.COMM_WORLD.bcast(lost, root=0)
    print(f"{space}: given {given:.6f} J, stored {stored:.6f} J, lost {lost:.6f} J")
    assert abs(lost) > 0.1 * given
    assert given == pytest.approx(stored + lost, rel=1e-8)


def test_the_history_goes_on_from_window_to_window() -> None:
    """At one temperature, ten windows are one: same charge, voltage and heat."""
    settings = CellSettings("cell", "SPMe", "Chen2020", Current.constant(5.0), 0.9)
    whole, parts = ElectrochemicalCell(settings), ElectrochemicalCell(settings)
    first = whole.start(0.0, 300.0)
    assert first == parts.start(0.0, 300.0)
    one = whole.advance(300.0, 300.0)
    states = []
    for number in range(10):
        states.append(parts.advance(30.0 * (number + 1), 300.0))
        parts.keep()
    assert isinstance(first, CellState) and isinstance(one, CellState)
    last = states[-1]
    assert isinstance(last, CellState)
    mean = sum(s.heat for s in states if isinstance(s, CellState)) / 10
    print(f"heat {one.heat} and {mean} W, voltage {one.voltage} and {last.voltage} V")
    assert mean == pytest.approx(one.heat, rel=1e-6)
    assert last.voltage == pytest.approx(one.voltage, abs=1e-6)
    assert one.voltage < first.voltage
    assert last.state_of_charge == pytest.approx(0.9 - 5 * 300 / 3600 / whole.capacity, rel=1e-9)


def test_a_window_solved_again_starts_from_the_last_one_kept() -> None:
    """Windows solved at other temperatures, or to another end, leave no trace."""
    settings = CellSettings("cell", "SPMe", "Chen2020", Current.constant(5.0), 0.9)
    tried, plain = ElectrochemicalCell(settings), ElectrochemicalCell(settings)
    for cell in (tried, plain):
        cell.start(0.0, 300.0)
        cell.advance(60.0, 300.0)
        cell.keep()
    for end, temperature in ((120.0, 330.0), (90.0, 280.0), (120.0, 301.0)):
        tried.advance(end, temperature)
    found, expected = tried.advance(120.0, 302.0), plain.advance(120.0, 302.0)
    assert isinstance(found, CellState) and isinstance(expected, CellState)
    print(f"{found} after others, {expected} alone")
    assert found.voltage == pytest.approx(expected.voltage, abs=1e-12)
    assert found.heat == pytest.approx(expected.heat, rel=1e-12)
    assert found.state_of_charge == expected.state_of_charge


TIMES, AMPERES = (0.0, 47.0, 130.0, 131.0, 200.0, 333.0, 400.0), (2.0, 8.0, 8.0, 0.0, 0.0, -3.0, 4)


@pytest.mark.parametrize("interpolation", [Interpolation.LINEAR, Interpolation.PREVIOUS])
def test_a_current_in_a_table_against_the_library(interpolation: Interpolation) -> None:
    """Windows of 100 s hold points of the table; the library solves the profile by itself."""
    pybamm = load_pybamm()
    table = Table(
        "time",
        tuple(Quantity.of(t, "s") for t in TIMES),
        tuple(Quantity.of(i, "A") for i in AMPERES),
        interpolation,
    )
    cell = ElectrochemicalCell(CellSettings("cell", "SPMe", "Chen2020", Current(table), 0.5))
    assert isinstance(cell.start(0.0, 300.0), CellState)
    states = []
    for end in (100.0, 200.0, 300.0, 400.0):
        state = cell.advance(end, 300.0)
        assert isinstance(state, CellState), state
        cell.keep()
        states.append(state)

    options = {"calculate heat source for isothermal models": "true", "heat of mixing": "true"}
    model = pybamm.lithium_ion.SPMe(options)
    heat = pybamm.Variable("given [J]")
    model.rhs[heat] = model.variables["Total heating [W]"]
    model.initial_conditions[heat] = pybamm.Scalar(0)
    model.variables["given [J]"] = heat
    values = pybamm.ParameterValues("Chen2020")
    values["Ambient temperature [K]"] = values["Initial temperature [K]"] = 300.0
    values.set_initial_state(0.5, param=model.param, options=model.options)
    solver = pybamm.IDAKLUSolver(rtol=1e-9, atol=1e-9)
    pieces = list(zip(itertools.pairwise(TIMES), itertools.pairwise(AMPERES), strict=True))
    if interpolation is Interpolation.LINEAR:  # its own table, in one solve
        values["Current function [A]"] = pybamm.Interpolant(
            np.array(TIMES), np.array(AMPERES, dtype=float), pybamm.t
        )
        solution = pybamm.Simulation(model, parameter_values=values, solver=solver).solve(
            np.array(sorted({*TIMES, 100.0, 300.0}))
        )
    else:  # a constant current per piece
        values["Current function [A]"] = "[input]"
        simulation = pybamm.Simulation(model, parameter_values=values, solver=solver)
        for (begin, end), (amperes, _) in pieces:
            solution = simulation.step(end - begin, inputs={"Current function [A]": amperes})
    instants = [100.0, 200.0, 300.0, 399.999999]
    voltage = solution["Voltage [V]"](instants)
    given = [0.0, *solution["given [J]"](instants)]
    errors_v = [abs(s.voltage - v) for s, v in zip(states, voltage, strict=True)]
    errors_q = [
        abs(s.heat * 100 - (b - a))
        for s, (a, b) in zip(states, itertools.pairwise(given), strict=True)
    ]
    print(f"{interpolation.value}: voltage {errors_v} V, heat {errors_q} J of {given[-1]:.3f} J")
    assert max(errors_v) < 1e-5
    assert max(errors_q) < 1e-4 * given[-1]
    drawn = sum(
        (b - a) * (i if interpolation is Interpolation.PREVIOUS else (i + j) / 2)
        for (a, b), (i, j) in pieces
    )
    used = (0.5 - states[-1].state_of_charge) * cell.capacity * 3600
    assert used == pytest.approx(drawn, rel=1e-7)


def test_a_current_that_jumps_beyond_a_limit_ends_at_the_jump() -> None:
    points, values = (0.0, 50.0), (0.1, 60.0)
    table = Table(
        "time",
        tuple(Quantity.of(t, "s") for t in points),
        tuple(Quantity.of(i, "A") for i in values),
        Interpolation.PREVIOUS,
    )
    cell = ElectrochemicalCell(CellSettings("cell", "SPMe", "Chen2020", Current(table), 0.05))
    assert isinstance(cell.start(0.0, T_AIR), CellState)
    found = cell.advance(100.0, T_AIR)
    print(found)
    assert isinstance(found, CellEnd)
    assert found.limit == "minimum voltage"
    assert found.elapsed == pytest.approx(50.0, abs=1.0)
    assert found.state is not None


def test_two_cells_apart_are_two_runs(
    pair_model: Callable[..., str], run_cell: Callable[..., Any]
) -> None:
    """Two kinds of cell in one run, in bodies apart, against one run each."""
    both = run_cell(pair_model(100, "ab"), "both")
    for cells, name in (("a", "cell"), ("b", "second")):
        alone = run_cell(pair_model(100, cells), cells)
        for column, values in alone.tables[name].items():
            assert both.tables[name][column] == pytest.approx(values, rel=1e-9), (name, column)
    first, second = (both.exchange["cells"][name] for name in ("cell", "second"))
    print(f"{first['final']}\n{second['final']}")
    assert first["final"]["voltage_V"] != pytest.approx(second["final"]["voltage_V"], abs=1e-2)


def test_the_state_of_charge_is_the_one_the_library_starts_from() -> None:
    """After half of the capacity the open-circuit voltage is that of a cell set at 0.5."""
    pybamm = load_pybamm()
    name = "Bulk open-circuit voltage [V]"

    def voltage(soc: float, seconds: float) -> tuple[float, float]:
        cell = ElectrochemicalCell(
            CellSettings("cell", "SPM", "Chen2020", Current.constant(2.5), soc)
        )
        cell.start(0.0, T_AIR)
        found = cell.advance(seconds or cell.capacity / 2 / 2.5 * 3600, T_AIR)
        assert isinstance(found, CellState)
        return float(cell._next[0][name].entries[0 if seconds else -1]), found.state_of_charge

    drained, left = voltage(1.0, 0.0)
    set_there, _ = voltage(0.5, 1e-3)
    print(f"{pybamm.__version__}: {drained} V after half, {set_there} V set at 0.5")
    assert left == pytest.approx(0.5, abs=1e-9)
    assert drained == pytest.approx(set_there, abs=1e-5)


def test_a_voltage_limit_inside_a_window() -> None:
    cell = ElectrochemicalCell(
        CellSettings("cell", "SPMe", "Chen2020", Current.constant(5.0), 0.1)
    )
    assert isinstance(cell.start(0.0, T_AIR), CellState)
    end = 100.0
    while isinstance(found := cell.advance(end, T_AIR), CellState):
        cell.keep()
        end += 100.0
        assert end < 3600
    assert found.limit == "minimum voltage"
    assert found.state is not None
    assert found.state.voltage == pytest.approx(2.5, abs=1e-4)
    assert found.state.heat > 0
    assert 0.0 < found.elapsed < 100.0


@pytest.mark.parametrize(
    ("current", "soc", "limit"), [(5.0, 0.0, "minimum voltage"), (-5.0, 1.0, "maximum voltage")]
)
def test_a_cell_beyond_its_limit_from_the_start(current: float, soc: float, limit: str) -> None:
    cell = ElectrochemicalCell(
        CellSettings("cell", "SPMe", "Chen2020", Current.constant(current), soc)
    )
    assert cell.start(0.0, T_AIR) == CellEnd(limit, 0.0)


def test_the_run_ends_at_the_voltage_limit_with_its_results(
    cell_model: Callable[..., str], run_cell: Callable[..., Any]
) -> None:
    text = cell_model(("initial_soc: 0.9", "initial_soc: 0.1"), ("end: 100 s", "end: 3000 s"))
    result = run_cell(text, ok=False)
    [problem] = result.report.problems
    print(problem.message)
    assert "reached its minimum voltage" in problem.message
    assert "with 2.5 V" in problem.message
    assert result.table["time [s]"][-1] > 0
    assert result.table["voltage [V]"][-1] > 2.5


def test_a_discharge_to_the_limit_is_a_finished_run(
    cell_model: Callable[..., str], run_cell: Callable[..., Any]
) -> None:
    """At a temperature that does not move, the instant of the cut is that of the library."""
    from mpi4py import MPI

    text = cell_model(
        ("initial_soc: 0.9", "initial_soc: 0.1"),
        ("end: 100 s, step: 20 s", "end: 3000 s, step: 100 s"),
        ("1000 J/(kg*K)", "1e9 J/(kg*K)"),
        ("  type: battery_cell\n", "  type: battery_cell\n  at_limit: stop\n"),
    )
    result = run_cell(text)

    def alone() -> float:
        pybamm = load_pybamm()
        model = pybamm.lithium_ion.SPMe()
        values = pybamm.ParameterValues("Chen2020")
        values["Ambient temperature [K]"] = values["Initial temperature [K]"] = T_AIR
        values.set_initial_state(0.1, param=model.param, options=model.options)
        solver = pybamm.IDAKLUSolver(rtol=1e-9, atol=1e-9)
        solution = pybamm.Simulation(model, parameter_values=values, solver=solver).solve(
            [0, 3000]
        )
        assert "Minimum voltage" in solution.termination
        return float(solution.t[-1])

    comm = MPI.COMM_WORLD
    expected = comm.bcast(alone() if comm.rank == 0 else None, root=0)
    stopped = result.exchange["stopped"]
    print(f"cut at {stopped['time_s']} s, alone at {expected} s; {stopped['voltage_V']} V")
    assert (stopped["cell"], stopped["limit"]) == ("cell", "minimum voltage")
    assert stopped["time_s"] == pytest.approx(expected, abs=1e-4)
    assert stopped["voltage_V"] == pytest.approx(2.5, abs=1e-4)
    assert result.table["time [s]"][-1] == stopped["time_s"]
    assert result.report.result.fields[0].time == stopped["time_s"]


GUARD = """\
import socket, sys

def refuse(*args, **kwargs):
    raise SystemExit("PyBaMM opened a connection")

socket.socket.connect = refuse
socket.getaddrinfo = refuse
socket.create_connection = refuse
from omphys_battery.domain import CellSettings, CellState, Current
from omphys_battery.infrastructure.electrochemistry import ElectrochemicalCell, load_pybamm

pybamm = load_pybamm()
pybamm.config.is_running_tests = lambda: False  # true if anything imported unittest
cell = ElectrochemicalCell(CellSettings("cell", "SPM", "Chen2020", Current.constant(5.0), 0.9))
cell.start(0.0, 298.15)
assert isinstance(cell.advance(10.0, 298.15), CellState)
assert pybamm.config.check_opt_out()
pybamm.telemetry.capture("test")
assert type(pybamm.telemetry._client()).__name__ == "MockTelemetry"
assert "posthog" not in sys.modules
print("nothing sent")
"""


def test_no_usage_data_even_for_a_user_who_agreed(tmp_path: Path) -> None:
    """In a process that does not look like a test, with a stored consent and the network cut."""
    if "PMI_RANK" in os.environ or "OMPI_COMM_WORLD_RANK" in os.environ:
        pytest.skip("starts a process of its own: only in series")
    folder = tmp_path / "pybamm"
    folder.mkdir()
    (folder / "config.yml").write_text("pybamm:\n  enable_telemetry: True\n  uuid: none\n")
    hidden = {"CI", "GITHUB_ACTIONS", "TRAVIS", "CIRCLECI", "JENKINS_URL", "GITLAB_CI", TELEMETRY}
    env = {k: v for k, v in os.environ.items() if k not in hidden}
    env["XDG_CONFIG_HOME"] = str(tmp_path)
    env["PYBAMM_DISABLE_TELEMETRY"] = "false"
    done = subprocess.run(
        [sys.executable, "-c", GUARD], env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "nothing sent" in done.stdout
    assert "enable telemetry" not in done.stdout
