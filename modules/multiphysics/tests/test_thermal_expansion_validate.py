"""Thermal expansion through ``omphys validate`` (ADR 0018): roles, property and parameter."""

from __future__ import annotations

from importlib.metadata import entry_points
from pathlib import Path

from omphys.interfaces.api import validate
from omphys_multiphysics.domain import THERMAL_EXPANSION

MODEL = """\
schema_version: 1
name: plate
geometry:
  space: 2d
  regions: [plate]
  boundaries: [left, right]
  source: {{primitive: rectangle, size: [1 m, 1 m], sides: {{left: xmin, right: xmax}}}}
materials:
  steel:
    regions: plate
    properties:
      thermal_conductivity: 50 W/(m*K)
      youngs_modulus: 200 GPa
      poissons_ratio: 0.3
{alpha}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [left, right], temperature: 400 K}}
  solid:
    type: solid_mechanics_plane_stress
    boundary_conditions:
      - {{type: fixed, boundaries: left}}
couplings:
  expansion:
    type: thermal_expansion
    physics: {{heat: heat, solid: solid}}
{reference}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

ALPHA = "      thermal_expansion_coefficient: 12e-6 1/K"
REFERENCE = "    reference_temperature: 293.15 K"


def _validate(tmp_path: Path, **values: str) -> tuple[bool, list[str]]:
    fields = {"alpha": ALPHA, "reference": REFERENCE}
    fields.update(values)
    path = tmp_path / "model.yaml"
    path.write_text(MODEL.format(**fields), encoding="utf-8")
    report = validate(path)
    return report.ok, [str(p) for p in report.problems]


def test_interface_reads_the_temperature_and_writes_the_solid() -> None:
    assert [str(r) for r in THERMAL_EXPANSION.writes] == ["solid"]
    assert [str(r) for r in THERMAL_EXPANSION.reads] == ["heat.temperature"]
    assert THERMAL_EXPANSION.role("solid").residual_unit == "N/m^3"
    names = {ep.name for ep in entry_points(group="omphys.couplings")}
    assert "thermal_expansion" in names
    assert "thermal_expansion" in {
        ep.name for ep in entry_points(group="omphys.fenicsx.couplings")
    }


def test_a_complete_model_validates(tmp_path: Path) -> None:
    ok, problems = _validate(tmp_path)
    assert ok, problems


def test_the_expansion_coefficient_is_required(tmp_path: Path) -> None:
    ok, problems = _validate(tmp_path, alpha="")
    assert not ok
    assert any("thermal_expansion_coefficient" in p for p in problems), problems


def test_the_reference_temperature_is_required(tmp_path: Path) -> None:
    ok, problems = _validate(tmp_path, reference="")
    assert not ok
    assert any("reference_temperature" in p for p in problems), problems


def test_the_reference_temperature_needs_a_temperature_unit(tmp_path: Path) -> None:
    ok, problems = _validate(tmp_path, reference="    reference_temperature: 20 m")
    assert not ok
    assert any("reference_temperature" in p for p in problems), problems


def test_adaptive_steps_are_accepted_for_coupled_physics_with_inertia(tmp_path: Path) -> None:
    text = (
        MODEL.format(
            alpha=ALPHA + "\n      density: 7800 kg/m^3\n      heat_capacity: 500 J/(kg*K)",
            reference=REFERENCE,
        )
        .replace(
            "    type: solid_mechanics_plane_stress\n",
            "    type: solid_mechanics_plane_stress\n    dynamics: dynamic\n",
        )
        .replace(
            "  main: {steps: [{type: stationary}]}",
            "  main: {steps: [{type: transient, span: {end: 1 s, step: 0.1 s}, "
            "adaptive: {tolerance: 1e-3}}]}",
        )
    )
    path = tmp_path / "model.yaml"
    path.write_text(text, encoding="utf-8")
    report = validate(path)
    # Refused until the coupled loop had the Zienkiewicz-Xie estimate (ADR 0028); the heat
    # physics' missing initial value is the only problem left.
    problems = [str(p) for p in report.problems]
    assert not any("not offered" in p for p in problems), problems
    assert len(problems) == 1 and "initial value for temperature" in problems[0], problems


def test_a_solid_with_an_elastic_interface_is_not_coupled_yet(tmp_path: Path) -> None:
    """The displacement jumps there (ADR 0020): said before the mesh is made."""
    text = MODEL.format(alpha=ALPHA, reference=REFERENCE)
    for old, new in (
        ("regions: [plate]\n", "regions: [plate, other]\n"),
        (
            "  source:",
            "  interfaces:\n    joint: {between: [plate, other]}\n  source:",
        ),
        ("{primitive: rectangle, size: [1 m, 1 m], sides: {left: xmin, right: xmax}}",
         "{mesh: not_read.msh}"),
        ("regions: plate\n", "regions: [plate, other]\n"),
        (
            "      - {type: fixed, boundaries: left}\n",
            "      - {type: fixed, boundaries: left}\n"
            "      - {type: elastic_interface, boundaries: joint, "
            "normal_stiffness: 1e12 N/m^3, tangential_stiffness: 0 N/m^3}\n",
        ),
    ):  # fmt: skip
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    path = tmp_path / "joint.yaml"
    path.write_text(text, encoding="utf-8")
    problems = [str(p) for p in validate(path).problems]
    [found] = [p for p in problems if "breaks it on an interface" in p]
    assert "physics solid" in found and "not coupled to other physics yet" in found
