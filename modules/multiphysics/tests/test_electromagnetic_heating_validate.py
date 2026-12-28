"""``electromagnetic_heating`` without a physics of waves: the refusal says which one it needs.

The rest of its tests is in ``modules/rf/tests``, with the physics that plays its role
``electric``.
"""

from __future__ import annotations

from pathlib import Path

from omphys.interfaces.api import validate

MODEL = """\
schema_version: 1
name: bar
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 cm], sides: {left: xmin, right: xmax}}
materials:
  bar:
    regions: bar
    properties: {electrical_conductivity: 1 S/m, thermal_conductivity: 1 W/(m*K)}
physics:
  electric:
    type: electric_currents
    boundary_conditions: [{type: ground, boundaries: left}]
  heat:
    type: heat_transfer
    boundary_conditions: [{type: temperature, boundaries: left, temperature: 300 K}]
couplings:
  microwave: {type: electromagnetic_heating, physics: {electric: electric, heat: heat}}
studies:
  main: {steps: [{type: stationary}]}
"""


def test_the_refusal_names_the_physics_it_needs(tmp_path: Path) -> None:
    path = tmp_path / "bar.yaml"
    path.write_text(MODEL, encoding="utf-8")
    said = " | ".join(str(p) for p in validate(path).problems)
    for field in ("electric_field_real", "electric_field_imag"):
        assert f"role electric needs a physics that solves {field} (V/m), but electric" in said
    assert "electromagnetic_waves, of the module omphys-rf, which is in development" in said
