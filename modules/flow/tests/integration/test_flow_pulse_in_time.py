"""A push shorter than the output interval, on a flow with adaptive steps (ADR 0033).

A fluid between two walls that slip, open at both ends, moves as a block: 100 N/m^3 for 1 s on
1000 kg/m^3 leave it at 0.1 m/s, whatever the steps.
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
  space: 2d
  regions: [fluid]
  boundaries: [ends, walls]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {ends: [xmin, xmax], walls: [ymin, ymax]}
mesh: {max_size: 0.5 m}
materials:
  m:
    regions: fluid
    properties: {density: 1000 kg/m^3, dynamic_viscosity: 1 Pa*s}
physics:
  flow:
    type: laminar_flow
    initial: {velocity_x: 0 m/s}
    sources:
      - type: body_force
        force_density_x:
          table:
            time: [0 s, 14 s, 14.1 s, 15 s, 15.1 s]
            value: [0 N/m^3, 0 N/m^3, 100 N/m^3, 100 N/m^3, 0 N/m^3]
    boundary_conditions:
      - {type: slip, boundaries: walls}
      - {type: pressure, boundaries: ends, pressure: 0 Pa}
studies:
  main:
    steps:
      - type: transient
        scheme: SCHEME
        span: {end: 50 s, step: STEP}
        ADAPTIVE
output:
  formats: []
  region_integrals: {speed: {expression: velocity_x, operation: mean, physics: flow}}
"""


@pytest.mark.parametrize("scheme", ["backward_euler", "bdf2"])
@pytest.mark.parametrize("adaptive", [True, False])
def test_a_push(
    write_model: Callable[[str, str], Path], shared_dir: Path, scheme: str, adaptive: bool
) -> None:
    name = f"push_{scheme}_{adaptive}"
    text = MODEL.replace("NAME", name).replace("SCHEME", scheme)
    text = text.replace("STEP", "50 s" if adaptive else "10 s")
    settings = "adaptive: {tolerance: 1e-3, absolute_tolerance: 0.1 mm/s}"
    text = text.replace("ADAPTIVE", settings if adaptive else "")
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    speed = [q.value for q in report.result.region_quantities if q.name == "speed"][-1]
    notes = report.result.info.get("notes", [])
    if adaptive:
        assert speed == pytest.approx(0.1, rel=0.02)
    else:
        assert speed == pytest.approx(0, abs=1e-9)
    assert any("force_density_x: the time step of 10 s" in n for n in notes) is not adaptive
