"""Electric currents on part of the regions, on a sub-mesh (ADR 0025); serial and ``mpirun -n 2``.

Three layers in 1D; the currents flow in the middle one only (the outer layers
are insulators, with no electrical conductivity in their material). The
potential is fixed on the two interfaces of the middle layer, which are
one-sided interfaces for the physics (outer faces for it, answer 4): the
current is ``sigma U / L`` (A/m^2), in through the fixed potential and out
through the ground, and the potential is linear in the layer (exact with P1).
Probes in the insulators get no value.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

SIGMA, U, START, LENGTH = 2.0e3, 5.0, 0.010, 0.020  # S/m, V, m, m

MODEL = """\
schema_version: 1
name: electric_sub
geometry:
  space: 1d
  regions: [left_insulator, conductor, right_insulator]
  boundaries: [start, end]
  interfaces:
    anode: {between: [left_insulator, conductor]}
    cathode: {between: [conductor, right_insulator]}
  source:
    primitive: interval
    layers: {left_insulator: 10 mm, conductor: 20 mm, right_insulator: 30 mm}
    sides: {start: xmin, end: xmax}
mesh: {max_size: 2 mm}
materials:
  metal: {regions: conductor, properties: {electrical_conductivity: 2000 S/m}}
  plastic:  # no electrical conductivity: the physics does not apply here
    regions: [left_insulator, right_insulator]
    properties: {thermal_conductivity: 0.2 W/(m*K)}
physics:
  electric:
    type: electric_currents
    regions: [conductor]
    boundary_conditions:
      - {type: electric_potential, boundaries: anode, electric_potential: 5 V}
      - {type: ground, boundaries: cathode}
studies:
  main: {steps: [{type: stationary}]}
probes:
  across: {line: {from: [0 mm], to: [60 mm], points: 13}}
"""


def test_current_through_the_middle_layer_only(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    report = run(write_model("electric_sub", MODEL), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    current = SIGMA * U / LENGTH
    flows = {q.boundary: q.value for q in report.result.boundary_quantities}
    assert flows == {
        "anode": pytest.approx(-current, rel=1e-10),
        "cathode": pytest.approx(current, rel=1e-10),
    }
    [field] = [f for f in report.result.fields if f.name == "electric_potential"]
    assert (field.minimum, field.maximum) == (pytest.approx(0.0, abs=1e-12), pytest.approx(U))
    for row in probe_rows(shared_dir / "out" / "main_electric_probes.csv"):
        x = float(row["x [m]"])
        value = row["electric_potential [V]"]
        if START - 1e-12 <= x <= START + LENGTH + 1e-12:
            assert float(value) == pytest.approx(U * (1 - (x - START) / LENGTH), abs=1e-10)
        else:
            assert value == ""
    [entry] = report.manifest["engine"]["subdomains"]
    assert entry["regions"] == ["conductor"]
    assert entry["cut_area"] == pytest.approx(0.0, abs=1e-12)
    assert set(entry["one_sided_interfaces"]) == {"anode", "cathode"}
