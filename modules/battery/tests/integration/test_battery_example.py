"""The example ``examples/multiphysics/battery_discharge`` runs as its README says.

Its energy: the heat of the cell is stored, with a heat capacity in a table of the temperature,
or lost at the surface.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.battery

pytest.importorskip("pybamm")

EXAMPLE = Path(__file__).parents[4] / "examples" / "multiphysics" / "battery_discharge"


RHO, VOLUME = 2820.0, math.pi * 0.0105**2 * 0.07  # kg/m^3, m^3
CELSIUS = (15.0, 25.0, 35.0, 45.0, 55.0, 65.0)
HEAT_CAPACITY = (734.0, 773.0, 812.0, 849.0, 885.0, 918.0)  # J/(kg*K)


def _enthalpy(kelvin: float) -> float:
    """Heat stored in the cell above 15 degC, in J: the integral of the table of the model."""
    total, now = 0.0, kelvin - 273.15
    for (a, b), (ca, cb) in zip(pairwise(CELSIUS), pairwise(HEAT_CAPACITY), strict=True):
        if now > a:
            top = min(now, b)
            total += (top - a) * (ca + (cb - ca) * (top - a) / (b - a) / 2)
    return RHO * VOLUME * total


def test_the_discharge_ends_at_the_voltage_limit(run_cell: Callable[..., Any]) -> None:
    from mpi4py import MPI

    result = run_cell((EXAMPLE / "model.yaml").read_text(encoding="utf-8"))
    table, entry = result.tables["lg_m50"], result.exchange["cells"]["lg_m50"]
    lost = 0.0
    if MPI.COMM_WORLD.rank == 0:
        path = result.folder / "discharge_heat_boundaries.csv"
        with path.open(encoding="utf-8", newline="") as stream:
            rows = [r for r in csv.DictReader(stream) if r["quantity"] == "heat_flow"]
        intervals = {float(r["output [s]"]): float(r["interval [s]"]) for r in rows}
        print(f"rows {len(rows)}, intervals {sorted(set(intervals.values()))}")
        lost = sum(float(r["value"]) * float(r["interval [s]"]) for r in rows)
    lost = abs(MPI.COMM_WORLD.bcast(lost, root=0))
    probes = {p["probe"]: p["value"] - 273.15 for p in result.report.manifest["probes"]}
    difference = entry["largest_temperature_difference"]
    temperature = table["mean_temperature [K]"]
    given, stored = entry["heat_given_J"], _enthalpy(temperature[-1]) - _enthalpy(temperature[0])
    print(f"{result.exchange['stopped']}; {probes} degC; {difference}")
    print(f"given {given:.2f} J, stored {stored:.2f} J, lost {lost:.2f} J")
    assert result.exchange["stopped"]["limit"] == "minimum voltage"
    assert table["voltage [V]"][-1] == pytest.approx(2.5, abs=1e-6)
    # The numbers of the README.
    assert table["time [s]"][-1] == pytest.approx(3371, abs=2)
    assert probes["surface"] == pytest.approx(47.3, abs=0.1)
    assert probes["centre"] == pytest.approx(48.2, abs=0.1)
    assert difference["value_K"] == pytest.approx(1.11, abs=0.02)
    # Backward Euler with a heat capacity that changes along each step: first order, not exact.
    assert given == pytest.approx(stored + lost, rel=1e-3)
