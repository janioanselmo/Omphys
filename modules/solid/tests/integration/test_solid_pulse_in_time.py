"""A blow shorter than the output interval, on a body with inertia and adaptive steps (ADR 0028).

A block free to slide receives 1000 N/m^3 for 1 s on 1000 kg/m^3: from 14 s to 15 s it moves
0.5 m, and then on at 1 m/s, so at 20 s it is at 5.5 m.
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
  regions: [block]
  boundaries: [bottom]
  source: {primitive: rectangle, size: [1 m, 1 m], sides: {bottom: ymin}}
mesh: {max_size: 0.5 m}
materials:
  m:
    regions: block
    properties: {youngs_modulus: 200 GPa, poissons_ratio: 0, density: 1000 kg/m^3}
physics:
  solid:
    type: solid_mechanics
    dynamics: dynamic
    boundary_conditions:
      - {type: prescribed_displacement, boundaries: bottom, displacement_y: 0 m}
    sources:
      - type: body_force
        force_density_x:
          table: {time: [0 s, 14 s, 15 s], value: [0 N/m^3, 1000 N/m^3, 0 N/m^3]}
          interpolation: previous
studies:
  main:
    steps:
      - type: transient
        span: {end: 20 s, step: STEP}
        ADAPTIVE
output:
  formats: []
  region_integrals: {moved: {expression: displacement_x, operation: mean, physics: solid}}
"""


@pytest.mark.parametrize("adaptive", [True, False])
def test_a_blow(write_model: Callable[[str, str], Path], shared_dir: Path, adaptive: bool) -> None:
    name = f"blow_{adaptive}"
    text = MODEL.replace("NAME", name).replace("STEP", "20 s" if adaptive else "10 s")
    settings = "adaptive: {tolerance: 1e-4, absolute_tolerance: 1 mm}"
    text = text.replace("ADAPTIVE", settings if adaptive else "")
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    moved = [q.value for q in report.result.region_quantities if q.name == "moved"][-1]
    notes = report.result.info.get("notes", [])
    if adaptive:
        assert moved == pytest.approx(5.5, abs=0.1)
    else:
        assert moved == pytest.approx(0, abs=1e-9)
    assert any("force_density_x: the time step of 10 s" in n for n in notes) is not adaptive
