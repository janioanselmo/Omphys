"""Damage feeding back into the perfusion: the scalar factor, the option and its parameter."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from omphys.domain.shared import Quantity
from omphys.interfaces.api import validate
from omphys_bio.domain import BIOHEAT
from omphys_bio.domain.damage import PERFUSION_DAMAGE_MODELS, perfusion_factor


@pytest.mark.parametrize("damage", [0.0, 0.3, 1.0, 2.5])
def test_factor_of_each_model(damage: float) -> None:
    assert perfusion_factor("none", damage) == 1.0
    assert perfusion_factor("exponential", damage) == pytest.approx(math.exp(-damage))
    # 1 - F_d, with F_d = 1 - exp(-Omega) the damaged fraction
    assert perfusion_factor("exponential", damage) == pytest.approx(1 - (1 - math.exp(-damage)))
    assert perfusion_factor("stasis", damage) == (0.0 if damage >= 1.0 else 1.0)
    assert perfusion_factor("stasis", damage, critical=2.0) == (0.0 if damage >= 2.0 else 1.0)


def test_unknown_model_is_refused() -> None:
    with pytest.raises(ValueError, match="perfusion_damage"):
        perfusion_factor("linear", 0.5)


def test_bioheat_offers_the_option_and_the_critical_damage() -> None:
    options = {str(o.name): o for o in BIOHEAT.options}
    option = options["perfusion_damage"]
    assert option.choices == PERFUSION_DAMAGE_MODELS == ("none", "exponential", "stasis")
    assert option.default == "none"  # feedback off unless asked for
    assert option.not_adaptive_transient == ()  # ADR 0071
    parameters = {str(p.name): p for p in BIOHEAT.parameters}
    stasis = parameters["stasis_damage"]
    assert not stasis.required
    assert stasis.default == Quantity.of(1, "")


MODEL = """\
schema_version: 1
name: perfusion-damage
geometry:
  space: 1d
  regions: [liver]
  boundaries: [probe, far]
  source: {{primitive: interval, size: [20 mm], sides: {{probe: xmin, far: xmax}}}}
materials:
  liver: {{library: bio/liver, regions: liver}}
physics:
  tissue:
    type: bioheat
    options: {{thermal_damage: arrhenius, perfusion_damage: {choice}}}
    parameters:
      blood_density: 1050 kg/m^3
      blood_heat_capacity: 3617 J/(kg*K)
      arterial_temperature: 37 degC
{extra}    boundary_conditions:
      - {{type: temperature, boundaries: probe, temperature: 90 degC}}
    initial: {{temperature: 37 degC}}
studies:
  main: {{steps: [{{type: transient, span: {{end: 10 s, step: 1 s}}}}]}}
"""

LIBRARY = Path(__file__).resolve().parents[3] / "data" / "materials"


@pytest.mark.parametrize(
    ("choice", "extra"),
    [
        ("exponential", ""),
        ("stasis", ""),
        ("stasis", "      stasis_damage: 4.6\n"),  # 99 % damaged
    ],
)
def test_models_with_feedback_validate(tmp_path: Path, choice: str, extra: str) -> None:
    path = tmp_path / "model.yaml"
    path.write_text(MODEL.format(choice=choice, extra=extra), encoding="utf-8")
    report = validate(path, [LIBRARY])
    assert report.ok, [str(p) for p in report.problems]


@pytest.mark.parametrize(
    ("choice", "extra", "where"),
    [
        ("linear", "", "perfusion_damage"),
        ("stasis", "      stasis_damage: 0\n", "stasis_damage"),
        ("stasis", "      stasis_damage: 1 K\n", "stasis_damage"),
    ],
)
def test_bad_feedback_input_is_refused(
    tmp_path: Path, choice: str, extra: str, where: str
) -> None:
    path = tmp_path / "model.yaml"
    path.write_text(MODEL.format(choice=choice, extra=extra), encoding="utf-8")
    report = validate(path, [LIBRARY])
    assert not report.ok
    assert any(where in str(p) for p in report.problems), [str(p) for p in report.problems]


@pytest.mark.parametrize("choice", ["none", "exponential", "stasis"])
def test_an_adaptive_mesh_says_what_its_estimate_leaves_out(tmp_path: Path, choice: str) -> None:
    """The damage carries an error that the estimate does not see (ADR 0071)."""
    path = tmp_path / "model.yaml"
    text = MODEL.format(choice=choice, extra="")
    for old, new in (
        ("space: 1d", "space: 2d"),
        ("primitive: interval, size: [20 mm]", "primitive: rectangle, size: [20 mm, 20 mm]"),
    ):
        assert old in text
        text = text.replace(old, new)
    path.write_text(
        text + "mesh: {max_size: 5 mm, adaptive: {target_energy_error: 0.1}}\n", encoding="utf-8"
    )
    report = validate(path, [LIBRARY])
    assert report.ok, report.problems
    notes = [n for n in report.notes if "the accumulated damage" in n.message]
    assert len(notes) == (0 if choice == "none" else 1)
