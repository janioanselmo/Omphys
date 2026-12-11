"""Joule heating averaged over a pulse cycle: ``duty_factor`` (ADR 0039; CLAUDE.md, rule 6).

The wire of ``test_joule_analytic`` (radius R, length L, a voltage U between its
ends, its surface at T_s, ends insulated) with a duty factor D: the mean source
is D sigma (U/L)^2, so T(r) = T_s + D q (R^2 - r^2) / (4 k), and the reported
Joule power is D U I. D is given as the pulse width times the repetition rate,
``100 us * 1 kHz`` = 0.1, and as an expression in time (a stationary step reads
it at t = 0). The run is checked under ``mpirun -n 2`` too.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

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
    sides: {{terminal: ymin, ground_end: ymax, surface: xmax}}
mesh: {{max_size: 0.25 mm}}
materials:
  m:
    regions: wire
    properties: {{electrical_conductivity: 1e6 S/m, thermal_conductivity: 50 W/(m*K)}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: terminal, electric_potential: 0.05 V}}
      - {{type: ground, boundaries: ground_end}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: surface, temperature: 300 K}}
couplings:
  joule:
    type: joule_heating
    physics: {{electric: electric, heat: heat}}
    duty_factor: {duty}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  axis: {{point: [0 mm, 2.5 cm]}}
  half: {{point: [0.5 mm, 2.5 cm]}}
"""


def _temperature(r: float, duty: float) -> float:
    q = SIGMA * (U / L) ** 2
    return TS + duty * q * (R**2 - r**2) / (4 * K)


@pytest.mark.parametrize(
    ("name", "duty", "value"),
    [
        ("product", "100 us * 1 kHz", 0.1),
        ("expression", '{expression: "0.25 + 0.5*t/1[s]"}', 0.25),
        ("one", "1", 1.0),
    ],
)
def test_duty_factor_scales_the_mean_joule_source(
    name: str,
    duty: str,
    value: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    out = shared_dir / f"wire_{name}"
    report = run(write_model(f"wire_{name}", WIRE.format(duty=duty)), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    rows = {r["probe"]: r for r in probe_rows(out / "main_heat_probes.csv")}
    axis = float(rows["axis"]["temperature [K]"])
    half = float(rows["half"]["temperature [K]"])
    print(f"wire D = {value}: T(0) {axis:.12f} K (exact {_temperature(0, value):.12f})")
    assert axis == pytest.approx(_temperature(0.0, value), abs=1e-9)
    assert half == pytest.approx(_temperature(R / 2, value), abs=1e-9)
    [entry] = report.result.info["coupling"]
    power = {q["region"]: q["value"] for q in entry["quantities"] if q["name"] == "joule_power"}
    current = U * SIGMA * math.pi * R**2 / L
    assert power[None] == pytest.approx(value * U * current, rel=1e-9)


def test_a_duty_factor_above_one_is_refused(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report = run(write_model("wire_above", WIRE.format(duty="1.5")), shared_dir / "above")
    assert not report.ok
    assert any("duty_factor" in str(p) for p in report.problems)
