"""Region series and region integrals at every output instant (ADR 0041; CLAUDE.md, rule 6).

- **Heated bar** (1D, insulated, uniform source q, rho c_p = 1 J/(m^3 K), two
  layers): T(t) = T0 + q t / (rho c_p) everywhere, exact for P1 and backward
  Euler. At every instant written, ``<stem>_regions.csv`` holds
  ``temperature_min = max = mean`` = T(t) per layer, the stored energy
  ``integral rho c_p (T - T0) dx`` = q t L per unit cross-section (W/m^2 * s =
  J/m^2), and ``T - T0 - q t / (rho c_p)``, whose mean is 0 only if ``t`` is the
  instant written. The manifest keeps the values of the last instant.
- **Joule-heated wire** (2d_axisymmetric, the wire of ``test_joule_duty_factor``):
  ``integral sigma norm(grad(V))^2 dx`` (evaluated with the electric physics, the
  only one it reads) is U I; the mean temperature rise, with the weight 2 pi r, is
  q R^2 / (8 k); and an integral evaluated with the heat physics (a coupled
  member) reads the electric field it sees: mean of T |grad V| = (U/L) mean T.

Each check holds under ``mpirun -n 2``.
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

Q, T0, LENGTH = 2.0, 300.0, 0.3  # W/m^3, K, m

BAR = """\
schema_version: 1
name: bar
geometry:
  space: 1d
  regions: [left_part, right_part]
  boundaries: [left, right]
  source:
    primitive: interval
    layers: {left_part: 10 cm, right_part: 20 cm}
    sides: {left: xmin, right: xmax}
mesh: {max_size: 2 cm}
materials:
  m:
    regions: [left_part, right_part]
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    sources: [{type: heat_source, power_density: 2 W/m^3}]
    initial: {temperature: 300 K}
studies:
  main:
    steps:
      - {type: transient, span: {end: 10 s, step: 1 s}, scheme: backward_euler, output_every: 2}
output:
  region_aggregates: [temperature]
  region_integrals:
    stored: {expression: "1[J/(m^3*K)]*(temperature - 300[K])"}
    lag: {expression: "temperature - 300[K] - 2[K/s]*t", operation: mean}
"""


def _rows(path: Path) -> list[dict[str, str]]:
    """Rows of a CSV file read on rank 0, given to every process."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    found: list[dict[str, str]] = comm.bcast(rows, root=0)
    return found


def _quantities(report: Any) -> dict[tuple[str, str | None], Any]:
    assert report.result is not None
    return {(q.name, q.region): q for q in report.result.region_quantities}


def test_a_heated_bar_has_its_series_at_every_output_instant(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    out = shared_dir / "bar"
    report = run(write_model("bar", BAR), out)
    assert report.ok, [str(p) for p in report.problems]
    rows = _rows(out / "main_heat_regions.csv")
    times = sorted({float(r["time [s]"]) for r in rows})
    assert times == pytest.approx([0.0, 2.0, 4.0, 6.0, 8.0, 10.0])
    for row in rows:
        t, name, value = float(row["time [s]"]), row["quantity"], float(row["value"])
        if name.startswith("temperature_"):
            assert row["unit"] == "K"
            assert value == pytest.approx(T0 + Q * t, rel=1e-9), row
        elif name == "stored":
            assert row["unit"] == "N/m"  # J/m^2: si_symbol reads this dimension as N/m
            size = {"left_part": 0.1, "right_part": 0.2, "": LENGTH}[row["region"]]
            assert value == pytest.approx(Q * t * size, rel=1e-9, abs=1e-12), row
        else:
            assert name == "lag"
            assert value == pytest.approx(0.0, abs=1e-9), row
    regions = {r["region"] for r in rows}
    assert regions == {"left_part", "right_part", ""}
    found = _quantities(report)
    assert found["temperature_max", "right_part"].value == pytest.approx(T0 + 10 * Q)
    assert found["temperature_max", "right_part"].time == pytest.approx(10.0)
    assert found["stored", None].value == pytest.approx(10 * Q * LENGTH, rel=1e-9)
    assert found["stored", None].unit == "N/m"
    assert any(str(f).endswith("main_heat_regions.csv") for f in report.manifest["files"])


SIGMA, K = 1.0e6, 50.0  # S/m, W/(m K)
R, L, U, TS = 1.0e-3, 0.05, 0.05, 300.0  # m, m, V, K

WIRE = """\
schema_version: 1
name: wire
geometry:
  space: 2d_axisymmetric
  regions: [wire]
  boundaries: [terminal, ground_end, surface]
  source:
    primitive: rectangle
    size: [1 mm, 5 cm]
    sides: {terminal: ymin, ground_end: ymax, surface: xmax}
mesh: {max_size: 0.25 mm}
materials:
  m:
    regions: wire
    properties: {electrical_conductivity: 1e6 S/m, thermal_conductivity: 50 W/(m*K)}
physics:
  electric:
    type: electric_currents
    discretization: {degree: 2}
    boundary_conditions:
      - {type: electric_potential, boundaries: terminal, electric_potential: 0.05 V}
      - {type: ground, boundaries: ground_end}
  heat:
    type: heat_transfer
    discretization: {degree: 2}
    boundary_conditions:
      - {type: temperature, boundaries: surface, temperature: 300 K}
couplings:
  joule:
    type: joule_heating
    physics: {electric: electric, heat: heat}
studies:
  main: {steps: [{type: stationary}]}
output:
  region_integrals:
    dissipated: {expression: "1e6[S/m]*norm(grad(electric_potential))^2"}
    rise: {expression: "temperature - 300[K]", operation: mean}
    weighted:
      expression: "temperature*norm(grad(electric_potential))"
      operation: mean
      physics: heat
"""


def test_integrals_of_a_joule_heated_wire(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    out = shared_dir / "wire"
    report = run(write_model("wire_series", WIRE), out)
    assert report.ok, [str(p) for p in report.problems]
    found = _quantities(report)
    current = U * SIGMA * math.pi * R**2 / L
    q = SIGMA * (U / L) ** 2
    rise = q * R**2 / (8 * K)
    print(
        f"wire: dissipated {found['dissipated', None].value!r} W (exact {U * current!r}), "
        f"rise {found['rise', None].value!r} K (exact {rise!r})"
    )
    assert found["dissipated", "wire"].value == pytest.approx(U * current, rel=1e-9)
    assert found["dissipated", None].unit == "W"
    assert found["dissipated", None].time is None
    assert found["rise", None].value == pytest.approx(rise, rel=1e-9)
    assert found["rise", None].unit == "K"
    assert found["weighted", None].value == pytest.approx((U / L) * (TS + rise), rel=1e-9)
    assert found["weighted", None].physics == "heat"
    assert found["dissipated", None].physics == "electric"
    assert (out / "main_electric_regions.csv").exists()
    assert (out / "main_heat_regions.csv").exists()
