"""A conductivity tabulated in the temperature of another physics, no coupling (ADR 0018).

A bar whose ends are held at T_a and T_b (no source): T is linear in x. The
electric conductivity is a linear table in T, so sigma is linear in x, from
sigma_a to sigma_b, and the bar is a series of conductances:
j = U (sigma_b - sigma_a) / (L ln(sigma_b / sigma_a)). Solved in one step (the
temperature first, then the potential that reads it) and in two steps (the
second reads the temperature of the first, held). ``mpirun -n 2`` holds.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

L, U = 0.1, 0.01  # m, V
SIGMA_A, SIGMA_B = 1.0e6, 0.6e6  # S/m at 300 K and 400 K

MODEL = """\
schema_version: 1
name: sigma_of_t
geometry:
  space: 1d
  regions: [bar]
  boundaries: [hot, cold]
  source: {{primitive: interval, size: [10 cm], sides: {{cold: xmin, hot: xmax}}}}
mesh: {{max_size: 2 mm}}
materials:
  m:
    regions: bar
    properties:
      thermal_conductivity: 50 W/(m*K)
      electrical_conductivity:
        table: {{temperature: [300 K, 400 K], value: [1e6 S/m, 6e5 S/m]}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: cold, temperature: 300 K}}
      - {{type: temperature, boundaries: hot, temperature: 400 K}}
  electric:
    type: electric_currents
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: cold, electric_potential: 0.01 V}}
      - {{type: ground, boundaries: hot}}
studies:
  main:
    steps:
{steps}
"""

STEPS = {
    "one_step": "      - {type: stationary}",
    "two_steps": "      - {type: stationary, physics: [heat]}\n"
    "      - {type: stationary, physics: [electric]}",
}


@pytest.mark.parametrize("layout", sorted(STEPS))
def test_conductivity_reads_the_temperature(
    layout: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    out = shared_dir / layout
    report = run(write_model(layout, MODEL.format(steps=STEPS[layout])), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    currents = {
        q.boundary: q.value
        for q in report.result.boundary_quantities
        if q.physics == "electric" and q.name == "current"
    }
    expected = U * (SIGMA_B - SIGMA_A) / (L * math.log(SIGMA_B / SIGMA_A))
    print(f"sigma(T) {layout}: current {currents['hot']:.6f} A/m^2, exact {expected:.6f}")
    # P1 temperature (exact, linear) and P2 potential: sigma is linear in x, so V is a log.
    assert currents["hot"] == pytest.approx(expected, rel=1e-6)
    assert currents["cold"] == pytest.approx(-expected, rel=1e-6)
