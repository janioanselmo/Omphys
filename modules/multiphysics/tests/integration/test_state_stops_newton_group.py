"""Newton's method of a coupled group names the state variable that explains it (ADR 0042).

A slab as in ``test_heat_state_stops_newton.py`` of ``omphys-heat``, whose heat and a species read
each other. On four cells the dose that heat carries is negative between its nodes.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: group
geometry:
  space: 1d
  regions: [slab]
  boundaries: [cool, hot]
  source: {{primitive: interval, size: [10 mm], sides: {{cool: xmin, hot: xmax}}}}
mesh: {{max_size: 2.5 mm}}
materials:
  tissue:
    regions: slab
    properties:
      thermal_conductivity: 0.469 W/(m*K)
      density: 1079 kg/m^3
      heat_capacity: 3540 J/(kg*K)
      diffusivity: 1e-7 m^2/s
state_variables:
  dose:
    physics: heat
    initial: 0
    rate: "7.39e39[1/s]*exp(-30995[K]/temperature)"
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    sources:
      - type: heat_source
        power_density:
          expression: "-58730[W/(m^3*K)]*exp(-dose)*(temperature - 310.15[K]) + c*1[W/mol]"
    boundary_conditions:
      - {{type: temperature, boundaries: cool, temperature: 310.15 K}}
      - {{type: temperature, boundaries: hot, temperature: 368.15 K}}
    initial: {{temperature: {{expression: "310.15[K] + 5800[K/m]*x"}}}}
  species:
    type: species_transport
    field: c
    discretization: {{degree: 2}}
    sources:
      - type: species_source
        production_rate: {{expression: "1e-6[mol/(m^3*s*K)]*(temperature - 310.15[K])"}}
    boundary_conditions:
      - {{type: concentration, boundaries: cool, concentration: 0 mol/m^3}}
    initial: {{c: 0 mol/m^3}}
studies:
  main:
    coupling_strategy: {strategy}
    steps:
      - {{type: transient, span: {{end: 120 s, step: 5 s}}, scheme: crank_nicolson}}
output: {{formats: []}}
"""


@pytest.mark.parametrize("strategy", ["monolithic", "segregated"])
def test_the_dose_is_named_once(
    strategy: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report = run(write_model("group", MODEL.format(strategy=strategy)), shared_dir / strategy)
    assert not report.ok
    said = " ".join(str(p) for p in report.problems)
    print(said)
    assert "coupled physics heat, species" in said and "Newton's method" in said
    assert said.count("State variable dose (physics heat)") == 1
    assert "negative between them, down to -" in said
