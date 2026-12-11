"""The ``bioheat`` interface: heat transfer plus Pennes' terms (ADR 0032), and its validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.interfaces.api import validate
from omphys_bio.domain import BIOHEAT
from omphys_heat.domain import HEAT_TRANSFER

ROOT = Path(__file__).resolve().parents[3]


def test_bioheat_is_heat_transfer_plus_perfusion_metabolism_and_blood() -> None:
    assert str(BIOHEAT.name) == "bioheat"
    assert BIOHEAT.variables == HEAT_TRANSFER.variables
    assert BIOHEAT.boundary_condition_types == HEAT_TRANSFER.boundary_condition_types
    assert BIOHEAT.source_types[:-1] == HEAT_TRANSFER.source_types
    sar = BIOHEAT.source_types[-1]
    assert str(sar.name) == "specific_absorption_rate"
    [parameter] = sar.parameters
    assert (str(parameter.name), parameter.unit) == ("specific_absorption_rate", "W/kg")
    assert BIOHEAT.degrees == HEAT_TRANSFER.degrees
    assert BIOHEAT.discretization_sections == HEAT_TRANSFER.discretization_sections
    properties = {str(p.name): p for p in BIOHEAT.material_properties}
    assert set(properties) == {
        *(str(p.name) for p in HEAT_TRANSFER.material_properties),
        "blood_perfusion_rate",
        "metabolic_heat",
        "damage_frequency_factor",
        "damage_activation_energy",
    }
    assert properties["blood_perfusion_rate"].required
    assert properties["blood_perfusion_rate"].unit == "1/s"
    assert not properties["metabolic_heat"].required
    parameters = {str(p.name): p for p in BIOHEAT.parameters}
    blood = {"blood_density", "blood_heat_capacity", "arterial_temperature"}
    assert set(parameters) == {*blood, "stasis_damage"}  # stasis_damage: perfusion_damage
    assert all(parameters[n].required and parameters[n].default is None for n in blood)


MODEL = """\
schema_version: 1
name: forearm
geometry:
  space: 1d
  regions: [muscle]
  boundaries: [skin, core]
  source: {{primitive: interval, size: [30 mm], sides: {{skin: xmin, core: xmax}}}}
materials:
  muscle:
    regions: muscle
    properties:
      thermal_conductivity: 0.5 W/(m*K)
      blood_perfusion_rate: {perfusion}
physics:
  tissue:
    type: bioheat
{parameters}
    boundary_conditions:
      - {{type: temperature, boundaries: skin, temperature: 34 degC}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

BLOOD = """\
    parameters:
      blood_density: 1050 kg/m^3
      blood_heat_capacity: 3617 J/(kg*K)
      arterial_temperature: {arterial}"""


def _report(tmp_path: Path, perfusion: str, parameters: str):  # type: ignore[no-untyped-def]
    path = tmp_path / "model.yaml"
    path.write_text(MODEL.format(perfusion=perfusion, parameters=parameters), encoding="utf-8")
    return validate(path)


def _problems(report) -> dict[tuple[str | int, ...], str]:  # type: ignore[no-untyped-def]
    return {tuple(p.location): p.message for p in report.problems}


def test_a_valid_model_reads_the_blood_parameters_in_si(tmp_path: Path) -> None:
    report = _report(tmp_path, "5e-4 1/s", BLOOD.format(arterial="37 degC"))
    assert report.ok, [str(p) for p in report.problems]
    setup = report.model.physics_setup("tissue")
    assert setup.parameter("arterial_temperature").si_value == pytest.approx(310.15)
    assert setup.parameter("blood_density").si_value == pytest.approx(1050)


def test_blood_parameters_are_required_and_checked_at_their_keys(tmp_path: Path) -> None:
    missing = _problems(_report(tmp_path, "5e-4 1/s", ""))
    assert (
        "missing parameters blood_density, blood_heat_capacity, arterial_temperature"
        in (missing[("physics", "tissue")])
    )
    wrong = _problems(_report(tmp_path, "5e-4 1/s", BLOOD.format(arterial="37 m")))
    assert "dimension" in wrong[("physics", "tissue", "parameters", "arterial_temperature")]


def test_perfusion_is_a_required_non_negative_material_property(tmp_path: Path) -> None:
    report = _report(tmp_path, "-1e-4 1/s", BLOOD.format(arterial="37 degC"))
    assert not report.ok
    assert any("blood_perfusion_rate must be at least 0" in str(p) for p in report.problems)


@pytest.mark.parametrize("tissue", ["blood", "fat", "liver", "muscle", "skin"])
def test_every_tissue_file_of_the_library_loads(tissue: str) -> None:
    from omphys.domain.materials import MaterialId
    from omphys.infrastructure.material_db import YamlMaterialLibrary

    library = YamlMaterialLibrary([ROOT / "data" / "materials"])
    material = library.get(MaterialId(f"bio/{tissue}"))
    names = {str(n) for n in material.property_names}
    assert {"density", "heat_capacity", "thermal_conductivity"} <= names
    if tissue != "blood":
        assert {"blood_perfusion_rate", "metabolic_heat"} <= names
        perfusion = material.get_property("blood_perfusion_rate").model
        assert perfusion.value.si_value > 0  # type: ignore[union-attr]
