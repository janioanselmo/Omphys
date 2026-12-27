"""A slow fluid of low viscosity in a wide cavity: the direct solver needs a retry (``direct``).

Without inertia the velocity does not depend on the viscosity and the pressure is proportional to
it: the cavity with 1e-5 Pa s against the same one with 100 Pa s, which needs no retry.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from omphys.interfaces.api import RunReport

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: cavity
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [100 m, 100 m]
    sides: {left: xmin, right: xmax, bottom: ymin, top: ymax}
mesh: {max_size: 17 m}
materials:
  m: {regions: fluid, properties: {density: 1 kg/m^3, dynamic_viscosity: MU Pa*s}}
physics:
  flow:
    type: laminar_flow
    options: {inertia: "INERTIA"}
    boundary_conditions:
      - {type: wall, boundaries: [left, right, bottom]}
      - {type: wall, boundaries: top, wall_velocity_x: SPEED m/s}
studies:
  main: {steps: [{type: stationary}]}
"""


@pytest.mark.parametrize("inertia", ["false", "true"])
def test_a_wide_cavity(
    solve: Callable[[str, str], tuple[RunReport, dict[str, Any]]], inertia: str
) -> None:
    speed = 1.0e-9  # m/s: a Reynolds number of 0.01 with the low viscosity
    ranges, notes = [], []
    for viscosity in (100.0, 1.0e-5):
        text = MODEL.replace("MU", repr(viscosity))
        text = text.replace("INERTIA", inertia).replace("SPEED", repr(speed))
        report, _ = solve(f"cavity_{inertia}_{viscosity:g}", text)
        assert report.result is not None
        fields = {f.name: (f.minimum, f.maximum) for f in report.result.fields}
        scale = speed * viscosity / 100
        ranges.append([v / speed for v in fields["velocity"]])
        ranges[-1] += [v / scale for v in fields["pressure"]]
        notes.append([n for n in report.manifest["engine"].get("notes", []) if "MUMPS" in n])
    print(f"cavities, inertia {inertia}: {ranges}, {notes}")
    assert ranges[1] == pytest.approx(ranges[0], rel=1e-9 if inertia == "false" else 1e-2)
    assert notes[0] == []
    [note] = notes[1]
    assert "needed more memory than estimated and were repeated" in note
