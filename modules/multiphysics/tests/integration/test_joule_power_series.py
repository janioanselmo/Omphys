"""The Joule power per region at every output instant of a transient step (ADR 0018, ADR 0041).

A 1D bar of two regions with insulated ends for the heat and a constant voltage
U between them heats uniformly: V is linear, the current density is
J(t) = sigma(T(t)) U / L and the power of a region of length l is J(t) U l / L
(W per m^2 of section), so the total is U J(t) at every instant. T(t) is read
from the region series of the same run.

- sigma constant: the power is U J = sigma U^2 / L at every instant, the first
  (initial state) included.
- sigma linear in T (a two-point table): the power follows T(t), so a value
  taken at another instant fails.

The values are exact to round-off, so the same assertions under ``mpirun -n 2``
compare serial and parallel. Both strategies, fixed and adaptive steps.
"""

from __future__ import annotations

import csv
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

U, LENGTHS = 2.0, {"left_part": 0.1, "right_part": 0.2}  # V, m
L = sum(LENGTHS.values())
CONSTANT = "2 S/m"
TABLE = "{table: {temperature: [300 K, 400 K], value: [2 S/m, 4 S/m]}}"

BAR = """\
schema_version: 1
name: bar
geometry:
  space: 1d
  regions: [left_part, right_part]
  boundaries: [low, high]
  source:
    primitive: interval
    layers: {{left_part: 10 cm, right_part: 20 cm}}
    sides: {{low: xmin, high: xmax}}
mesh: {{max_size: 2 cm}}
materials:
  m:
    regions: [left_part, right_part]
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 10 J/(kg*K)
      electrical_conductivity: {sigma}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {{type: electric_potential, boundaries: high, electric_potential: 2 V}}
      - {{type: ground, boundaries: low}}
  heat:
    type: heat_transfer
    initial: {{temperature: 300 K}}
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main:
    steps:
      - type: transient
        scheme: crank_nicolson
        span: {{end: 4 s, step: 0.5 s}}
        output_every: 2
        coupling_strategy: {strategy}
        coupling: {{tolerance: 1e-11, max_iterations: 60}}
        solver: {{relative_tolerance: 1e-12}}
{adaptive}
output:
  region_aggregates: [temperature]
"""


def _temperatures(path: Path) -> dict[float, float]:
    """Mean temperature of the bar at every instant, read on rank 0, on every process."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    found = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            found = {
                float(row["time [s]"]): float(row["value"])
                for row in csv.DictReader(stream)
                if row["quantity"] == "temperature_mean" and not row["region"]
            }
    result: dict[float, float] = comm.bcast(found, root=0)
    return result


@pytest.mark.parametrize(
    ("sigma", "strategy", "adaptive"),
    [
        pytest.param(CONSTANT, "segregated", False, id="constant"),
        pytest.param(TABLE, "segregated", False, id="table-segregated"),
        pytest.param(TABLE, "monolithic", False, id="table-monolithic"),
        pytest.param(TABLE, "segregated", True, id="table-adaptive"),
    ],
)
def test_power_is_voltage_times_current_at_every_output_instant(
    sigma: str,
    strategy: str,
    adaptive: bool,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    name = f"bar_{'c' if sigma == CONSTANT else 't'}_{strategy}_{'a' if adaptive else 'f'}"
    steps = "        adaptive: {tolerance: 1e-3}" if adaptive else ""
    out = shared_dir / name
    text = BAR.format(sigma=sigma, strategy=strategy, adaptive=steps)
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    [entry] = report.result.info["coupling"]
    record = entry["quantity_series"]
    assert record["times_s"] == pytest.approx([0.0, 1.0, 2.0, 3.0, 4.0])
    temperatures = _temperatures(out / "main_heat_regions.csv")
    assert list(temperatures) == pytest.approx(record["times_s"])
    assert temperatures[4.0] > 301.0  # it does heat: the table's power changes in time
    densities = [
        (2.0 if sigma == CONSTANT else 2.0 + 0.02 * (value - 300.0)) * U / L
        for value in temperatures.values()
    ]
    found = {item["region"]: item for item in record["series"]}
    assert set(found) == {*LENGTHS, None}
    for region, item in found.items():
        assert (item["coupling"], item["name"], item["unit"]) == ("joule", "joule_power", "W/m^2")
        share = 1.0 if region is None else LENGTHS[region] / L
        assert item["values"] == pytest.approx([U * j * share for j in densities], rel=1e-9)
    last = {item["region"]: item["value"] for item in entry["quantities"]}
    assert last == {region: item["values"][-1] for region, item in found.items()}
    assert report.manifest["engine"]["coupling"][0]["quantity_series"] == record
