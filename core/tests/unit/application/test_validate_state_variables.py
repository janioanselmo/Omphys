"""State variables written by the user (ADR 0042): the block, its checks and its reads."""

from __future__ import annotations

from typing import Any

import pytest

from omphys.domain.expressions import Expression
from omphys.domain.physics import (
    DEFAULT_COUPLING_TOLERANCE,
    StateCoupling,
    StateScheme,
    StateVariableSpec,
    affine_in,
)
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity, UnitError

from .test_validate_model import base, messages, run


def i(name: str) -> Identifier:
    return Identifier(name)


@pytest.mark.parametrize(
    ("text", "affine"),
    [
        ("1[1/s]", True),
        ("-2[1/s]*y", True),
        ("3[1/s] - y/4[s]", True),
        ("a*exp(temperature/1[K])*(1 - y/b*exp(-temperature/1[K]))", True),
        ("if(t < 1[s], 1[1/s] - y/1[s], -y/2[s])", True),
        ("(y + 1)*2[1/s]", True),
        ("y*y/1[s]", False),
        ("exp(y)/1[s]", False),
        ("1[1/s]/y", False),
        ("y^2/1[s]", False),
        ("if(y < 1, 1[1/s], 0[1/s])", False),
    ],
)
def test_affine_in_the_state(text: str, affine: bool) -> None:
    assert affine_in(Expression.parse(text), "y") is affine


def spec(**changes: Any) -> StateVariableSpec:
    values: dict[str, Any] = {
        "name": i("y"),
        "physics": i("heat"),
        "unit": "1",
        "rate": Expression.parse("-y/2[s]"),
        "initial": Quantity.of(1, "1"),
    }
    values.update(changes)
    return StateVariableSpec(**values)


def test_spec_scheme_and_dimensions() -> None:
    affine = spec()
    assert affine.resolved_scheme is StateScheme.EXPONENTIAL
    assert affine.rate_dimension == Quantity.of(1, "1/s").dimension
    nonlinear = spec(rate=Expression.parse("-y*y/2[s]"))
    assert nonlinear.resolved_scheme is StateScheme.IMPLICIT
    explicit = spec(rate=Expression.parse("-y*y/2[s]"), scheme=StateScheme.EXPLICIT)
    assert explicit.resolved_scheme is StateScheme.EXPLICIT
    with pytest.raises(InvariantViolationError, match="needs a rate affine in y"):
        spec(rate=Expression.parse("-y*y/2[s]"), scheme=StateScheme.EXPONENTIAL)
    with pytest.raises(InvariantViolationError, match="not in the unit"):
        spec(initial=Quantity.of(1, "m"))
    with pytest.raises(InvariantViolationError, match="degree"):
        spec(degree=-1)
    with pytest.raises(UnitError):
        spec(unit="blorbs")


def with_state(**state: Any) -> dict[str, Any]:
    data = base()
    data["studies"] = {
        "main": {"steps": [{"type": "transient", "span": {"end": "10 s", "step": "1 s"}}]}
    }
    data["materials"]["copper"]["properties"] = {"density": "8960 kg/m^3"}
    entry: dict[str, Any] = {
        "physics": "heat",
        "unit": "1",
        "rate": "1[1/s]*exp(-(temperature - 300[K])/10[K]) - damage/5[s]",
        "initial": 0,
    }
    entry.update(state)
    data["state_variables"] = {"damage": entry}
    return data


@pytest.mark.parametrize("unit", ["", " "])
def test_an_empty_unit_is_dimensionless(unit: str) -> None:
    variable = spec(unit=unit, initial=Quantity.of(0, "1"), rate=Expression.parse("1[1/s]"))
    assert variable.unit == "1"
    assert variable.rate_dimension == Quantity.of(1, "1/s").dimension


def test_a_state_variable_is_read_like_a_field() -> None:
    data = with_state(regions="slab", degree=0)
    data["output"] = {"region_integrals": {"dead": {"expression": "if(damage > 1, 1, 0)"}}}
    report = run(data)
    assert report.ok, messages(report)
    model = report.model
    assert model is not None
    [state] = model.state_variables
    assert state.name == i("damage")
    assert state.regions == (i("slab"),)
    assert state.degree == 0
    assert state.resolved_scheme is StateScheme.EXPONENTIAL
    assert model.solvers_of("damage") == (i("heat"),)
    assert i("damage") in model.own_fields(model.physics_setup("heat"))
    assert model.state_variables_of("heat") == (state,)
    heat = model.physics_setup("heat")
    assert i("damage") in {f.name for f in heat.other_fields}  # its expressions may read it
    assert str(model.integral_physics(model.output.region_integrals[0]).label) == "heat"


def test_the_rate_reads_parameters_and_gradients() -> None:
    data = with_state(rate="k*norm(grad(temperature))*1[m/K] - damage/tau")
    data["parameters"] = {"k": "2 1/s", "tau": "3 s"}
    report = run(data)
    assert report.ok, messages(report)
    assert report.model is not None
    rate = report.model.state_variables[0].rate
    assert rate is not None
    assert "2" in rate.text


@pytest.mark.parametrize(
    ("state", "message"),
    [
        ({"rate": "1[K/s]"}, "the rate has the dimension of"),
        ({"rate": "1[1/s] +"}, "state_variables.damage.rate"),
        ({"rate": "pressure/1[s]"}, "unknown variable 'pressure'"),
        ({"physics": "flow"}, "unknown physics flow"),
        ({"regions": "core"}, "unknown region core"),
        ({"initial": "1 K"}, "not in the unit"),
        ({"initial": {"expression": "t/1[s]"}}, "may vary only in space"),
        ({"scheme": "exponential", "rate": "damage*damage/1[s]"}, "affine"),
        ({"scheme": "rk4"}, "state_variables.damage.scheme"),
        ({"coupling": "monolithic"}, "state_variables.damage.coupling"),
        ({"coupling_tolerance": 0}, "state_variables.damage.coupling_tolerance"),
        ({"coupling_tolerance": 1.5}, "state_variables.damage.coupling_tolerance"),
        ({"unit": "blorbs"}, "state_variables.damage"),
    ],
)
def test_state_variable_problems(state: dict[str, Any], message: str) -> None:
    assert message in messages(run(with_state(**state)))


def test_a_state_variable_cannot_take_a_field_name() -> None:
    data = with_state()
    data["state_variables"] = {"temperature": data["state_variables"]["damage"]}
    data["state_variables"]["temperature"]["rate"] = "0[K/s]"
    assert "temperature is a solved field" in messages(run(data))


def test_the_coupling_is_explicit_unless_asked() -> None:
    assert spec().coupling is StateCoupling.EXPLICIT
    assert spec().coupling_tolerance == DEFAULT_COUPLING_TOLERANCE
    report = run(with_state(coupling="implicit", coupling_tolerance=1e-6))
    assert report.ok, messages(report)
    assert report.model is not None
    [state] = report.model.state_variables
    assert state.coupling is StateCoupling.IMPLICIT
    assert state.coupling_tolerance == 1e-6
    with pytest.raises(InvariantViolationError, match="coupling_tolerance"):
        spec(coupling_tolerance=0.0)
    with pytest.raises(InvariantViolationError, match="coupling_tolerance"):
        spec(coupling_tolerance=True)


def with_maximum(**state: Any) -> dict[str, Any]:
    data = with_state()
    entry = {"physics": "heat", "unit": "K", "maximum": "temperature", **state}
    data["state_variables"] = {"hottest": entry}
    return data


@pytest.mark.parametrize("unit", ["K", "degC"])
def test_a_maximum_starts_from_zero_and_has_no_scheme(unit: str) -> None:
    report = run(with_maximum(unit=unit))
    assert report.ok, messages(report)
    assert report.model is not None
    [state] = report.model.state_variables
    assert state.rate is None
    assert state.definition == ("maximum", Expression.parse("temperature"))
    assert not state.affine
    assert isinstance(state.initial, Quantity)
    assert state.initial.si_value == 0.0


def test_a_maximum_reads_parameters_and_gradients() -> None:
    data = with_maximum(unit="1", maximum="norm(grad(temperature))/steepest", initial=0.5)
    data["parameters"] = {"steepest": "2 K/m"}
    report = run(data)
    assert report.ok, messages(report)


@pytest.mark.parametrize(
    ("state", "message"),
    [
        ({"rate": "1[K/s]"}, "either a rate or a maximum"),
        ({"maximum": None}, "either a rate or a maximum"),
        ({"maximum": "temperature/1[s]"}, "the maximum has the dimension of"),
        ({"maximum": "temperature +"}, "state_variables.hottest.maximum"),
        ({"maximum": "pressure"}, "unknown variable 'pressure'"),
        ({"maximum": "hottest + 1[K]"}, "reads the state variable hottest"),
        ({"scheme": "implicit"}, "scheme does not apply with maximum"),
        ({"coupling": "implicit"}, "coupling does not apply with maximum"),
        ({"coupling_tolerance": 1e-6}, "coupling_tolerance does not apply with maximum"),
        ({"initial": "1 m"}, "not in the unit"),
    ],
)
def test_maximum_problems(state: dict[str, Any], message: str) -> None:
    assert message in messages(run(with_maximum(**state)))


def test_a_rate_needs_an_initial_value() -> None:
    assert "a rate needs an initial value" in messages(run(with_state(initial=None)))


def test_the_spec_refuses_what_a_maximum_does_not_use() -> None:
    highest = {"rate": None, "maximum": Expression.parse("u")}
    assert spec(**highest).definition[0] == "maximum"
    with pytest.raises(InvariantViolationError, match="either a rate or a maximum"):
        spec(rate=None)
    with pytest.raises(InvariantViolationError, match="scheme"):
        spec(**highest, scheme=StateScheme.EXPLICIT)
    with pytest.raises(InvariantViolationError, match="coupling"):
        spec(**highest, coupling=StateCoupling.IMPLICIT)
    with pytest.raises(InvariantViolationError, match="steady"):
        spec(**highest, steady=Expression.parse("u"))
