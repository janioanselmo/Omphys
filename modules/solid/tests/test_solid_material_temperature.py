"""Materials tabulated in the temperature, in a model that does not calculate it (ADR 0094).

A beam of AISI 1020 steel, alone and with other physics: the values are those of 20 degC or of
the ``material_temperature`` of the physics, and each one is said. What does not fit is refused.
"""

import pytest

from omphys.application.use_cases.run_model import held_record
from omphys.domain.materials import ConstantModel, PrincipalModel
from omphys.interfaces.api import ValidationReport, validate_text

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
materials:
  metal: {regions: beam, library: metals/carbon_steel_aisi_1020}
physics:
  solid:
    type: solid_mechanics
    boundary_conditions: [{type: fixed, boundaries: clamped}]
studies:
  steady: {steps: [{type: stationary}]}
"""
HEAT = """\
  heat:
    type: heat_transfer
    boundary_conditions: [{type: temperature, boundaries: clamped, temperature: 300 degC}]
studies:"""
CURRENT = """\
  electric:
    type: electric_currents
    boundary_conditions: [{type: ground, boundaries: clamped}]
studies:"""
PRINCIPAL = """{regions: beam, properties: {electrical_conductivity: {principal: [
  {table: {temperature: [0 degC, 100 degC], value: [1 S/m, 3 S/m]}}, 5 S/m, 6 S/m]}}}"""
STEEL = "{regions: beam, library: metals/carbon_steel_aisi_1020}"


def check(text: str = MODEL, at: str = "", physics: str = "solid_mechanics") -> ValidationReport:
    if at:
        text = text.replace(
            f"type: {physics}\n", f"type: {physics}\n    material_temperature: {at}\n"
        )
        assert "material_temperature" in text
    return validate_text(text)


def refusal(report: ValidationReport) -> str:
    assert not report.ok
    return "\n".join(f"{'.'.join(map(str, p.location))} {p.message}" for p in report.problems)


def value(report: ValidationReport, name: str) -> float:
    assert report.ok and report.model is not None, [str(p) for p in report.problems]
    material = report.model.material_of("beam")
    assert material is not None
    model = material.get_property(name).model
    assert isinstance(model, ConstantModel)
    return model.value.si_value


@pytest.mark.parametrize(
    ("at", "young", "poisson"),
    [("", 212e9, 0.285), ("300 degC", 192e9, 0.293), ("348.15 K", 208.5e9, 0.2865)],
)
def test_a_solid_alone_reads_its_tables_at_one_temperature(
    at: str, young: float, poisson: float
) -> None:
    report = check(at=at)
    assert value(report, "youngs_modulus") == pytest.approx(young)
    assert value(report, "poissons_ratio") == pytest.approx(poisson)
    assert not report.warnings
    shown = {"": "20", "348.15 K": "75"}.get(at, "300")
    assert [n.message for n in report.notes if "youngs_modulus" in n.message] == [
        f"material metals/carbon_steel_aisi_1020: youngs_modulus = {young:.6g} Pa at {shown} degC;"
        " no physics of the model calculates the temperature, and material_temperature of physics "
        "solid sets another"
    ]


def test_the_manifest_says_the_temperature_and_the_values() -> None:
    model = check(at="300 degC").model
    assert model is not None
    young, poisson = held_record(model)
    assert young == {
        "material": "metal",
        "property": "youngs_modulus",
        "regions": ["beam"],
        "physics": ["solid"],
        "temperature_K": pytest.approx(573.15),
        "value": pytest.approx(192e9),
        "unit": "Pa",
    }
    assert poisson["property"] == "poissons_ratio"


def test_the_material_stays_as_it_was_given() -> None:
    model = check().model
    assert model is not None
    given = model.materials[0].material
    assert given.get_property("youngs_modulus").model.variables
    # what the physics does not read is not touched: this table starts at 100 degC
    read = model.material_of("beam")
    assert read is not None
    assert read.get_property("thermal_conductivity") == given.get_property("thermal_conductivity")


@pytest.mark.parametrize("name", ["inconel_625", "inconel_718"])
def test_near_the_end_of_a_table_its_value_is_used_and_told(name: str) -> None:
    report = check(MODEL.replace("carbon_steel_aisi_1020", name))
    assert report.ok and not report.warnings
    assert any("the value of its table at 21" in n.message for n in report.notes)


@pytest.mark.parametrize("at", ["5 degC", "700 degC"])
def test_far_from_the_table_the_model_is_refused(at: str) -> None:
    said = refusal(check(at=at))
    assert said.startswith("materials.metal.properties.youngs_modulus ")
    assert (
        f"youngs_modulus has a table from 20 degC to 600 degC, and physics solid reads it at {at}"
        in said
    )
    assert said.count("youngs_modulus") == 2  # once, with its path


def test_another_physics_is_refused_out_of_its_table_by_the_same_rule() -> None:
    alone = MODEL.replace("solid_mechanics", "electric_currents").replace("fixed", "ground")
    said = refusal(check(alone))
    assert "electrical_conductivity has a table from 100 degC to 200 degC" in said
    report = check(alone, "100 degC", "electric_currents")
    assert value(report, "electrical_conductivity") == pytest.approx(4.566e6)


def test_where_the_temperature_is_solved_the_tables_follow_it() -> None:
    both = MODEL.replace("studies:", HEAT)
    report = check(both)
    assert report.ok and report.model is not None, [str(p) for p in report.problems]
    assert report.model.held_properties == ()
    assert report.model.material_of("beam") is report.model.materials[0].material
    said = refusal(check(both, "300 degC"))
    assert said.startswith("physics.solid.material_temperature physics solid: ")
    assert "this one has temperature, which the tables of the materials follow" in said


def test_a_region_has_one_temperature() -> None:
    both = MODEL.replace("studies:", CURRENT)
    hot = "type: electric_currents\n    material_temperature: 100 degC"
    both = both.replace("type: electric_currents", hot)
    said = refusal(check(both))
    assert (
        "physics.electric.material_temperature region beam: physics solid reads its material at "
        "20 degC and physics electric at 100 degC; give both the same material_temperature" in said
    )
    assert value(check(both, "100 degC"), "youngs_modulus") == pytest.approx(207e9)


def test_the_principal_values_are_read_too() -> None:
    text = MODEL.replace(STEEL, PRINCIPAL).replace("solid_mechanics", "electric_currents")
    report = check(text.replace("fixed", "ground"), "50 degC", "electric_currents")
    assert report.ok and report.model is not None, [str(p) for p in report.problems]
    material = report.model.material_of("beam")
    assert material is not None
    model = material.get_property("electrical_conductivity").model
    assert isinstance(model, PrincipalModel) and model.is_constant
    assert model.matrix(3)[0][0] == pytest.approx(2.0)


@pytest.mark.parametrize(
    ("young", "said"),
    [
        ("{expression: '212[GPa] - 50[MPa/K]*(temperature - 293[K])'}", "temperature"),
        ("{table: {pressure: [1 bar, 2 bar], value: [1 GPa, 2 GPa]}}", "tabulated in pressure"),
    ],
)
def test_expressions_and_other_tables_still_need_their_field(young: str, said: str) -> None:
    text = MODEL.replace(STEEL, STEEL[:-1] + f", properties: {{youngs_modulus: {young}}}}}")
    assert said in refusal(check(text))


def test_a_temperature_under_another_name_is_not_ignored() -> None:
    state = (
        "state_variables:\n"
        "  warmth: {physics: solid, unit: K, rate: '1[K/s]', initial: 293 K}\nstudies:"
    )
    step = "{type: transient, span: {end: 1 s, step: 1 s}}"
    text = MODEL.replace("studies:", state).replace("{type: stationary}", step)
    assert "youngs_modulus is tabulated in temperature, which" in refusal(check(text))


def test_what_changes_nothing_or_is_out_of_its_range_is_a_warning() -> None:
    constants = MODEL.replace(
        STEEL,
        "{regions: beam, properties: {youngs_modulus: {value: 200 GPa, valid_for: {temperature: "
        "[20 degC, 20 degC]}}, poissons_ratio: 0.3}}",
    )
    assert not check(constants).warnings
    assert not any("outside" in str(w) for w in check(constants, "25 degC").warnings)
    said = [w.message for w in check(constants, "400 degC").warnings]
    assert any(
        "youngs_modulus is read at 400 degC, and it is valid from 20 degC" in w for w in said
    )
    assert any("material_temperature changes nothing" in w for w in said)


@pytest.mark.parametrize(
    ("at", "said"),
    [
        ("20", "must have the dimension of"),
        ("5 m", "must have the dimension of"),
        ("-1 K", "must be greater than -273.15 degC"),
        ("{expression: '300[K]'}", "must be a constant value with a unit"),
    ],
)
def test_it_is_one_temperature(at: str, said: str) -> None:
    found = refusal(check(at=at))
    assert found.startswith("physics.solid.material_temperature ") and said in found
