import math

import pytest

from omphys.domain.shared import InvariantViolationError, Quantity, UnitError


@pytest.mark.parametrize(
    ("value", "unit", "si_value", "si_unit"),
    [
        (5, "mm", 0.005, "m"),
        (1, "km", 1000.0, "m"),
        (2.5, "g/cm**3", 2500.0, "kg/m**3"),
        (10, "mS/cm", 1.0, "A**2*s**3/kg/m**3"),
        (1, "W/(m*K)", 1.0, "kg*m/K/s**3"),
        (60, "min", 3600.0, "s"),
    ],
)
def test_converts_to_si(value: float, unit: str, si_value: float, si_unit: str) -> None:
    quantity = Quantity.of(value, unit)
    assert quantity.si_value == pytest.approx(si_value)
    assert quantity.si_unit == si_unit


def test_absolute_temperature_in_celsius() -> None:
    assert Quantity.of(20, "degC").si_value == pytest.approx(293.15)
    assert Quantity.of(20, "degC").si_unit == "K"


def test_temperature_difference_in_celsius() -> None:
    rise = Quantity.of(20, "degC", difference=True)
    assert rise.si_value == pytest.approx(20.0)
    assert rise.si_unit == "K"


def test_fahrenheit_absolute_and_difference() -> None:
    assert Quantity.of(32, "degF").si_value == pytest.approx(273.15)
    assert Quantity.of(9, "degF", difference=True).si_value == pytest.approx(5.0)


def test_degree_inside_compound_unit_is_a_difference() -> None:
    specific_heat = Quantity.of(385, "J/(kg*degC)")
    assert specific_heat == Quantity.of(385, "J/(kg*K)")


def test_difference_flag_does_not_change_multiplicative_units() -> None:
    assert Quantity.of(5, "mm", difference=True) == Quantity.of(5, "mm")


@pytest.mark.parametrize(
    ("text", "si_value", "si_unit"),
    [
        ("5 mm", 0.005, "m"),
        ("  -3.5e2 W  ", -350.0, "kg*m**2/s**3"),
        ("1.2e3 W/(m*K)", 1200.0, "kg*m/K/s**3"),
        (".5 m", 0.5, "m"),
        ("20 degC", 293.15, "K"),
        ("42", 42.0, ""),
    ],
)
def test_parse(text: str, si_value: float, si_unit: str) -> None:
    quantity = Quantity.parse(text)
    assert quantity.si_value == pytest.approx(si_value)
    assert quantity.si_unit == si_unit


def test_parse_difference() -> None:
    assert Quantity.parse("20 degC", difference=True).si_value == pytest.approx(20.0)


@pytest.mark.parametrize("text", ["", "mm", "five mm", "e3 m"])
def test_parse_rejects_text_without_a_number(text: str) -> None:
    with pytest.raises(UnitError):
        Quantity.parse(text)


@pytest.mark.parametrize("unit", ["furlongz", "m/", "**"])
def test_rejects_unknown_units(unit: str) -> None:
    with pytest.raises(UnitError):
        Quantity.of(1, unit)


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_rejects_non_finite_values(value: float) -> None:
    with pytest.raises(InvariantViolationError, match="finite"):
        Quantity.of(value, "m")


@pytest.mark.parametrize("value", [True, "5", None])
def test_rejects_non_numeric_values(value: object) -> None:
    with pytest.raises(InvariantViolationError, match="real number"):
        Quantity.of(value, "m")  # type: ignore[arg-type]


def test_constructor_validates_too() -> None:
    with pytest.raises(InvariantViolationError):
        Quantity(si_value=math.nan, si_unit="m")
    assert isinstance(Quantity(si_value=3, si_unit="m").si_value, float)


def test_dimensionless() -> None:
    emissivity = Quantity.dimensionless(0.9)
    assert emissivity.is_dimensionless
    assert emissivity.si_value == pytest.approx(0.9)
    assert Quantity.of(50, "percent").si_value == pytest.approx(0.5)
    assert not Quantity.of(1, "m").is_dimensionless


def test_to_other_unit() -> None:
    assert Quantity.of(0.005, "m").to("mm") == pytest.approx(5.0)
    assert Quantity.of(293.15, "K").to("degC") == pytest.approx(20.0)
    assert Quantity.of(20, "K").to("degC", difference=True) == pytest.approx(20.0)


def test_to_incompatible_unit() -> None:
    with pytest.raises(UnitError, match="cannot express"):
        Quantity.of(1, "m").to("s")


def test_round_trip_through_si() -> None:
    conductivity = Quantity.of(401, "W/(m*K)")
    assert conductivity.to("W/(cm*degC)") == pytest.approx(4.01)


def test_dimension_checks() -> None:
    conductivity = Quantity.of(401, "W/(m*K)")
    assert conductivity.has_dimension_of("W/(m*degC)")
    assert not conductivity.has_dimension_of("W/m")
    assert conductivity.require_dimension("W/(m*K)") is conductivity
    assert Quantity.of(20, "degC").has_dimension_of("degC")
    with pytest.raises(UnitError, match="thermal conductivity must have the dimension"):
        conductivity.require_dimension("W/m", name="thermal conductivity")


def test_equality_and_hash_use_si() -> None:
    assert Quantity.of(1000, "mm") == Quantity.of(1, "m")
    assert hash(Quantity.of(1000, "mm")) == hash(Quantity.of(1, "m"))
    assert Quantity.of(1, "m") != Quantity.of(1, "s")


def test_str() -> None:
    assert str(Quantity.of(5, "mm")) == "0.005 m"
    assert str(Quantity.dimensionless(2)) == "2"


def test_is_immutable() -> None:
    quantity = Quantity.of(1, "m")
    with pytest.raises(AttributeError):
        quantity.si_value = 2.0  # type: ignore[misc]
