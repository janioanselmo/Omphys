"""Expressions and tables in model files (ADR 0015): schema, conversion and located problems."""

import json
from pathlib import Path
from typing import Any

import pytest

from omphys.application.dto.convert import Problem, parameter_value
from omphys.application.dto.schema import ModelDoc
from omphys.application.ports import SourceDocument
from omphys.application.use_cases import validate_model
from omphys.domain.expressions import (
    Dependence,
    Expression,
    ExpressionError,
    Interpolation,
)
from omphys.domain.materials import (
    ConstantModel,
    Extrapolation,
    Material,
    MaterialId,
    Property,
    Reference,
)
from omphys.domain.physics import (
    BoundaryConditionKind,
    BoundaryConditionType,
    FieldVariable,
    ParameterSpec,
    PhysicsInterface,
    SourceType,
)
from omphys.domain.shared import Identifier, Quantity, UnitError

ANYTHING = frozenset(Dependence)


def i(name: str) -> Identifier:
    return Identifier(name)


TOY = PhysicsInterface(
    name=i("toy_heat"),
    variables=(
        FieldVariable(i("temperature"), "K", initial_varies_in=frozenset({Dependence.SPACE})),
    ),
    boundary_condition_types=(
        BoundaryConditionType(
            i("temperature"),
            BoundaryConditionKind.DIRICHLET,
            (ParameterSpec(i("temperature"), "K", varies_in={Dependence.SPACE, Dependence.TIME}),),
        ),
        BoundaryConditionType(
            i("convection"),
            BoundaryConditionKind.ROBIN,
            (
                ParameterSpec(
                    i("heat_transfer_coefficient"),
                    "W/(m**2*K)",
                    minimum=Quantity.of(0, "W/(m**2*K)"),
                    varies_in=ANYTHING,
                ),
                ParameterSpec(i("external_temperature"), "K"),  # constant only
            ),
        ),
    ),
    source_types=(
        SourceType(
            i("heat_source"), (ParameterSpec(i("power_density"), "W/m**3", varies_in=ANYTHING),)
        ),
    ),
    material_properties=(ParameterSpec(i("thermal_conductivity"), "W/(m*K)"),),
)

COPPER = Material(
    MaterialId("metals/copper"),
    "Copper",
    (Property(i("thermal_conductivity"), ConstantModel(Quantity.parse("401 W/(m*K)")), i("b")),),
    (Reference(i("b"), "Handbook, 2020."),),
)


class FakeCatalog:
    def names(self) -> tuple[str, ...]:
        return ("toy_heat",)

    def get(self, name: str) -> PhysicsInterface:
        return TOY


class FakeLibrary:
    def get(self, material_id: MaterialId) -> Material:
        return COPPER


class FakeReader:
    def __init__(self, data: Any, lines: dict[tuple[str | int, ...], int]) -> None:
        self.data = data
        self.lines = lines

    def read(self, path: Path) -> SourceDocument:
        return SourceDocument(self.data, str(path), self.lines)


HOT = ("physics", "heat", "boundary_conditions", 0)
COLD = ("physics", "heat", "boundary_conditions", 1)
SOURCE = ("physics", "heat", "sources", 0)
LINES = {
    HOT: 20,
    (*HOT, "temperature"): 22,
    COLD: 23,
    (*COLD, "heat_transfer_coefficient"): 24,
    (*COLD, "external_temperature"): 25,
    SOURCE: 30,
    (*SOURCE, "power_density"): 31,
    ("physics", "heat", "initial", "temperature"): 40,
}


def base(space: str = "3d") -> dict[str, Any]:
    return {
        "schema_version": 1,
        "name": "slab",
        "geometry": {"space": space, "regions": ["slab"], "boundaries": ["hot", "cold"]},
        "materials": {"copper": {"library": "metals/copper", "regions": "slab"}},
        "physics": {
            "heat": {
                "type": "toy_heat",
                "boundary_conditions": [
                    {
                        "type": "temperature",
                        "boundaries": "hot",
                        "temperature": {"expression": "min(20[degC] + 5[K/min]*t, 80[degC])"},
                    },
                    {
                        "type": "convection",
                        "boundaries": "cold",
                        "heat_transfer_coefficient": {
                            "expression": "1[W/(m^2*K^2)] * abs(temperature - 20[degC])"
                        },
                        "external_temperature": "20 degC",
                    },
                ],
                "sources": [
                    {
                        "type": "heat_source",
                        "power_density": {
                            "table": {
                                "time": ["0 s", "30 s", "10 min"],
                                "value": ["0 W/m^3", "1 MW/m^3", "0 W/m^3"],
                            },
                            "interpolation": "previous",
                            "extrapolation": "error",
                        },
                    }
                ],
                "initial": {"temperature": {"expression": "20[degC] + 10[K/m]*z"}},
            }
        },
        "studies": {
            "main": {"steps": [{"type": "transient", "span": {"end": "10 min", "step": "1 s"}}]}
        },
    }


def run(data: Any):  # type: ignore[no-untyped-def]
    return validate_model(
        Path("model.yaml"), FakeReader(data, LINES), FakeCatalog(), FakeLibrary()
    )


def bc(data: dict[str, Any], index: int) -> dict[str, Any]:
    return data["physics"]["heat"]["boundary_conditions"][index]  # type: ignore[no-any-return]


def only_problem(data: Any) -> Problem:
    report = run(data)
    assert not report.ok
    assert len(report.problems) == 1, "\n".join(str(p) for p in report.problems)
    return report.problems[0]  # type: ignore[no-any-return]


# ----------------------------------------------------------------- happy path


def test_expressions_tables_and_initial_values_convert() -> None:
    report = run(base())
    assert report.ok, [str(p) for p in report.problems]
    heat = report.model.physics_setup("heat")
    temperature = heat.boundary_conditions[0].parameters.value("temperature")
    assert isinstance(temperature, Expression)
    assert temperature.text == "min(20[degC] + 5[K/min]*t, 80[degC])"
    power = heat.sources[0].parameters.value("power_density")
    assert isinstance(power, Expression) and power.table is not None
    assert power.table.variable == "time"
    assert power.table.interpolation is Interpolation.PREVIOUS
    assert power.table.extrapolation is Extrapolation.ERROR
    assert power.table.values[1].si_value == pytest.approx(1e6)
    initial = heat.initial_conditions[0].value
    assert isinstance(initial, Expression)
    assert initial.depends_on() == {Dependence.SPACE}
    assert report.warnings == ()


def test_a_plain_string_is_never_an_expression() -> None:
    data = base()
    bc(data, 0)["temperature"] = "20 degC + 5 K"
    problem = only_problem(data)
    assert problem.location == (*HOT, "temperature")
    assert "cannot read unit" in problem.message or "unit" in problem.message
    assert problem.column is None


def test_constants_still_work_beside_expressions() -> None:
    data = base()
    bc(data, 0)["temperature"] = "300 K"
    data["physics"]["heat"]["initial"] = {"temperature": "20 degC"}
    report = run(data)
    assert report.ok
    heat = report.model.physics_setup("heat")
    assert heat.boundary_conditions[0].parameters.get("temperature") == Quantity.parse("300 K")


# ----------------------------------------------------------------- located problems


def test_dimension_error_has_file_line_field_and_column() -> None:
    data = base()
    bc(data, 0)["temperature"] = {"expression": "20[degC] + 5[K/min]"}
    problem = only_problem(data)
    assert problem.line == 22
    assert problem.column == 10
    assert str(problem) == (
        "model.yaml:22: physics.heat.boundary_conditions[0].temperature: column 10: "
        "cannot add K and K/s\n"
        "    20[degC] + 5[K/min]\n"
        "             ^"
    )


def test_syntax_error_is_located() -> None:
    data = base()
    bc(data, 0)["temperature"] = {"expression": "20[degC] + (5[K/min]*t"}
    problem = only_problem(data)
    assert problem.location == (*HOT, "temperature")
    assert problem.column == 23
    assert "expected ')'" in problem.message


def test_coordinates_follow_the_model_space() -> None:
    data = base("2d")
    data["physics"]["heat"]["initial"] = {"temperature": {"expression": "300[K] + 1[K/m]*z"}}
    problem = only_problem(data)
    assert problem.line == 40
    assert problem.column == 17
    assert "coordinate z does not exist in this model; coordinates: x, y" in problem.message


def test_axisymmetric_models_use_r_and_z() -> None:
    data = base("2d_axisymmetric")
    data["physics"]["heat"]["initial"] = {"temperature": {"expression": "300[K] + 1[K/m]*r"}}
    assert run(data).ok


def test_dependence_not_allowed_is_located_at_the_variable() -> None:
    data = base()
    bc(data, 0)["temperature"] = {"expression": "300[K] + 0.01*temperature"}
    problem = only_problem(data)
    assert problem.column == 15
    assert problem.message == "temperature cannot vary in field; it may vary in: space, time"


def test_constant_only_parameter_refuses_an_expression() -> None:
    data = base()
    bc(data, 1)["external_temperature"] = {"expression": "20[degC]"}
    problem = only_problem(data)
    assert problem.location == (*COLD, "external_temperature")
    assert "external_temperature must be a constant value" in problem.message


def test_table_values_are_bound_checked() -> None:
    data = base()
    bc(data, 1)["heat_transfer_coefficient"] = {
        "table": {"temperature": ["300 K", "400 K"], "value": ["5 W/(m^2*K)", "-1 W/(m^2*K)"]}
    }
    problem = only_problem(data)
    assert problem.line == 24
    assert "heat_transfer_coefficient must be at least 0" in problem.message


def test_expressions_are_not_bound_checked() -> None:
    data = base()
    bc(data, 1)["heat_transfer_coefficient"] = {"expression": "-1[W/(m^2*K)]"}
    assert run(data).ok


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ({"expresion": "1[K]"}, "expected a value with a unit, such as '5 mm', {expression"),
        ({"expression": 5}, "expression: Input should be a valid string"),
        ({"expression": "1[K]", "unit": "K"}, "unit: Extra inputs are not permitted"),
        ({"table": {"time": ["0 s", "1 s"]}}, "a table needs exactly one variable"),
        (
            {"table": {"time": ["0 s", "1 s"], "value": ["1 K", "2 K"]}, "interpolation": "cubic"},
            "interpolation: Input should be 'linear' or 'previous'",
        ),
        ({"table": {"time": ["0 s"], "value": ["1 K"]}}, "needs at least two points"),
        (["1 K"], "expected a value with a unit"),
        (True, "expected a value with a unit"),
    ],
)
def test_malformed_values(value: Any, message: str) -> None:
    data = base()
    bc(data, 0)["temperature"] = value
    problem = only_problem(data)
    assert problem.location == (*HOT, "temperature")
    assert message in problem.message


def test_model_level_problem_time_table_coverage() -> None:
    data = base()
    data["studies"]["main"]["steps"][0]["span"]["end"] = "20 min"
    problem = only_problem(data)
    assert problem.location == (*SOURCE, "power_density")
    assert problem.line == 31
    assert "with extrapolation error, but study main, step 1 needs 0 s to 1200 s" in str(problem)


def test_model_level_problem_time_dependence_in_a_stationary_model() -> None:
    data = base()
    data["studies"]["main"]["steps"] = [{"type": "stationary"}]
    data["physics"]["heat"]["sources"] = []
    report = run(data)
    assert [p.location for p in report.problems] == [(*HOT, "temperature")]
    assert "varies in time, but no transient step solves physics heat" in str(report.problems[0])


# ----------------------------------------------------------------- warnings


def test_absolute_temperature_warning_is_located_but_not_a_problem() -> None:
    data = base()
    bc(data, 0)["temperature"] = {"expression": "20[degC] + 1[K/m]*x + 5[degC]"}
    report = run(data)
    assert report.ok
    (warning,) = report.warnings
    assert warning.line == 22
    assert warning.column == 23
    assert str(warning).startswith(
        "model.yaml:22: physics.heat.boundary_conditions[0].temperature: column 23: "
        "5[degC] is an absolute temperature (278.15 K)"
    )
    assert str(warning).endswith("\n    20[degC] + 1[K/m]*x + 5[degC]\n" + " " * 26 + "^" * 7)


def test_initial_value_warnings() -> None:
    data = base()
    data["physics"]["heat"]["initial"] = {"temperature": {"expression": "1[K/m]*x - 5[degC]"}}
    report = run(data)
    assert report.ok
    assert [w.line for w in report.warnings] == [40]


# ----------------------------------------------------------------- reading values


def test_parameter_value_reads_each_form() -> None:
    assert parameter_value("p", "5 mm") == Quantity.parse("5 mm")
    assert parameter_value("p", 0.5) == Quantity.dimensionless(0.5)
    expression = parameter_value("p", {"expression": "2*x"})
    assert isinstance(expression, Expression)
    table = parameter_value("p", {"table": {"x": ["0 m", "1 m"], "value": [1, 2]}})
    assert isinstance(table, Expression) and table.table is not None
    with pytest.raises(ExpressionError, match="column 4"):
        parameter_value("p", {"expression": "2 +"})
    with pytest.raises(UnitError):
        parameter_value("p", None)
    with pytest.raises(UnitError, match="expression"):
        parameter_value("p", {"neither": 1})


# ----------------------------------------------------------------- JSON Schema


def test_json_schema_offers_the_three_forms() -> None:
    schema = ModelDoc.model_json_schema()
    text = json.dumps(schema)
    for doc in ("BoundaryConditionDoc", "SourceDoc"):
        extra = schema["$defs"][doc]["additionalProperties"]
        assert [s.get("title") for s in extra["anyOf"][2:]] == ["ExpressionDoc", "TableDoc"]
    initial = schema["$defs"]["PhysicsDoc"]["properties"]["initial"]["additionalProperties"]
    assert len(initial["anyOf"]) == 4
    assert '"previous"' in text
