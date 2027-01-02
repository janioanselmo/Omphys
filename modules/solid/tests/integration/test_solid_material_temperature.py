"""A cantilever of a library steel whose tables are in the temperature (ADR 0094).

The deflection at the tip under F is F L^3 / (3 E I), with E = 212 GPa at 20 degC.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")

MODEL = """\
schema_version: 2
name: beam
geometry:
  space: 3d
  regions: [beam]
  boundaries: [clamped, tip]
  source:
    primitive: box
    size: [500 mm, 20 mm, 20 mm]
    sides: {clamped: xmin, tip: xmax}
mesh: {max_size: 20 mm}
materials:
  metal: {regions: beam, library: metals/carbon_steel_aisi_1020}
physics:
  solid:
    type: solid_mechanics
    boundary_conditions:
      - {type: fixed, boundaries: clamped}
      - {type: total_force, boundaries: tip, force_z: -100 N}
studies:
  steady: {steps: [{type: stationary}]}
probes:
  tip: {point: [500 mm, 10 mm, 10 mm]}
"""


@pytest.mark.parametrize(
    ("given", "young", "kelvin"), [("", 212e9, 293.15), ("300 degC", 192e9, 573.15)]
)
def test_the_beam_bends_as_steel_at_the_temperature_of_its_materials(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    given: str,
    young: float,
    kelvin: float,
) -> None:
    text = MODEL
    if given:
        kind = "type: solid_mechanics\n"
        text = text.replace(kind, f"{kind}    material_temperature: {given}\n")
    report = run(write_model("beam", text), shared_dir / (given[:3] or "default"))
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    [tip] = [
        low
        for probe in report.result.probes
        for component, low, _ in probe.components
        if component == "z"
    ]
    inertia = 0.02**4 / 12
    assert -tip == pytest.approx(100 * 0.5**3 / (3 * young * inertia), rel=0.02)
    notes = report.manifest["engine"]["notes"]
    assert any(f"youngs_modulus = {young:.6g} Pa at" in note for note in notes)
    held = {entry["property"]: entry for entry in report.manifest["held_properties"]}
    assert held["youngs_modulus"]["value"] == pytest.approx(young)
    assert held["youngs_modulus"]["temperature_K"] == pytest.approx(kelvin)
