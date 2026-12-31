"""Thermal expansion through ``omphys validate`` (ADR 0018): roles, property and parameter."""

from __future__ import annotations

from dataclasses import replace
from importlib.metadata import entry_points
from pathlib import Path

import pytest

from omphys.domain.model import ModelValidationError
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


JOINT = (
    "      - {type: elastic_interface, boundaries: joint, "
    "normal_stiffness: 1e12 N/m^3, tangential_stiffness: 0 N/m^3}\n"
)


def _jointed(tmp_path: Path, *changes: tuple[str, str]) -> list[str]:
    """Problems of the plate joined to another by springs, with the temperature jumping too."""
    text = MODEL.format(alpha=ALPHA, reference=REFERENCE)
    for old, new in (
        ("regions: [plate]\n", "regions: [plate, other]\n"),
        ("  source:", "  interfaces:\n    joint: {between: [plate, other]}\n  source:"),
        ("{primitive: rectangle, size: [1 m, 1 m], sides: {left: xmin, right: xmax}}",
         "{mesh: not_read.msh}"),
        ("regions: plate\n", "regions: [plate, other]\n"),
        ("temperature: 400 K}\n", "temperature: 400 K}\n      - {type: thermal_contact, "
         "boundaries: joint, contact_resistance: 1e-4 m^2*K/W}\n"),
        ("      - {type: fixed, boundaries: left}\n",
         "      - {type: fixed, boundaries: left}\n" + JOINT),
        *changes,
    ):  # fmt: skip
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    path = tmp_path / "joint.yaml"
    path.write_text(text, encoding="utf-8")
    return [str(p) for p in validate(path).problems]


STATIONARY = "[{type: stationary}]"


def test_a_solid_with_an_elastic_interface_expands(tmp_path: Path) -> None:
    """Both fields jump on the joint (ADR 0020), in one step or in two."""
    assert _jointed(tmp_path) == []
    two = "[{type: stationary, physics: heat}, {type: stationary, physics: solid}]"
    assert _jointed(tmp_path, (STATIONARY, two)) == []
    together = "[{type: stationary, coupling_strategy: monolithic}]"  # one way: no group
    assert _jointed(tmp_path, (STATIONARY, together)) == []
    marched = "[{type: transient, physics: solid, span: {end: 1 s, step: 1 s}}]"
    alone = "[{type: stationary, physics: heat}, " + marched[1:]
    assert _jointed(tmp_path, (STATIONARY, alone)) == []
    softens = 'youngs_modulus: {expression: "200[GPa] - 0.05[GPa/K]*(temperature - 293[K])"}'
    assert _jointed(tmp_path, ("youngs_modulus: 200 GPa", softens)) == []


REFUSED = {
    "inertia": (
        [
            (STATIONARY, "[{type: transient, physics: solid, span: {end: 1 s, step: 1 s}}]"),
            (
                "solid_mechanics_plane_stress\n",
                "solid_mechanics_plane_stress\n    dynamics: dynamic\n",
            ),
            ("poissons_ratio: 0.3", "poissons_ratio: 0.3\n      density: 7800 kg/m^3"),
        ],
        "is not solved with inertia (dynamics: dynamic) yet",
    ),
    "iterative": (
        [(STATIONARY, "[{type: stationary, solver: {linear_solver: iterative}}]")],
        "is not solved with linear_solver: iterative",
    ),
    "is_read": (
        [
            (
                "  solid:\n    type",
                "    sources:\n      - {type: heat_source, regions: plate, "
                'power_density: {expression: "displacement_x*1[W/m^4]"}}\n  solid:\n    type',
            )
        ],
        "is not read by other physics yet (heat through source heat_source",
    ),
}


@pytest.mark.parametrize("case", REFUSED)
def test_what_a_solid_with_an_elastic_interface_does_not_take_yet(
    case: str, tmp_path: Path
) -> None:
    changes, said = REFUSED[case]
    problems = _jointed(tmp_path, *changes)
    [found] = [p for p in problems if "breaks it on an interface" in p]
    assert "physics solid" in found and said in found, found


@pytest.mark.parametrize("declared", [False, None])
def test_a_coupling_that_does_not_take_a_vector_field_that_jumps(
    declared: bool | None, tmp_path: Path
) -> None:
    """Its interface says so (``supports_contact``); one that does not is refused."""
    assert _jointed(tmp_path) == []
    model = validate(tmp_path / "joint.yaml").model
    assert model is not None
    solid, [step] = model.physics_setup("solid"), model.studies[0].steps
    assert model.broken_vector_refusals(solid, step) == ()
    [setup] = model.couplings
    other = replace(setup, interface=replace(setup.interface, supports_contact=declared))
    with pytest.raises(ModelValidationError, match="not taken by these couplings yet: expansion"):
        replace(model, couplings=(other,))


def test_a_reference_temperature_below_absolute_zero_is_told(tmp_path: Path) -> None:
    path = tmp_path / "model.yaml"
    for given, spoken in (("-300 degC", True), ("0 K", False)):
        path.write_text(
            MODEL.format(alpha=ALPHA, reference=f"    reference_temperature: {given}"),
            encoding="utf-8",
        )
        report = validate(path)
        assert report.ok, report.problems
        said = [w for w in report.warnings if "below absolute zero" in w.message]
        assert [w.location for w in said] == [
            ("couplings", "expansion", "reference_temperature")
        ] * spoken
