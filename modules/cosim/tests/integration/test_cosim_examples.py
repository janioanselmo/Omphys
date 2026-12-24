r"""The examples of ``examples/cosim``, run as their READMEs say (ADR 0053).

``stirred_tank`` couples Omphys to a small program that is not Omphys. Its exact solution:
a plate of half-thickness :math:`L`, insulated at :math:`x = 0`, loses heat by convection
to a stirred fluid whose heat capacity is :math:`m` times the plate's. With
:math:`\mathrm{Bi} = hL/k` and :math:`\mathrm{Fo} = \alpha t/L^2`,

.. math::

    T(x, t) = T_\infty + \sum_n c_n \cos(\lambda_n x/L)\, e^{-\lambda_n^2 \mathrm{Fo}},
    \qquad T_w(t) = T_\infty + \sum_n c_n b_n e^{-\lambda_n^2 \mathrm{Fo}},

where :math:`b_n = -\sin\lambda_n/(m\lambda_n)` comes from the balance of the fluid and
:math:`\lambda_n \sin\lambda_n = \mathrm{Bi}(\cos\lambda_n - b_n)` from the convection. The
pairs (profile, fluid) are orthogonal with the weight :math:`m` for the fluid, which gives
:math:`c_n`; the constant pair gives :math:`T_\infty`, the energy balance.
"""

from __future__ import annotations

import csv
import json
import math
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("dolfinx")
pytest.importorskip("precice")

pytestmark = [pytest.mark.integration, pytest.mark.cosim]

EXAMPLES = Path(__file__).parents[4] / "examples" / "cosim"
OMPHYS = [sys.executable, "-m", "omphys", "run", "model.yaml", "--output", "results"]
LIMIT = 600
"""Longest time a pair of programs may take, in s."""


def _together(commands: Mapping[Path, Sequence[Sequence[str]]]) -> None:
    """Start the programs of each folder at the same time and wait for all of them."""
    drop = ("PMI", "PMIX", "HYDRA", "MPI_")  # an MPI launcher around the tests
    environment = {k: v for k, v in os.environ.items() if not k.startswith(drop)}
    started: list[tuple[Path, subprocess.Popen[str]]] = []
    try:
        for folder, programs in commands.items():
            for number, command in enumerate(programs):
                log = folder / f"run{number}.log"
                with log.open("w", encoding="utf-8") as stream:
                    process = subprocess.Popen(
                        command,
                        cwd=folder,
                        env=environment,
                        stdout=stream,
                        stderr=subprocess.STDOUT,
                        text=True,
                    )
                started.append((log, process))
        codes = [process.wait(LIMIT) for _, process in started]
        said = "\n".join(f"{p}:\n{p.read_text(encoding='utf-8')[-3000:]}" for p, _ in started)
        assert not any(codes), said
    finally:
        for _, process in started:
            if process.poll() is None:
                process.kill()


def _series(folder: Path, probe: str) -> dict[float, float]:
    """Temperature (K) of a probe by instant (s)."""
    [path] = (folder / "results").rglob("*_probes.csv")
    with path.open(encoding="utf-8", newline="") as stream:
        return {
            float(row["time [s]"]): float(row["temperature [K]"])
            for row in csv.DictReader(stream)
            if row["probe"] == probe
        }


def _entry(folder: Path) -> dict[str, Any]:
    [path] = (folder / "results").rglob("manifest.json")
    entry: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))["engine"]["co_simulation"]
    return entry


def test_two_slabs(tmp_path: Path) -> None:
    """The two halves reach the steady state of three thermal resistances in series."""
    folder = tmp_path / "two_slabs"
    shutil.copytree(EXAMPLES / "two_slabs", folder, ignore=shutil.ignore_patterns("results"))
    steel, aluminium = folder / "steel", folder / "aluminium"
    _together({steel: [OMPHYS], aluminium: [OMPHYS]})

    flux = (380.0 - 290.0) / (0.01 / 15.0 + 0.01 / 40.0 + 1.0 / 2000.0)
    joint = 380.0 - flux * 0.01 / 15.0
    cold = 290.0 + flux / 2000.0
    given, taken = _series(aluminium, "joint"), _series(steel, "joint")
    print(f"\ntwo_slabs: joint {taken[300.0]:.6f} {given[300.0]:.6f} K, steady {joint:.6f} K")
    print(f"cold face {_series(aluminium, 'cold_face')[300.0]:.6f} K, steady {cold:.6f} K")
    assert taken[300.0] == pytest.approx(joint, abs=0.01)
    assert _series(aluminium, "cold_face")[300.0] == pytest.approx(cold, abs=0.01)
    for instant, temperature in taken.items():  # the joint has one temperature
        assert temperature == pytest.approx(given[instant], abs=1e-3)
    for half in (steel, aluminium):
        assert _entry(half)["windows_at_max_iterations"] == 0


class Tank:
    """Exact solution of ``stirred_tank`` (see the module)."""

    biot = 2000.0 * 0.01 / 15.0
    ratio = 0.8 * 4180.0 / (8000.0 * 500.0 * 0.01 * 0.04)
    plate, water = 363.15, 293.15
    rate = 15.0 / (8000.0 * 500.0) / 0.01**2

    def __init__(self, terms: int = 60) -> None:
        """Find the eigenvalues: one in each interval ((n - 1) pi, n pi)."""
        self.final = (self.plate + self.ratio * self.water) / (1.0 + self.ratio)
        self.terms = []
        for n in range(1, terms + 1):
            low, high = (n - 1) * math.pi + 1e-9, n * math.pi - 1e-9
            sign = self._equation(low) > 0
            assert sign != (self._equation(high) > 0)
            for _ in range(80):
                middle = 0.5 * (low + high)
                if (self._equation(middle) > 0) == sign:
                    low = middle
                else:
                    high = middle
            root = 0.5 * (low + high)
            fluid = -math.sin(root) / (self.ratio * root)
            norm = 0.5 + math.sin(2 * root) / (4 * root) + self.ratio * fluid**2
            start = self.plate * math.sin(root) / root + self.ratio * fluid * self.water
            self.terms.append((root, fluid, start / norm))

    def _equation(self, root: float) -> float:
        fluid = -math.sin(root) / (self.ratio * root)
        return root * math.sin(root) - self.biot * (math.cos(root) - fluid)

    def of_plate(self, place: float, time: float) -> float:
        """Temperature (K) at ``x = place L`` of the plate."""
        return self.final + sum(
            c * math.cos(root * place) * math.exp(-(root**2) * self.rate * time)
            for root, _, c in self.terms
        )

    def of_water(self, time: float) -> float:
        """Temperature (K) of the water."""
        return self.final + sum(
            c * b * math.exp(-(root**2) * self.rate * time) for root, b, c in self.terms
        )


def _tank(folder: Path, processes: int) -> tuple[float, float]:
    """Run the example in ``folder``; return the largest errors of plate and water, in K."""
    launch = ["mpirun", "-n", str(processes)] if processes > 1 else []
    _together({folder: [[*launch, *OMPHYS], [sys.executable, "tank.py"]]})
    exact = Tank()
    plate = max(
        abs(value - exact.of_plate(place, time))
        for probe, place in (("middle", 0.0), ("face", 1.0))
        for time, value in _series(folder, probe).items()
        if time > 0.0
    )
    with (folder / "water.csv").open(encoding="utf-8", newline="") as stream:
        water = {float(r["time [s]"]): float(r["temperature [K]"]) for r in csv.DictReader(stream)}
    assert _entry(folder)["windows_at_max_iterations"] == 0
    return plate, max(abs(v - exact.of_water(t)) for t, v in water.items())


def test_exact_solution_of_the_tank() -> None:
    """The series starts at the initial temperatures and ends at the energy balance."""
    exact = Tank(terms=400)
    assert exact.of_plate(0.0, 0.0) == pytest.approx(Tank.plate, abs=0.5)
    assert exact.of_water(0.0) == pytest.approx(Tank.water, abs=0.5)
    assert exact.of_plate(0.3, 1e4) == pytest.approx(exact.final)
    now = 7.0  # what the plate lost is what the water took
    mean = exact.final + sum(
        c * math.sin(root) / root * math.exp(-(root**2) * exact.rate * now)
        for root, _, c in exact.terms
    )
    lost, taken = Tank.plate - mean, exact.ratio * (exact.of_water(now) - Tank.water)
    assert taken == pytest.approx(lost, rel=1e-9)


@pytest.mark.parametrize(
    ("scheme", "processes", "limits"),
    [
        ("crank_nicolson", 1, (0.035, 0.022)),  # as the example is written
        ("crank_nicolson", 2, (0.035, 0.022)),
        ("backward_euler", 1, (0.5, 0.12)),
    ],
)
def test_stirred_tank(
    tmp_path: Path, scheme: str, processes: int, limits: tuple[float, float]
) -> None:
    """The plate and the water, 70 K apart at the start, follow the exact solution."""
    folder = tmp_path / "stirred_tank"
    shutil.copytree(EXAMPLES / "stirred_tank", folder, ignore=shutil.ignore_patterns("results"))
    model = folder / "model.yaml"
    text = model.read_text(encoding="utf-8")
    assert text.count("scheme: crank_nicolson") == 1
    model.write_text(text.replace("scheme: crank_nicolson", f"scheme: {scheme}"), encoding="utf-8")
    plate, water = _tank(folder, processes)
    print(f"\nstirred_tank, {scheme}, {processes}: plate {plate:.6e} K, water {water:.6e} K")
    assert plate < limits[0]
    assert water < limits[1]
