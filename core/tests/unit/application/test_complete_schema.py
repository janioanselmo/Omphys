"""The complete model schema is generated from what the modules declare (ADR 0036)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict

from omphys.application.dto.complete_schema import (
    JSON_SCHEMA_DIALECT,
    complete_model_schema,
    parameter_schema,
)
from omphys.application.dto.schema import ModelDoc
from omphys.domain.cosimulation import (
    CoSimulationKeys,
    CoSimulationType,
    ExchangePlace,
    FlagSpec,
    SettingKind,
    SettingSpec,
)
from omphys.domain.coupling import CouplingDataFile, CouplingInterface, CouplingRole, RoleField
from omphys.domain.expressions import Dependence
from omphys.domain.geometry import Space
from omphys.domain.physics import (
    BoundaryConditionKind,
    BoundaryConditionType,
    ConfigurablePhysics,
    ConfiguredPhysics,
    EquationBlock,
    FieldVariable,
    ParameterKind,
    ParameterSpec,
    PhysicsInterface,
    PhysicsOption,
    Placement,
    SourceType,
)
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity

# The engine environment (conda, integration jobs) has no jsonschema; the unit job has.
jsonschema = pytest.importorskip("jsonschema")


def _spec(name: str, unit: str, **kwargs: Any) -> ParameterSpec:
    return ParameterSpec(Identifier(name), unit, **kwargs)


GLOW = PhysicsInterface(
    Identifier("glow"),
    (FieldVariable(Identifier("brightness"), "cd/m^2", description="How bright."),),
    boundary_condition_types=(
        BoundaryConditionType(
            Identifier("lamp"),
            BoundaryConditionKind.NEUMANN,
            (
                _spec(
                    "power",
                    "W/m^2",
                    minimum=Quantity.of(0, "W/m^2"),
                    exclusive_minimum=True,
                    varies_in=frozenset({Dependence.TIME, Dependence.SPACE}),
                    description="Light power per area.",
                ),
                _spec("group", "", kind=ParameterKind.IDENTIFIER, required=False),
            ),
            description="A lamp on a surface.",
            placement=Placement.ANY,
            symbol="light",
        ),
    ),
    source_types=(SourceType(Identifier("glowing"), (_spec("rate", "cd/(m^2*s)"),)),),
    material_properties=(
        _spec("opacity", ""),
        _spec("density", "kg/m^3", required=False, needed_by_transient=True),
    ),
    degrees=(1, 2),
    options=(
        PhysicsOption(Identifier("model"), ("linear", "saturating"), "linear"),
        PhysicsOption(Identifier("inertia"), ("true", "false"), "true"),
    ),
    parameters=(_spec("ambient", "cd/m^2", required=False, default=Quantity.of(1, "cd/m^2")),),
)

SHINE = CouplingInterface(
    Identifier("shine"),
    (
        CouplingRole(
            Identifier("source"),
            (FieldVariable(Identifier("brightness"), "cd/m^2"),),
            physics_types=(Identifier("glow"),),
        ),
        CouplingRole(
            Identifier("target"),
            (FieldVariable(Identifier("temperature"), "K"),),
            residual_unit="W/m^3",
            material_properties=(_spec("absorptivity", ""),),
        ),
    ),
    writes=(Identifier("target"),),
    reads=(RoleField(Identifier("source"), Identifier("brightness")),),
    parameters=(_spec("efficiency", "", minimum=Quantity.of(0, ""), maximum=Quantity.of(1, "")),),
)


class FakeSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    blob: str


def _model(**physics: Any) -> dict[str, Any]:
    return {
        "schema_version": 2,
        "name": "m",
        "geometry": {"space": "2d", "regions": "lit", "boundaries": ["edge"]},
        "physics": {"g": {"type": "glow", **physics}},
        "studies": {"s": {"steps": [{"type": "stationary"}]}},
    }


@pytest.fixture(scope="module")
def schema() -> dict[str, Any]:
    out = complete_model_schema([GLOW], [SHINE], [FakeSource], problems=["broken: failed"])
    jsonschema.Draft202012Validator.check_schema(out)
    return out


def _errors(schema: dict[str, Any], instance: dict[str, Any]) -> list[str]:
    validator = jsonschema.Draft202012Validator(schema)
    return [e.message for e in validator.iter_errors(instance)]


def test_dialect_and_problems_are_given(schema: dict[str, Any]) -> None:
    assert schema["$schema"] == JSON_SCHEMA_DIALECT
    assert schema["x-omphys-problems"] == ["broken: failed"]


def test_without_modules_it_is_the_plain_schema() -> None:
    plain = ModelDoc.model_json_schema()
    out = complete_model_schema([], [])
    assert {k: v for k, v in out.items() if k != "$schema"} == plain


def _references(node: Any) -> set[str]:
    if isinstance(node, dict):
        here = {node["$ref"]} if isinstance(node.get("$ref"), str) else set()
        return here.union(*(_references(v) for v in node.values()))
    return set().union(*(_references(v) for v in node)) if isinstance(node, list) else set()


def test_every_reference_is_defined(schema: dict[str, Any]) -> None:
    assert _references(schema) <= {f"#/$defs/{name}" for name in schema["$defs"]}


@pytest.mark.parametrize(
    "power",
    [{"table": {"time": ["0 s", "1 s"], "value": ["1 W/m^2", "2 W/m^2"]}}, {"expression": "1"}],
)
def test_a_condition_takes_a_table_or_an_expression(
    schema: dict[str, Any], power: dict[str, Any]
) -> None:
    lamp = {"type": "lamp", "boundaries": "edge", "power": power}
    assert _errors(schema, _model(boundary_conditions=[lamp])) == []
    assert _errors(schema, _model(boundary_conditions=[{**lamp, "power": {"tabel": {}}}]))


def test_a_fake_module_condition_appears(schema: dict[str, Any]) -> None:
    lamp = schema["$defs"]["BoundaryCondition.glow.lamp"]
    assert lamp["properties"]["type"] == {"const": "lamp"}
    assert lamp["required"] == ["type", "boundaries", "power"]
    assert lamp["x-omphys-placement"] == "any"
    assert lamp["x-omphys-kind"] == "neumann"
    assert lamp["x-omphys-symbol"] == "light"
    assert lamp["properties"]["boundaries"]["x-omphys-picks"] == ["boundaries", "interfaces"]
    power = lamp["properties"]["power"]
    assert power["x-omphys-unit"] == "W/m^2"
    assert power["x-omphys-dimension"] == "W/m^2"
    assert power["x-omphys-varies-in"] == ["space", "time"]
    assert power["x-omphys-minimum"] == "0 W/m^2"
    assert power["x-omphys-exclusive-minimum"] is True
    assert power["description"] == "Light power per area."
    assert lamp["properties"]["group"]["x-omphys-kind"] == "identifier"


def test_a_good_model_passes(schema: dict[str, Any]) -> None:
    model = _model(
        boundary_conditions=[{"type": "lamp", "boundaries": "edge", "power": "3 W/m^2"}],
        sources=[{"type": "glowing", "rate": "1 cd/(m^2*s)"}],
        options={"model": "saturating"},
        discretization={"degree": 2, "quadrature_degree": 4},
        parameters={"ambient": "2 cd/m^2"},
    )
    model["geometry"]["source"] = {"blob": "x"}
    assert _errors(schema, model) == []


@pytest.mark.parametrize(
    "physics",
    [
        {"boundary_conditions": [{"type": "lamp", "boundaries": ["edge"]}]},  # no power
        {"boundary_conditions": [{"type": "lens", "boundaries": ["edge"]}]},  # unknown type
        {"boundary_conditions": [{"type": "lamp", "boundaries": [], "power": "1 W/m^2"}]},
        {"sources": [{"type": "glowing", "rate": "1 cd/(m^2*s)", "extra": "2"}]},
        {"options": {"model": "quadratic"}},
        {"options": {"model": True}},
        {"options": {"inertia": "yes"}},
        {"options": {"inertia": 1.5}},
        {"options": {"other": "linear"}},
        {"discretization": {"degree": 3}},
        {"discretization": {"degree": 1, "unknown_section": {}}},
        {"discretization": {"degree": 1, "quadrature_degree": 0}},
        {"parameters": {"unknown": "1 cd/m^2"}},
    ],
)
def test_a_bad_physics_setup_fails(schema: dict[str, Any], physics: dict[str, Any]) -> None:
    assert _errors(schema, _model(**physics))


@pytest.mark.parametrize("value", [True, False, "true", "false"])
def test_a_flag_option_is_taken_with_and_without_quotes(
    schema: dict[str, Any], value: object
) -> None:
    assert not _errors(schema, _model(options={"inertia": value}))


def test_bodies_only_where_the_physics_reports_them(schema: dict[str, Any]) -> None:
    groups = {"bodies": {"particle": ["core", "coat"], "rod": "rod"}}
    assert _errors(schema, _model(**groups))  # glow reports nothing per body
    out = complete_model_schema([replace(GLOW, bodies="The pull on each body.")], [])
    assert not _errors(out, _model(**groups))
    assert _errors(out, _model(bodies={"particle": 3}))
    then = out["$defs"]["PhysicsDoc"]["allOf"][0]["then"]["properties"]
    assert then["bodies"] == {"description": "The pull on each body."}
    # a mapping of groups: the names to pick are in each one, not in the mapping
    bodies = out["$defs"]["PhysicsDoc"]["properties"]["bodies"]
    assert "x-omphys-picks" not in bodies
    assert bodies["additionalProperties"]["x-omphys-picks"] == ["regions"]


def test_physics_types_and_details(schema: dict[str, Any]) -> None:
    doc = schema["$defs"]["PhysicsDoc"]
    assert doc["properties"]["type"]["enum"] == ["glow"]
    then = doc["allOf"][0]["then"]["properties"]
    assert then["options"]["properties"]["model"] == {
        "enum": ["linear", "saturating"],
        "default": "linear",
        "x-omphys-title": "Model",
        "x-omphys-titles": {"linear": "Linear", "saturating": "Saturating"},
    }
    assert then["discretization"]["properties"]["degree"] == {"enum": [1, 2], "default": 1}
    assert then["parameters"]["properties"]["ambient"]["default"] == "1 cd/m^2"
    assert then["initial"]["properties"]["brightness"]["x-omphys-unit"] == "cd/m^2"
    assert _errors(schema, {**_model(), "physics": {"g": {"type": "dark"}}})


def test_material_properties_say_who_reads_them(schema: dict[str, Any]) -> None:
    named = schema["$defs"]["MaterialDoc"]["properties"]["properties"]["properties"]
    assert named["opacity"]["x-omphys-needed-by"] == {"glow": "always"}
    assert named["density"]["x-omphys-needed-by"] == {"glow": "transient"}
    assert named["absorptivity"]["x-omphys-needed-by"] == {"shine": "always"}
    assert named["density"]["x-omphys-dimension"] == "kg/m^3"


def test_couplings_have_their_roles_and_parameters(schema: dict[str, Any]) -> None:
    doc = schema["$defs"]["CouplingDoc"]
    assert doc["properties"]["type"]["enum"] == ["shine"]
    then = doc["allOf"][0]["then"]["properties"]
    assert then["physics"]["required"] == ["source", "target"]
    assert then["physics"]["properties"]["source"]["x-omphys-physics-types"] == ["glow"]
    assert then["efficiency"]["x-omphys-maximum"] == "1"
    good = {"type": "shine", "physics": {"source": "g", "target": "g"}, "efficiency": 0.5}
    assert _errors(schema, {**_model(), "couplings": {"c": good}}) == []
    bad = {"type": "shine", "physics": {"source": "g"}}
    assert _errors(schema, {**_model(), "couplings": {"c": bad}})


def test_geometry_source_lists_the_adapter_models(schema: dict[str, Any]) -> None:
    source = schema["$defs"]["GeometryDoc"]["properties"]["source"]
    assert source["anyOf"] == [{"$ref": "#/$defs/FakeSource"}, {"type": "null"}]
    model = _model()
    model["geometry"]["source"] = {"blob": "x", "other": 1}
    assert _errors(schema, model)


def test_conflicting_definitions_are_refused() -> None:
    class PhysicsDoc(BaseModel):  # same name as a ModelDoc definition
        x: int

    with pytest.raises(ValueError, match="PhysicsDoc"):
        complete_model_schema([], [], [PhysicsDoc])


def test_a_coupling_of_several_physics_with_a_data_file() -> None:
    mix = CouplingInterface(
        Identifier("mix"),
        (
            CouplingRole(
                Identifier("species"),
                (FieldVariable(Identifier("amount"), "mol/m^3"),),
                residual_unit="mol/(m^3*s)",
                several=True,
            ),
            CouplingRole(
                Identifier("heat"), (FieldVariable(Identifier("t"), "K"),), optional=True
            ),
        ),
        writes=(Identifier("species"),),
        data_file=CouplingDataFile(Identifier("file"), dict, "What it reads."),
    )
    checker = jsonschema.Draft202012Validator(complete_model_schema([GLOW], [mix], []))

    def accepts(**entry: Any) -> bool:
        model = {**_model(), "couplings": {"m": {"type": "mix", **entry}}}
        return not list(checker.iter_errors(model))

    assert accepts(file="mix.yml", physics={"species": {"A": "g"}})
    assert accepts(file="mix.yml", physics={"species": {"A": "g"}, "heat": "h"})
    assert not accepts(physics={"species": {"A": "g"}})
    assert not accepts(file="mix.yml", physics={"species": "g"})
    assert not accepts(file="mix.yml", physics={"species": {}})
    assert not accepts(file="mix.yml", physics={"species": {"A": "g"}, "heat": {"A": "g"}})


def test_a_dimensionless_parameter_takes_a_number() -> None:
    forms = parameter_schema(_spec("ratio", ""))["anyOf"]
    assert {"type": "number", "description": "A dimensionless value."} in forms
    assert parameter_schema(_spec("ratio", ""))["x-omphys-dimension"] == "dimensionless"


def _shared(kind: str, interface: dict[str, Any], **keys: Any) -> dict[str, Any]:
    block = {"type": kind, "study": "s", "interfaces": {"edge": interface}, **keys}
    return {**_model(), "co_simulation": block}


def test_a_co_simulation_has_the_keys_its_type_declares() -> None:
    details = (SettingSpec(Identifier("way")), _spec("tolerance", "K", required=False))
    keys = CoSimulationKeys(
        block=(
            SettingSpec(
                Identifier("way"),
                required=False,
                choices=("a", "b"),
                default="a",
                settings=details,
            ),
        ),
        interface=(
            _spec("current", "A", varies_in=frozenset({Dependence.TIME})),
            SettingSpec(
                Identifier("share"), required=False, kind=SettingKind.NUMBER, minimum=0, maximum=1
            ),
        ),
        place=ExchangePlace.REGIONS,
        writes=False,
    )
    told = CoSimulationType("told", dict, keys=keys, description="Another program.")
    silent = CoSimulationType("silent", dict)
    schema = complete_model_schema([GLOW], [], co_simulations=[told, silent])
    doc = schema["$defs"]["CoSimulationDoc"]
    assert doc["properties"]["type"]["enum"] == ["silent", "told"]
    assert [rule["then"]["description"] for rule in doc["allOf"]] == ["Another program."]
    checker = jsonschema.Draft202012Validator(schema)

    def accepts(kind: str, interface: dict[str, Any], **keys: Any) -> bool:
        return not list(checker.iter_errors(_shared(kind, interface, **keys)))

    good = {"physics": "g", "regions": "lit", "current": "1 A", "read": {"q": "W/m^3"}}
    table = {"table": {"time": ["0 s"], "value": ["1 A"]}}
    assert accepts("told", good, step=1, way="b")
    assert accepts("told", {**good, "current": table, "share": 0.5, "boundaries": []})
    assert accepts("told", good, way={"way": "a", "tolerance": "1 mK"})
    for wrong in (
        {"current": {"expression": "t"}},
        {"share": 2},
        {"colour": "red"},
        {"boundaries": ["edge"]},
        {"write": {"T": {}}},
    ):
        assert not accepts("told", {**good, **wrong}), wrong
    for missing in ("regions", "current", "physics"):
        assert not accepts("told", {k: v for k, v in good.items() if k != missing})
    assert not accepts("told", good, way="c") and not accepts("told", good, colour="red")
    assert accepts("silent", {"physics": "g", "anything": 1}, colour="red")  # it is left open


def _never(equation: EquationBlock, space: Space) -> ConfiguredPhysics:
    raise AssertionError


def test_what_is_read_and_written_is_told_and_restricts_nothing() -> None:
    """ADR 0053: forms offer what is declared, and the reader still does the check."""
    keys = CoSimulationKeys(
        read_flags=(FlagSpec(Identifier("each"), "per node"),),
        flux_forms=(FlagSpec(Identifier("whole"), "all of it"), FlagSpec(Identifier("part"))),
    )
    types = [CoSimulationType("told", dict, keys=keys), CoSimulationType("silent", dict)]
    flows = (Identifier("light"),)
    written = ConfigurablePhysics(Identifier("mine"), _never, boundary_flows=flows)
    quiet = ConfigurablePhysics(Identifier("quiet"), _never)
    glow = replace(GLOW, boundary_flows=flows)
    schema = complete_model_schema([glow, written, quiet], [], co_simulations=types)
    defs = schema["$defs"]
    told = {
        rule["if"]["properties"]["type"]["const"]: rule["then"].get("x-omphys-boundary-flows")
        for rule in defs["PhysicsDoc"]["allOf"]
    }
    assert told == {"glow": ["light"], "mine": ["light"]}
    ends = defs["CoSimulationInterface.told"]["properties"]
    assert ends["read"]["x-omphys-read-flags"] == {"each": "per node"}
    assert ends["write"]["x-omphys-flux-forms"] == {"whole": "all of it", "part": ""}
    plain = complete_model_schema([GLOW], [])["$defs"]
    assert "x-omphys-boundary-flows" not in plain["PhysicsDoc"]["allOf"][0]["then"]
    checker = jsonschema.Draft202012Validator(schema)
    odd = {"physics": "g", "read": {"a": {"name": "a", "unit": "K", "x": 1}}, "write": {"b": {}}}
    assert not list(checker.iter_errors(_shared("told", odd)))


def test_a_flow_is_declared_once() -> None:
    with pytest.raises(InvariantViolationError, match="repeats boundary quantities: light"):
        replace(GLOW, boundary_flows=(Identifier("light"), Identifier("light")))


def test_advanced_fields_are_marked_and_nothing_required_is(schema: dict[str, Any]) -> None:
    """``x-omphys-advanced`` is a hint for forms, on fields that may be left out."""
    marked = {
        (name, key)
        for name, definition in schema["$defs"].items()
        for key, rule in definition.get("properties", {}).items()
        if isinstance(rule, dict) and rule.get("x-omphys-advanced")
    }
    assert {("PhysicsDoc", "discretization"), ("MeshDoc", "adaptive")} <= marked
    assert not [(n, k) for n, k in marked if k in schema["$defs"][n].get("required", ())]


def test_only_a_configured_physics_takes_an_equation(schema: dict[str, Any]) -> None:
    assert _errors(schema, _model(equation={"diffusion": 1}))


def test_titles_are_those_declared_or_made_from_the_name(schema: dict[str, Any]) -> None:
    option = PhysicsOption(
        Identifier("inertia"), ("true", "false"), "true", choice_titles=(("false", "Creeping"),)
    )
    out = complete_model_schema(
        [replace(GLOW, title="Glow, slow", area="light", synonyms=("shine",), options=(option,))],
        [],
        [],
    )
    kinds = out["$defs"]["PhysicsDoc"]["properties"]["type"]
    assert kinds["x-omphys-titles"] == {"glow": "Glow, slow"}
    assert kinds["x-omphys-areas"] == {"glow": "light"}
    assert kinds["x-omphys-synonyms"] == {"glow": ["shine"]}
    then = out["$defs"]["PhysicsDoc"]["allOf"][0]["then"]["properties"]
    assert then["options"]["properties"]["inertia"]["x-omphys-titles"] == {
        "true": "Yes",
        "false": "Creeping",
    }
    assert out["$defs"]["BucklingDoc"]["x-omphys-title"] == "Linear buckling"
    damped = out["$defs"]["EigenfrequencyDoc"]["properties"]["damped"]
    assert damped["x-omphys-title"] == "With damping"
    kinds = schema["$defs"]["PhysicsDoc"]["properties"]["type"]
    assert (kinds["x-omphys-titles"], kinds["x-omphys-areas"]) == ({"glow": "Glow"}, {})


def test_a_physics_says_what_it_is() -> None:
    told = replace(GLOW, description="Light from a hot body.")
    out = complete_model_schema([told, replace(told, name=Identifier("dark"), description="")], [])
    dark, glow = (rule["then"] for rule in out["$defs"]["PhysicsDoc"]["allOf"])
    assert glow["description"] == "Light from a hot body."
    assert "description" not in dark


def test_every_type_and_parameter_has_a_title(schema: dict[str, Any]) -> None:
    variants = [d for n, d in schema["$defs"].items() if n.startswith(("BoundaryC", "Source."))]
    assert variants
    for variant in (v for v in variants if "additionalProperties" in v and "type" in v):
        assert variant.get("x-omphys-title") or variant["additionalProperties"] is not False
        for key, rule in variant["properties"].items():
            if "x-omphys-unit" in rule:
                assert rule["x-omphys-title"], key
