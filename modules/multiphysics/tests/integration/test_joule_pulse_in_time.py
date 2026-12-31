"""A voltage pulse shorter than the output interval, in a coupled group with adaptive steps.

An insulated bar with sigma E^2 / (rho c) = 100 K/s while the voltage is on, for 1 s within
100 s: the mean rises by 100 K. The voltage belongs to the potential, which has no time
derivative; the steps are those of the group.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: NAME
geometry:
  space: 1d
  regions: [bar]
  boundaries: [low, high]
  source: {primitive: interval, size: [1 m], sides: {low: xmin, high: xmax}}
mesh: {max_size: 0.1 m}
materials:
  m:
    regions: bar
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
      electrical_conductivity: 1 S/m
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: ground, boundaries: low}
      - type: electric_potential
        boundaries: high
        electric_potential:
          table: {time: [0 s, 14 s, 15 s], value: [0 V, 10 kV, 0 V]}
          interpolation: previous
  heat:
    type: heat_transfer
    initial: {temperature: 300 K}
couplings:
  joule: {type: joule_heating, physics: {electric: electric, heat: heat}}
studies:
  main:
    coupling_strategy: STRATEGY
    steps:
      - type: transient
        span: {end: 100 s, step: STEP}
        ADAPTIVE
output:
  formats: []
  region_integrals: {mean: {expression: temperature, operation: mean, physics: heat}}
"""


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
@pytest.mark.parametrize("adaptive", [True, False])
def test_a_voltage_pulse(
    write_model: Callable[[str, str], Path], shared_dir: Path, strategy: str, adaptive: bool
) -> None:
    name = f"pulse_{strategy}_{adaptive}"
    text = MODEL.replace("NAME", name).replace("STRATEGY", strategy)
    text = text.replace("STEP", "100 s" if adaptive else "10 s")
    text = text.replace("ADAPTIVE", "adaptive: {absolute_tolerance: 1 mK}" if adaptive else "")
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    mean = [q.value for q in report.result.region_quantities if q.name == "mean"][-1]
    notes = report.result.info.get("notes", [])
    if adaptive:
        assert mean == pytest.approx(400, abs=0.1)
        assert not notes
    else:
        assert mean == pytest.approx(300, abs=1e-6)
        assert any("electric_potential: the time step of 10 s is too long" in n for n in notes)
