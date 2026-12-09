"""Joule heating with physics on part of the regions (ADR 0025); serial and ``mpirun -n 2``.

- Electric and heat on the same regions (the middle layer of a 1D wall) share
  one sub-mesh, so they couple as on a whole mesh: a uniform current
  ``j = sigma U / L``, a uniform source ``q = sigma (U / L)^2`` and, with both
  ends at T_s, ``T = T_s + q s (L - s) / (2 k)``, exact with P2; the Joule power
  is ``U j``.
- Electric on the middle layer only and heat everywhere: a coupling across
  meshes (ADR 0025, PR 3); with both ends at T_s the profile is quadratic in
  the wire and linear outside, exact with P2.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

SIGMA, K, U, TS, START, LENGTH = 1.0e4, 20.0, 0.1, 300.0, 0.010, 0.020  # SI

MODEL = """\
schema_version: 1
name: joule_sub
geometry:
  space: 1d
  regions: [a, wire, c]
  boundaries: [start, end]
  interfaces:
    plus: {{between: [a, wire]}}
    minus: {{between: [wire, c]}}
  source:
    primitive: interval
    layers: {{a: 10 mm, wire: 20 mm, c: 30 mm}}
    sides: {{start: xmin, end: xmax}}
mesh: {{max_size: 2 mm}}
materials:
  metal:
    regions: wire
    properties: {{electrical_conductivity: 1e4 S/m, thermal_conductivity: 20 W/(m*K)}}
  plastic: {{regions: [a, c], properties: {{thermal_conductivity: 0.2 W/(m*K)}}}}
physics:
  electric:
    type: electric_currents
    regions: [wire]
    boundary_conditions:
      - {{type: electric_potential, boundaries: plus, electric_potential: 0.1 V}}
      - {{type: ground, boundaries: minus}}
  heat:
    type: heat_transfer
{heat_regions}    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: {held}, temperature: 300 K}}
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  wire: {{line: {{from: [10 mm], to: [30 mm], points: 11}}}}
"""


def _temperature(x: float) -> float:
    q = SIGMA * (U / LENGTH) ** 2
    s = x - START
    return TS + q * s * (LENGTH - s) / (2 * K)


def test_electric_and_heat_on_the_same_regions(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    text = MODEL.format(heat_regions="    regions: [wire]\n", held="[plus, minus]")
    report = run(write_model("joule_sub", text), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    for row in probe_rows(shared_dir / "out" / "main_heat_probes.csv"):
        x = float(row["x [m]"])
        assert float(row["temperature [K]"]) == pytest.approx(_temperature(x), abs=1e-9)
    [entry] = report.manifest["engine"]["coupling"]
    [power] = [q for q in entry["quantities"] if q["region"] is None]
    assert power["value"] == pytest.approx(U * SIGMA * U / LENGTH, rel=1e-9)
    regions = {e["physics"]: e["regions"] for e in report.manifest["engine"]["subdomains"]}
    assert regions == {"electric": ["wire"], "heat": ["wire"]}


def _layered_temperature(x: float) -> float:
    """Heat on the three layers, the source in the wire only, both ends at T_s.

    In ``a`` the temperature is ``T_s + A x``, in ``c`` ``T_s + C (end - x)``, in
    the wire ``T_1 + B s - q s^2 / (2 k)``; continuity of T and of the flux at
    both interfaces gives ``A``, ``B``, ``C`` and ``T_1``.
    """
    q = SIGMA * (U / LENGTH) ** 2
    k_out = 0.2
    la, lc = START, 0.060 - START - LENGTH
    # Unknowns A, B, C (T_1 = T_s + A la): flux at the start of the wire, flux and
    # temperature at its end.
    a_ = np.array(
        [
            [k_out, -K, 0.0],
            [0.0, K, k_out],
            [la, LENGTH, -lc],
        ]
    )
    b_ = np.array([0.0, q * LENGTH, q * LENGTH**2 / (2 * K)])
    first, slope, last = np.linalg.solve(a_, b_)
    if x <= START:
        return TS + first * x
    if x >= START + LENGTH:
        return TS + last * (0.060 - x)
    s = x - START
    return TS + first * la + slope * s - q * s**2 / (2 * K)


def test_electric_on_the_wire_heat_everywhere(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """Coupling across meshes (ADR 0025, PR 3): V on the wire's sub-mesh, T on the whole mesh.

    The Joule source of the potential on the sub-mesh heats the whole-mesh
    temperature; P2 holds the piecewise quadratic profile exactly.
    """
    text = MODEL.format(heat_regions="", held="[start, end]")
    out = shared_dir / "across"
    report = run(write_model("joule_across", text), out)
    assert report.ok, [str(p) for p in report.problems]
    rows = probe_rows(out / "main_heat_probes.csv")
    assert rows
    for row in rows:
        x = float(row["x [m]"])
        assert float(row["temperature [K]"]) == pytest.approx(_layered_temperature(x), abs=1e-9)
    [entry] = report.manifest["engine"]["coupling"]
    [power] = [q for q in entry["quantities"] if q["region"] is None]
    assert power["value"] == pytest.approx(U * SIGMA * U / LENGTH, rel=1e-9)
    regions = {e["physics"]: e["regions"] for e in report.manifest["engine"]["subdomains"]}
    assert regions == {"electric": ["wire"]}
