"""The examples of everyday solids against the sums of their README files.

1. ``tuning_fork``: a prong as a bar held at the bottom of the bow, as long as its centre line. A
   curved bar is not a straight one: the sum is 1 % low.
2. ``glockenspiel_bar``: Euler and Bernoulli's beam, free at both ends. It leaves out the shear
   and the rotation of the sections, so it is above the model, more so in the second mode.
3. ``connecting_rod``: the pull over the section of the shank.
"""

from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EXAMPLES = Path(__file__).parents[4] / "examples" / "solid"
E, RHO = 200e9, 7850.0  # Pa, kg/m^3


def _run(name: str, out: Path) -> dict[str, Any]:
    report = run(EXAMPLES / name / "model.yaml", out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.manifest is not None
    return report.manifest


def _beam(root: float, length: float, thickness: float) -> float:
    """A frequency of a thin bar in Hz; ``root``: that of its frequency equation."""
    speed = math.sqrt(E * thickness**2 / (12 * RHO))
    return root**2 / (2 * math.pi * length**2) * speed


def test_the_note_of_the_tuning_fork(shared_dir: Path) -> None:
    modes = _run("tuning_fork", shared_dir / "out")["modes"]
    by_hand = _beam(1.875104, 0.0857 + 0.007 * math.pi / 2, 0.005)
    assert by_hand == pytest.approx(436, abs=0.5)  # README
    note = modes[2]
    assert note["frequency"] == pytest.approx(440.7, rel=3e-3)  # README; the A is 440 Hz
    assert note["frequency"] == pytest.approx(by_hand, rel=0.02)
    # the prongs move against each other: together they carry almost no mass sideways
    total = 0.01 * max(mode["effective_mass_x"] for mode in modes)
    assert note["effective_mass_x"] < total


def test_the_notes_of_the_glockenspiel_bar(shared_dir: Path) -> None:
    modes = _run("glockenspiel_bar", shared_dir / "out")["modes"]
    found = [mode["frequency"] for mode in modes]
    assert found[:6] == pytest.approx([0.0] * 6, abs=0.5)  # the bar as a whole
    first, second = (_beam(root, 0.1715, 0.005) for root in (4.730041, 7.853205))
    assert first == pytest.approx(882.0, abs=0.1)  # README
    assert found[6] == pytest.approx(first, rel=4e-3)
    assert found[6] < first
    assert found[7] == pytest.approx(second, rel=8e-3)
    assert found[7] < second


def test_the_stress_in_the_shank_of_the_connecting_rod(shared_dir: Path) -> None:
    out = shared_dir / "out"
    manifest = _run("connecting_rod", out)
    with (out / "steady_solid_von_mises_stress_probes.csv").open(encoding="utf-8") as file:
        [row] = csv.DictReader(file)
    force = 20e3
    assert float(row["von_mises_stress [Pa]"]) == pytest.approx(force / (0.018 * 0.020), rel=2e-3)
    held = {
        entry["boundary"]: entry["value"]
        for entry in manifest["boundary_quantities"]
        if entry["name"] == "reaction_force_x"
    }
    assert held["crank"] == pytest.approx(-force, rel=1e-4)  # the area of the round hole
