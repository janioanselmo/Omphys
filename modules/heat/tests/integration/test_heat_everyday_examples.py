"""The everyday examples of heat against the sums of their README files.

1. ``insulated_wall``: resistances in series, ``q = dT / (R_in + sum L/k + R_out)``. The
   temperature is linear in each layer, which P1 holds exactly.
2. ``hot_water_pipe``: the same with ``ln(r2/r1)/(2 pi k)`` for each layer.
3. ``heat_sink``: the efficiency of an array of fins with a corrected length. It takes the plate to
   be at one temperature over its width, so it is not exact: the model is 0.5 % above it.
4. ``copper_trace``: the cosine series of ``circuit_board`` in two dimensions, for the heat that
   enters the board under each strip of the trace. The heat of the strips, unknown, is what gives
   all of them one temperature (copper conducts 1560 times better than the board).
"""

from __future__ import annotations

import csv
import math
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EXAMPLES = Path(__file__).parents[4] / "examples" / "thermal"


def _run(name: str, out: Path) -> tuple[dict[str, float], dict[str, float]]:
    """Run an example; return the temperature in K of each probe and the heat flow outwards."""
    report = run(EXAMPLES / name / "model.yaml", out)
    assert report.ok, [str(p) for p in report.problems]
    with (out / "steady_heat_probes.csv").open(encoding="utf-8", newline="") as file:
        probes = {row["probe"]: float(row["temperature [K]"]) for row in csv.DictReader(file)}
    flows = {
        entry["boundary"]: entry["value"]
        for entry in report.manifest["boundary_quantities"]
        if entry["name"] == "heat_flow"
    }
    return probes, flows


def test_the_wall_with_and_without_insulation(shared_dir: Path) -> None:
    t_in, t_out, r_in, r_out, height = 293.15, 273.15, 0.13, 0.04, 0.5
    probes, flows = _run("insulated_wall", shared_dir / "out")
    bare = (t_in - t_out) / (r_in + 0.1025 / 0.77 + r_out)
    insulated = (t_in - t_out) / (r_in + 0.1025 / 0.77 + 0.1 / 0.04 + r_out)
    assert (bare, insulated) == pytest.approx((65.98, 7.135), abs=5e-3)  # README
    for name, flux in (("bare", bare), ("insulated", insulated)):
        assert flows[f"{name}_outside"] == pytest.approx(flux * height, rel=1e-8)
        assert flows[f"{name}_inside"] == pytest.approx(-flux * height, rel=1e-8)
        assert probes[f"{name}_surface"] == pytest.approx(t_in - flux * r_in, abs=1e-6)


def test_the_hot_water_pipe_with_and_without_insulation(shared_dir: Path) -> None:
    t_water, t_air, h_water, h_air = 333.15, 293.15, 1000.0, 10.0
    r0, r1, r2, length = 0.010, 0.011, 0.030, 0.06
    probes, flows = _run("hot_water_pipe", shared_dir / "out")
    pipe = 1 / (h_water * r0) + math.log(r1 / r0) / 390
    wool = math.log(r2 / r1) / 0.04
    for name, inside, layers, radius, by_hand in (
        ("bare", "bare_water", pipe, r1, 27.34),
        ("insulated", "water", pipe + wool, r2, 8.814),
    ):
        loss = 2 * math.pi * (t_water - t_air) / (layers + 1 / (h_air * radius))  # W/m
        assert loss == pytest.approx(by_hand, abs=5e-3)  # README
        assert flows[f"{name}_surface"] == pytest.approx(loss * length, rel=1e-5)
        assert flows[inside] == pytest.approx(-loss * length, rel=1e-5)
        surface = t_air + loss / (2 * math.pi * radius * h_air)
        assert probes[name] == pytest.approx(surface, abs=1e-3)


def test_the_heat_sink_against_the_formula_of_an_array_of_fins(shared_dir: Path) -> None:
    width, depth, base, fins, t, height = 0.062, 0.060, 0.005, 7, 0.002, 0.025
    k, h, power, t_air = 167.0, 25.0, 20.0, 298.15
    probes, flows = _run("heat_sink", shared_dir / "out")
    long = height + t / 2
    m = math.sqrt(2 * h / (k * t))
    of_a_fin = math.tanh(m * long) / (m * long)
    finned = fins * 2 * long * depth
    area = finned + (width - fins * t) * depth
    of_all = 1 - finned / area * (1 - of_a_fin)
    chip = t_air + power * (1 / (of_all * h * area) + base / (k * width * depth))
    assert chip - 273.15 == pytest.approx(58.48, abs=5e-3)  # README
    # The heat gathers into the fins, which the formula leaves out: hotter, by less than 1 %.
    assert 0 < probes["chip"] - chip < 0.01 * (chip - t_air)
    assert probes["chip"] - 273.15 == pytest.approx(58.66, abs=0.02)  # README
    assert flows["cooled"] == pytest.approx(power, rel=1e-6)


def _trace(strips: int = 40, terms: int = 20000) -> tuple[float, float, float]:
    """Return how far the trace, the face below it and the edge are above the air, in K."""
    import numpy as np

    k, h, board, half, trace = 0.25, 10.0, 1.6e-3, 20e-3, 1e-3
    heat = 4.0**2 / (5.8e7 * 2e-3 * 35e-6) / 2  # W/m, of half the trace
    waves = np.arange(1, terms) * np.pi / half
    decay = np.exp(-2 * waves * board)
    ratio = h / (k * waves)
    below = k * waves * ((1 - decay) + ratio * (1 + decay)) + h * (
        (1 + decay) + ratio * (1 - decay)
    )

    def through(z: float) -> np.ndarray:
        up, down = np.exp(waves * (z - board)), np.exp(-waves * (z + board))
        return ((up + down) + ratio * (up - down)) / below

    def even(z: float) -> float:
        return (1 + h * z / k) / (h * (2 + h * board / k))

    ends = trace * np.sin(0.5 * np.pi * np.linspace(0.0, 1.0, strips + 1))  # finer at the side
    size = np.diff(ends)
    waved = np.diff(np.sin(np.outer(ends, waves)), axis=0) / waves  # integral over each strip
    mean = (waved / size[:, None] * through(board)) @ waved.T * 2 / half
    mean += size * even(board) / half
    system = np.block([[mean, -np.ones((strips, 1))], [size[None], np.zeros((1, 1))]])
    *flux, rise = np.linalg.solve(system, np.append(np.zeros(strips), heat))

    def at(x: float, z: float) -> float:
        wavy = (waved * through(z)) @ np.cos(waves * x) * 2 / half
        return float(np.dot(flux, wavy + size * even(z) / half))

    return float(rise), at(0.0, 0.0), at(half, board)


def test_the_copper_trace_against_the_series(shared_dir: Path) -> None:
    probes, flows = _run("copper_trace", shared_dir / "out")
    trace, below, edge = _trace()
    assert (trace, below, edge) == pytest.approx((21.52, 17.48, 0.514), abs=6e-3)  # README
    assert probes["trace"] - 298.15 == pytest.approx(trace, rel=2e-3)
    assert probes["below"] - 298.15 == pytest.approx(below, rel=2e-3)
    assert probes["edge"] - 298.15 == pytest.approx(edge, rel=2e-3)
    assert sum(flows.values()) == pytest.approx(4.0**2 / (5.8e7 * 2e-3 * 35e-6), rel=1e-6)
