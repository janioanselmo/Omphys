"""The examples of heat in everyday things against the sums of their README files.

1. ``boiled_egg``: the series of a ball whose surface changes its temperature at once. Exact.
2. ``heated_floor``: a row of pipes under a flat face, with the tiles and the air as more
   concrete. Its concrete has no end below the pipes, so it is 2 % high.
3. ``cup_of_coffee``: the coffee and the cup at one temperature. The outside of the real cup is
   cooler, so the model cools more slowly.
4. ``processor_board``: all the heat through the heat sink, at one temperature.
"""

from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EXAMPLES = Path(__file__).parents[4] / "examples" / "thermal"
ZERO = 273.15


def _run(name: str, out: Path) -> dict[str, Any]:
    report = run(EXAMPLES / name / "model.yaml", out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.manifest is not None
    return report.manifest


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def _flows(manifest: dict[str, Any]) -> dict[str, float]:
    """Return the heat through each boundary, in the first study."""
    found: dict[str, float] = {}
    for entry in manifest["boundary_quantities"]:
        if entry["name"] == "heat_flow":
            found.setdefault(entry["boundary"], entry["value"])
    return found


def test_the_middle_of_the_egg(shared_dir: Path) -> None:
    out = shared_dir / "out"
    _run("boiled_egg", out)
    radius, diffusivity = 0.0225, 0.45 / (1040 * 3500)

    def exact(time: float) -> float:
        terms = (
            (-1) ** (n + 1) * math.exp(-((n * math.pi / radius) ** 2) * diffusivity * time)
            for n in range(1, 40)
        )
        return 100 + 2 * (5 - 100) * sum(terms)

    assert exact(600) == pytest.approx(55.84, abs=5e-3)  # README
    middle = {
        float(row["time [s]"]): float(row["temperature [K]"]) - ZERO
        for row in _rows(out / "cooking_heat_probes.csv")
        if row["probe"] == "middle"
    }
    for time in (300.0, 600.0, 720.0, 900.0):
        assert middle[time] == pytest.approx(exact(time), abs=0.05)


def test_the_heat_of_the_floor(shared_dir: Path) -> None:
    out = shared_dir / "out"
    flows = _flows(_run("heated_floor", out))
    spacing, diameter, k = 0.150, 0.016, 1.2
    depth = 0.045 + k * (0.010 / 1.0 + 1 / 10.8)
    shape = math.log(2 * spacing / (math.pi * diameter) * math.sinh(2 * math.pi * depth / spacing))
    by_hand = 2 * math.pi * k * (35 - 20) / shape / spacing
    assert by_hand == pytest.approx(92.7, abs=0.05)  # README
    assert flows["floor"] / (4 * spacing) == pytest.approx(91.0, abs=0.1)  # README
    assert flows["floor"] / (4 * spacing) == pytest.approx(by_hand, rel=0.03)
    assert flows["pipes"] == pytest.approx(-flows["floor"], rel=1e-8)
    floor = {
        row["probe"]: float(row["temperature [K]"]) - ZERO
        for row in _rows(out / "steady_heat_probes.csv")
    }
    assert floor["between_pipes"] == pytest.approx(28.1, abs=0.1)  # README
    assert floor["over_a_pipe"] == pytest.approx(28.8, abs=0.1)
    warm = {
        (row["probe"], round(float(row["time [s]"]) / 60)): float(row["temperature [K]"]) - ZERO
        for row in _rows(out / "warm_up_heat_probes.csv")
    }
    assert warm["over_a_pipe", 60] == pytest.approx(25.6, abs=0.1)  # README
    assert warm["between_pipes", 60] == pytest.approx(23.5, abs=0.1)
    assert warm["over_a_pipe", 180] == pytest.approx(28.3, abs=0.1)
    assert warm["between_pipes", 180] == pytest.approx(27.3, abs=0.1)
    assert warm["between_pipes", 480] == pytest.approx(floor["between_pipes"], abs=0.02)


def test_the_cup_of_coffee(shared_dir: Path) -> None:
    out = shared_dir / "out"
    _run("cup_of_coffee", out)
    inside, outside, height, level = 0.038, 0.042, 0.095, 0.080
    disc = math.pi * inside**2
    coffee = 983 * 4185 * disc * level
    cup = 2400 * 900 * (math.pi * outside**2 * height - disc * (height - 0.005))
    ring = math.pi * outside**2 - disc
    lost = 40 * disc + 12 * (2 * math.pi * outside * height + ring)
    start = (coffee * 85 + cup * 22) / (coffee + cup)

    def by_hand(time: float) -> float:
        return 22 + (start - 22) * math.exp(-time * lost / (coffee + cup))

    mean = {
        float(row["time [s]"]): float(row["value"]) - ZERO
        for row in _rows(out / "cooling_heat_regions.csv")
        if (row["quantity"], row["region"]) == ("temperature_mean", "coffee")
    }
    for minutes, alone, model in ((10, 67.4, 68.6), (20, 60.3, 61.7), (60, 41.4, 43.0)):
        assert by_hand(60 * minutes) == pytest.approx(alone, abs=0.05)  # README
        assert mean[60.0 * minutes] == pytest.approx(model, abs=0.1)  # README
        assert 0 < mean[60.0 * minutes] - by_hand(60 * minutes) < 2


def test_the_heat_sink_of_the_processor(shared_dir: Path) -> None:
    out = shared_dir / "out"
    flows = _flows(_run("processor_board", out))
    assert sum(flows.values()) == pytest.approx(90, rel=1e-6)
    mean = {
        row["region"]: float(row["value"]) - ZERO
        for row in _rows(out / "steady_heat_regions.csv")
        if row["quantity"] == "temperature_mean"
    }
    sides = 15 * 2 * (0.050 + 0.0011) * 0.026  # of the fins
    faces = 2 * 0.050**2 - 0.030**2 + 4 * 0.050 * 0.0045  # of the plate and the fins' tops
    by_hand = 25 + 90 / (60 * (sides + faces))
    assert by_hand == pytest.approx(58.4, abs=0.05)  # README
    assert mean["heat_sink"] == pytest.approx(58.2, abs=0.2)  # README
    [probe] = _rows(out / "steady_heat_probes.csv")
    assert float(probe["temperature [K]"]) - ZERO == pytest.approx(68.2, abs=0.5)
