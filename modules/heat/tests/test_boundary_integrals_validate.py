"""Validation of ``output.boundary_integrals`` on interfaces between regions (ADR 0093)."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.interfaces.api import validate

MODEL = """\
schema_version: 1
name: layers
geometry:
  space: 1d
  regions: [metal, glass, air]
  boundaries: [hot, cold]
  interfaces:
    joint: {{between: [metal, glass]}}
    skin: {{between: [glass, air]}}
  source:
    primitive: interval
    layers: {{metal: 1 cm, glass: 1 cm, air: 1 cm}}
    sides: {{hot: xmin, cold: xmax}}
mesh: {{max_size: 5 mm}}
materials:
  m: {{regions: [metal, glass, air], properties: {{thermal_conductivity: 20 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    regions: [{regions}]
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 300 K}}
{contact}studies:
  main: {{steps: [{{type: stationary}}]}}
output:
  boundary_integrals:
    q: {{expression: temperature, operation: mean, {asked}}}
"""
CONTACT = "      - {type: thermal_contact, boundaries: joint, contact_resistance: 1e-3 m^2*K/W}\n"


def _problems(path: Path, asked: str, regions: str, contact: str = "") -> str:
    text = MODEL.format(asked=asked, regions=regions, contact=contact)
    path.write_text(text, encoding="utf-8")
    return "\n".join(str(p) for p in validate(path).problems)


@pytest.mark.parametrize(
    ("asked", "regions", "message"),
    [
        ("boundaries: joint, side: glass", "metal, glass", ""),
        ("boundaries: skin", "metal, glass", ""),
        ("boundaries: [hot, joint], side: metal", "metal, glass", ""),
        (
            "boundaries: joint",
            "metal, glass",
            "say which one to take with side: metal or side: glass",
        ),
        (
            "boundaries: [joint, skin], side: metal",
            "metal, glass",
            "side metal does not touch interface skin, which lies between glass and air",
        ),
        (
            "boundaries: skin, side: air",
            "metal, glass",
            "side air is not a region of physics heat",
        ),
        ("boundaries: skin", "metal", "interface skin is outside physics heat (regions: metal)"),
    ],
)
def test_the_side_of_an_interface(tmp_path: Path, asked: str, regions: str, message: str) -> None:
    found = _problems(tmp_path / "model.yaml", asked, regions)
    if message:
        assert message in found
    else:
        assert found == ""


def test_a_field_that_a_contact_breaks(tmp_path: Path) -> None:
    found = _problems(tmp_path / "model.yaml", "boundaries: hot", "metal, glass", CONTACT)
    assert "boundary integrals (q) are not evaluated on a field that jumps" in found


@pytest.mark.parametrize("name", ["heat_flow", "enthalpy_flow"])
def test_a_name_that_the_physics_reports(tmp_path: Path, name: str) -> None:
    text = MODEL.format(asked="boundaries: hot", regions="metal, glass", contact="")
    path = tmp_path / "model.yaml"
    path.write_text(text.replace("    q: {", f"    {name}: {{"), encoding="utf-8")
    found = "\n".join(str(p) for p in validate(path).problems)
    assert f"physics heat already reports {name} on its boundaries" in found
