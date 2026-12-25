"""The model file of a cell in the middle of a thermal model, for the battery tests."""

from __future__ import annotations

from collections.abc import Callable

import pytest

MODEL = """\
schema_version: 1
name: cell_test
geometry:
  space: 2d_axisymmetric
  regions: [jelly_roll]
  boundaries: [side]
  source: {primitive: rectangle, size: [10 mm, 70 mm], sides: {side: xmax}}
mesh: {max_size: 5 mm}
materials:
  m:
    regions: jelly_roll
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 2000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    sources:
      - {type: heat_source, regions: jelly_roll, power_density: {expression: q_cell}}
    initial: {temperature: 298.15 K}
studies:
  discharge: {steps: [{type: transient, span: {end: 100 s, step: 20 s}}]}
co_simulation:
  type: battery_cell
  study: discharge
  interfaces:
    cell:
      regions: jelly_roll
      physics: heat
      read: {q_cell: W/m^3}
      model: SPMe
      parameters: Chen2020
      current: 5 A
      initial_soc: 0.9
"""


@pytest.fixture
def cell_model() -> Callable[..., str]:
    """Text of the model file, with each ``(old, new)`` replaced; ``old`` must be there once."""

    def build(*changes: tuple[str, str]) -> str:
        text = MODEL
        for old, new in changes:
            assert text.count(old) == 1, old
            text = text.replace(old, new)
        return text

    return build
