"""Material properties given as expressions (ADR 0045): the document, the checks, the reads."""

from __future__ import annotations

from typing import Any

import pytest

from omphys.domain.expressions import Expression
from omphys.domain.materials import ExpressionModel, Property
from omphys.domain.shared import Identifier, InvariantViolationError

from .test_validate_model import base, messages, run


def with_conductivity(expression: str, **extra: Any) -> dict[str, Any]:
    data = base()
    data["materials"]["copper"]["properties"] = {
        "thermal_conductivity": {"expression": expression, **extra}
    }
    return data


def test_an_expression_property_is_read_and_checked() -> None:
    text = "400[W/(m*K)]*(1 + x/1[m]) + 0.1[W/(m^2*K^2)]*temperature*1[m]"
    report = run(with_conductivity(text))
    assert report.ok, messages(report)
    model = report.model
    assert model is not None
    material = model.material_of("slab")
    assert material is not None
    prop = material.get_property("thermal_conductivity")
    assert isinstance(prop.model, ExpressionModel)
    assert prop.model.variables == (Identifier("temperature"),)
    assert prop.si_unit is None


def test_the_gradient_of_a_field_and_parameters_may_be_read() -> None:
    data = with_conductivity("k0*(1 + (norm(grad(temperature))/1[K/m])^2)")
    data["parameters"] = {"k0": "400 W/(m*K)"}
    report = run(data)
    assert report.ok, messages(report)


def test_the_dimension_must_be_the_property_s() -> None:
    report = run(with_conductivity("400[W/m]"))
    assert "the expression of thermal_conductivity has the dimension of" in messages(report)


def test_an_unknown_name_is_reported() -> None:
    report = run(with_conductivity("400[W/(m*K)]*N"))
    assert "N" in messages(report)
    assert not report.ok


def test_a_field_no_physics_solves_is_reported() -> None:
    data = base()
    data["materials"]["copper"]["properties"] = {
        "thermal_conductivity": {"expression": "400[W/(m*K)]*(1 + concentration/1[mol/m^3])"}
    }
    assert not run(data).ok


def test_value_table_and_expression_are_exclusive() -> None:
    report = run(with_conductivity("400[W/(m*K)]", value="400 W/(m*K)"))
    assert "give exactly one of 'value', 'table', 'expression' or 'model'" in messages(report)


def test_state_and_global_variables_may_be_read() -> None:
    data = with_conductivity("400[W/(m*K)]*(1 + damage) + G")
    data["studies"] = {
        "main": {"steps": [{"type": "transient", "span": {"end": "10 s", "step": "1 s"}}]}
    }
    data["materials"]["copper"]["properties"]["density"] = "8960 kg/m^3"
    data["state_variables"] = {
        "damage": {"physics": "heat", "rate": "-damage/5[s]", "initial": 0},
    }
    data["global_variables"] = {"G": {"unit": "W/(m*K)", "initial": "1 W/(m*K)"}}
    report = run(data)
    assert report.ok, messages(report)
    model = report.model
    assert model is not None
    assert not [n for n in model.field_needs() if str(n.field) in {"damage", "G"}]


def test_a_parse_error_is_located() -> None:
    report = run(with_conductivity("400[W/(m*K)] *"))
    assert not report.ok


def test_a_table_or_a_test_function_is_not_an_expression_property() -> None:
    with pytest.raises(InvariantViolationError, match="test"):
        ExpressionModel(Expression.parse("test(temperature)*1[W/(m*K)]"))
    model = ExpressionModel(Expression.parse("1[W/(m*K)]*(1 + t/1[s])"))
    assert model.variables == ()
    assert Property(Identifier("k"), model, Identifier("x")).si_unit is None
