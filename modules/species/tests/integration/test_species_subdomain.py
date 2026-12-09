"""Species transport on part of the regions, on a sub-mesh (ADR 0025); serial and ``mpirun -n 2``.

Three layers in 1D, the species only in the middle one, with fixed
concentrations on its two interfaces (one-sided for the physics) and a uniform
source: c = c1 + (c2 - c1) s / L + R s (L - s) / (2 D), exact with P2; the molar
flows through the two interfaces add up to the production R L.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

D, R, C1, C2, START, LENGTH = 1e-9, 1e-3, 2.0, 1.0, 0.010, 0.020  # SI

MODEL = """\
schema_version: 1
name: species_sub
geometry:
  space: 1d
  regions: [a, gel, c]
  boundaries: [start, end]
  interfaces:
    inlet: {between: [a, gel]}
    outlet: {between: [gel, c]}
  source:
    primitive: interval
    layers: {a: 10 mm, gel: 20 mm, c: 30 mm}
    sides: {start: xmin, end: xmax}
mesh: {max_size: 2 mm}
materials:
  gel: {regions: gel, properties: {diffusivity: 1e-9 m^2/s}}
  wall: {regions: [a, c], properties: {thermal_conductivity: 1 W/(m*K)}}
physics:
  species:
    type: species_transport
    regions: [gel]
    discretization: {degree: 2}
    boundary_conditions:
      - {type: concentration, boundaries: inlet, concentration: 2 mol/m^3}
      - {type: concentration, boundaries: outlet, concentration: 1 mol/m^3}
    sources:
      - {type: species_source, production_rate: 1e-3 mol/(m^3*s)}
studies:
  main: {steps: [{type: stationary}]}
probes:
  inside: {line: {from: [10 mm], to: [30 mm], points: 9}}
"""


def _exact(x: float) -> float:
    s = x - START
    return C1 + (C2 - C1) * s / LENGTH + R * s * (LENGTH - s) / (2 * D)


def test_species_in_the_middle_layer_only(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    report = run(write_model("species_sub", MODEL), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    for row in probe_rows(shared_dir / "out" / "main_species_probes.csv"):
        x = float(row["x [m]"])
        assert float(row["concentration [mol/m**3]"]) == pytest.approx(_exact(x), rel=1e-9)
    flows = {q.boundary: q.value for q in report.result.boundary_quantities}
    assert set(flows) == {"inlet", "outlet"}
    assert flows["inlet"] + flows["outlet"] == pytest.approx(R * LENGTH, rel=1e-9)
    [entry] = report.manifest["engine"]["subdomains"]
    assert entry["regions"] == ["gel"]
