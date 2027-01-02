"""``output.boundary_integrals`` (ADR 0093) of physics solved together; serial and two processes.

Two bars in series under a voltage with an electrical contact between them, heated by the current:
the potential jumps by ``J R_c`` at the contact, and on each side its slope is ``J/sigma`` of that
bar. The heat reads the fields of both physics on the same face.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run, validate

pytestmark = pytest.mark.integration

S_1, S_2, R_C, U = 5000.0, 1000.0, 1.0e-5, 0.1
J = U / (0.01 / S_1 + R_C + 0.02 / S_2)

MODEL = """\
schema_version: 1
name: bars
geometry:
  space: 1d
  regions: [first, second]
  boundaries: [terminal, earth]
  interfaces:
    joint: {between: [first, second]}
  source:
    primitive: interval
    layers: {first: 10 mm, second: 20 mm}
    sides: {terminal: xmin, earth: xmax}
mesh: {max_size: 2.5 mm}
materials:
  m1:
    regions: first
    properties: {electrical_conductivity: 5000 S/m, thermal_conductivity: 20 W/(m*K)}
  m2:
    regions: second
    properties: {electrical_conductivity: 1000 S/m, thermal_conductivity: 5 W/(m*K)}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: terminal, electric_potential: 0.1 V}
      - {type: ground, boundaries: earth}
      - {type: electrical_contact, boundaries: joint, contact_resistance: 1e-5 ohm*m^2}
  heat:
    type: heat_transfer
    discretization: {degree: 2}
    boundary_conditions:
      - {type: temperature, boundaries: [terminal, earth], temperature: 300 K}
couplings:
  joule: {type: joule_heating, physics: {electric: electric, heat: heat}}
studies:
  main: {steps: [{type: stationary}]}
output:
  formats: []
  boundary_integrals:
    v1: {expression: electric_potential, boundaries: joint, side: first, operation: mean}
    v2: {expression: electric_potential, boundaries: joint, side: second, operation: max}
    e1: {expression: "norm(grad(electric_potential))", boundaries: joint, side: first}
    e2: {expression: "norm(grad(electric_potential))", boundaries: joint, side: second,
         operation: min}
    both:
      expression: "temperature*electric_potential"
      boundaries: [terminal, earth]
      physics: heat
"""


def test_each_side_of_a_contact(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    report = run(write_model("bars", MODEL), shared_dir / "bars")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    found = {
        (q.name, q.boundary): q.value
        for q in report.result.boundary_quantities
        if q.physics == "electric" or q.name == "both"
    }
    assert found["v1", "joint"] == pytest.approx(U - J * 0.01 / S_1, rel=1e-9)
    assert found["v2", "joint"] == pytest.approx(J * 0.02 / S_2, rel=1e-9)
    assert found["e1", "joint"] == pytest.approx(J / S_1, rel=1e-8)
    assert found["e2", "joint"] == pytest.approx(J / S_2, rel=1e-8)
    assert found["both", "terminal"] == pytest.approx(300 * U, rel=1e-9)
    assert found["both", "earth"] == pytest.approx(0.0, abs=1e-9)


def test_refused_on_a_field_that_jumps_solved_on_its_own(
    write_model: Callable[[str, str], Path],
) -> None:
    text = MODEL.replace("{type: stationary}", "{type: stationary, physics: [electric]}")
    report = validate(write_model("alone", text))
    assert "are not evaluated on a field that jumps" in " ".join(map(str, report.problems))
