"""The ``enthalpy_flow`` of an advection whose velocity does not exist outside its regions.

Two layers of 1 m; the fluid moves in the first only, with ``u = sqrt(1.5 m - x)``, which has no
value in the last half metre. At ``x = 0`` it takes in ``rho c_p T u = 300 sqrt(1.5)`` W/m^2; at
``x = 2 m`` nothing moves and the flow is zero. It holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: layers
geometry:
  space: 1d
  regions: [fluid, wall]
  boundaries: [start, end]
  source:
    primitive: interval
    layers: {fluid: 1 m, wall: 1 m}
    sides: {start: xmin, end: xmax}
mesh: {max_size: 0.1 m}
materials:
  m:
    regions: [fluid, wall]
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: start, temperature: 300 K}
      - {type: temperature, boundaries: end, temperature: 400 K}
    sources:
      - type: advection
        regions: fluid
        velocity_x: {expression: "1[m/s]*sqrt((1.5[m] - x)/1[m])"}
studies:
  main: {steps: [{type: stationary}]}
"""


def test_nothing_flows_through_the_wall(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report = run(write_model("layers", MODEL), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    flows = {
        q.boundary: q.value for q in report.result.boundary_quantities if q.name == "enthalpy_flow"
    }
    assert flows["start"] == pytest.approx(-300 * math.sqrt(1.5), rel=1e-9)
    assert flows["end"] == 0.0
