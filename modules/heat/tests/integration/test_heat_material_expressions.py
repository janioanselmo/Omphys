"""Thermal conductivity given as an expression in the material (ADR 0045), on a 1D wall.

Both faces held, ``T(0) = 400 K`` and ``T(L) = 300 K``, ``L = 1 m``, no source:

1. ``k = k0 (1 + x/L)`` (space only, the bilinear form): ``k T' = C``, so
   ``T = T(0) + (C L/k0) ln(1 + x/L)``, ``C = k0 (T(L) - T(0))/(L ln 2)``.
2. ``k = k0 (1 + b (T - T0))`` (the temperature, Newton's residual): the Kirchhoff
   transform ``K(T) = k0 ((T - T0) + b (T - T0)^2/2)`` is linear in ``x``, so
   ``T = T0 + (sqrt(1 + 2 b K/k0) - 1)/b``.

At the probes, P2 and a fine mesh: the closed forms to 1e-6 K and better. Serial
and ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

WALL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [wall]
  boundaries: [hot, cold]
  source: {{primitive: interval, size: [1 m], sides: {{hot: xmin, cold: xmax}}}}
mesh: {{max_size: 0.025 m}}
materials:
  m:
    regions: wall
    properties:
      thermal_conductivity: {{expression: "{k}"}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 400 K}}
      - {{type: temperature, boundaries: cold, temperature: 300 K}}
studies:
  main: {{steps: [{{type: stationary, solver: {{relative_tolerance: 1e-12}}}}]}}
probes:
  a: {{point: [0.3 m]}}
  b: {{point: [0.7 m]}}
"""


def _probes(path: Path) -> list[float]:
    """Temperatures at the probes, read on rank 0 and shared."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    values = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            values = [float(r["temperature [K]"]) for r in csv.DictReader(stream)]
    found: list[float] = comm.bcast(values, root=0)
    return found


def _solve(name: str, k: str, write_model: Callable[[str, str], Path], folder: Path) -> Any:
    out = folder / name
    report = run(write_model(name, WALL.format(name=name, k=k)), out)
    assert report.ok, [str(p) for p in report.problems]
    return report, _probes(out / "main_heat_probes.csv")


def test_a_conductivity_in_space(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report, values = _solve("k_of_x", "2[W/(m*K)]*(1 + x/1[m])", write_model, shared_dir)
    assert "newton_iterations" not in report.manifest["engine"]  # linear: in the bilinear form
    c = 2.0 * (300 - 400) / math.log(2)
    for x, value in zip((0.3, 0.7), values, strict=True):
        assert value == pytest.approx(400 + c / 2.0 * math.log(1 + x), abs=1e-6)


def test_a_conductivity_in_the_temperature(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    k0, b, t0 = 2.0, 0.01, 300.0
    text = "2[W/(m*K)]*(1 + 0.01[1/K]*(temperature - 300[K]))"
    report, values = _solve("k_of_t", text, write_model, shared_dir)
    assert report.manifest["engine"]["newton_iterations"] >= 2

    def kirchhoff(t: float) -> float:
        return k0 * ((t - t0) + b * (t - t0) ** 2 / 2)

    for x, value in zip((0.3, 0.7), values, strict=True):
        k = kirchhoff(400) + (kirchhoff(300) - kirchhoff(400)) * x
        assert value == pytest.approx(t0 + (math.sqrt(1 + 2 * b * k / k0) - 1) / b, abs=1e-8)
