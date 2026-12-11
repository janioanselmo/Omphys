"""Arrhenius damage: the scalar rule, its options and properties, and model validation."""

from __future__ import annotations

import math
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import pytest

from omphys.domain.shared import InvariantViolationError, Quantity
from omphys.interfaces.api import validate
from omphys_bio.domain import BIOHEAT
from omphys_bio.domain.damage import GAS_CONSTANT, ArrheniusDamage

# Henriques (1947) skin, as cited by Pearce (2013): illustrative values for the tests.
A, E_A = 3.1e98, 6.28e5  # 1/s, J/mol
SKIN = ArrheniusDamage(Quantity.of(A, "1/s"), Quantity.of(E_A, "J/mol"))


def _march(damage: ArrheniusDamage, history: list[tuple[float, float]]) -> float:
    """Omega over a sampled temperature history [(t, T), ...] by the trapezoid rule."""
    return sum(
        damage.increment(t1 - t0, temp0, temp1) for (t0, temp0), (t1, temp1) in pairwise(history)
    )


def test_gas_constant_is_the_si_value(damage_reference: SimpleNamespace) -> None:
    assert (
        GAS_CONSTANT
        == damage_reference.gas_constant
        == pytest.approx(6.02214076e23 * 1.380649e-23)
    )


def test_rate_and_constant_temperature_are_exact(damage_reference: SimpleNamespace) -> None:
    temperature = 50.0 + 273.15
    assert SKIN.rate(temperature) == pytest.approx(
        A * math.exp(-E_A / (GAS_CONSTANT * temperature))
    )
    history = [(t, temperature) for t in (0.0, 7.0, 100.0, 600.0)]  # uneven steps
    exact = damage_reference.constant(A, E_A, temperature, 600.0)
    assert 0.1 < exact < 10  # a meaningful damage
    assert _march(SKIN, history) == pytest.approx(exact, rel=1e-13)


def test_ramp_converges_at_order_two(damage_reference: SimpleNamespace) -> None:
    start, rate, end = 37.0 + 273.15, 20.0 / 600.0, 600.0  # K, K/s, s: 37 to 57 degC
    exact = damage_reference.ramp(A, E_A, start, rate, end)
    errors = []
    for steps in (20, 40, 80, 160):
        times = [end * i / steps for i in range(steps + 1)]
        errors.append(abs(_march(SKIN, [(t, start + rate * t) for t in times]) - exact) / exact)
    rates = [math.log2(a / b) for a, b in pairwise(errors)]
    print(f"ramp: Omega = {exact:.6g}; relative errors {errors}; rates {rates}")
    assert exact > 1
    assert all(r == pytest.approx(2.0, abs=0.05) for r in rates)
    assert errors[-1] < 2e-3


def test_ramp_reference_matches_a_fine_quadrature(damage_reference: SimpleNamespace) -> None:
    start, rate, end = 40.0 + 273.15, 0.02, 900.0
    steps = 20000
    fine = _march(
        SKIN, [(end * i / steps, start + rate * end * i / steps) for i in range(steps + 1)]
    )
    assert damage_reference.ramp(A, E_A, start, rate, end) == pytest.approx(fine, rel=1e-7)


def test_rate_is_zero_at_non_positive_temperature() -> None:
    assert SKIN.rate(0.0) == 0.0
    assert SKIN.rate(-5.0) == 0.0


def test_parameters_must_be_positive_and_in_their_units() -> None:
    with pytest.raises(InvariantViolationError, match="A > 0"):
        ArrheniusDamage(Quantity.of(0, "1/s"), Quantity.of(E_A, "J/mol"))
    with pytest.raises(Exception, match=r"(?i)dimension|unit|convert"):
        ArrheniusDamage(Quantity.of(A, "1/s"), Quantity.of(E_A, "J"))
    kj = ArrheniusDamage(Quantity.of(A, "1/s"), Quantity.of(628, "kJ/mol"))
    assert kj.activation_temperature == pytest.approx(E_A / GAS_CONSTANT)


def test_bioheat_offers_the_damage_options_and_properties() -> None:
    options = {str(o.name): o for o in BIOHEAT.options}
    assert options["thermal_damage"].choices == ("none", "arrhenius")
    assert options["thermal_damage"].default == "none"
    assert options["damage_field"].choices == ("nodal", "cellwise")
    properties = {str(p.name): p for p in BIOHEAT.material_properties}
    assert properties["damage_frequency_factor"].unit == "1/s"
    assert properties["damage_activation_energy"].unit == "J/mol"
    assert not properties["damage_frequency_factor"].required
    assert not properties["damage_activation_energy"].required


MODEL = """\
schema_version: 1
name: damage
geometry:
  space: 1d
  regions: [skin]
  boundaries: [surface, core]
  source: {{primitive: interval, size: [10 mm], sides: {{surface: xmin, core: xmax}}}}
materials:
  skin:
    regions: skin
    properties:
      thermal_conductivity: 0.37 W/(m*K)
      density: 1109 kg/m^3
      heat_capacity: 3391 J/(kg*K)
      blood_perfusion_rate: 1e-3 1/s
      damage_frequency_factor: 3.1e98 1/s
      damage_activation_energy: {energy}
physics:
  tissue:
    type: bioheat
    options: {{thermal_damage: {choice}}}
    parameters:
      blood_density: 1050 kg/m^3
      blood_heat_capacity: 3617 J/(kg*K)
      arterial_temperature: 37 degC
    boundary_conditions:
      - {{type: temperature, boundaries: surface, temperature: 60 degC}}
    initial: {{temperature: 37 degC}}
studies:
  main: {{steps: [{{type: transient, span: {{end: 10 s, step: 1 s}}}}]}}
"""


def test_a_model_with_arrhenius_damage_validates(tmp_path: Path) -> None:
    path = tmp_path / "damage.yaml"
    path.write_text(MODEL.format(energy="628 kJ/mol", choice="arrhenius"), encoding="utf-8")
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]


@pytest.mark.parametrize(
    ("energy", "choice", "where"),
    [
        ("628 kJ/mol", "eyring", "options"),
        ("628 kJ", "arrhenius", "damage_activation_energy"),
        ("-1 J/mol", "arrhenius", "damage_activation_energy"),
    ],
)
def test_bad_damage_input_is_refused(tmp_path: Path, energy: str, choice: str, where: str) -> None:
    path = tmp_path / "damage.yaml"
    path.write_text(MODEL.format(energy=energy, choice=choice), encoding="utf-8")
    report = validate(path)
    assert not report.ok
    assert any(where in str(p) for p in report.problems), [str(p) for p in report.problems]


LIBRARY_MODEL = """\
schema_version: 1
name: liver-damage
geometry:
  space: 1d
  regions: [liver]
  boundaries: [probe, far]
  source: {primitive: interval, size: [20 mm], sides: {probe: xmin, far: xmax}}
materials:
  liver: {library: bio/liver, regions: liver}   # perfusion, metabolic heat, A, E_a
physics:
  tissue:
    type: bioheat
    options: {thermal_damage: arrhenius}
    parameters:
      blood_density: 1050 kg/m^3
      blood_heat_capacity: 3617 J/(kg*K)
      arterial_temperature: 37 degC
    boundary_conditions:
      - {type: temperature, boundaries: probe, temperature: 90 degC}
    initial: {temperature: 37 degC}
studies:
  main: {steps: [{type: transient, span: {end: 60 s, step: 1 s}}]}
"""


@pytest.mark.parametrize("tissue", ["liver", "skin"])
def test_library_tissues_bring_their_damage_parameters(tmp_path: Path, tissue: str) -> None:
    """``bio/liver`` and ``bio/skin`` carry A and E_a: nothing else is needed for the damage."""
    path = tmp_path / "damage.yaml"
    path.write_text(LIBRARY_MODEL.replace("bio/liver", f"bio/{tissue}"), encoding="utf-8")
    library = Path(__file__).resolve().parents[3] / "data" / "materials"
    report = validate(path, [library])
    assert report.ok, [str(p) for p in report.problems]
    assert report.model is not None
    material = report.model.materials[0].material
    assert material.has_property("damage_frequency_factor")
    assert material.has_property("damage_activation_energy")
