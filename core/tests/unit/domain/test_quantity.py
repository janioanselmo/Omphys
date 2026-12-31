import math
import re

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


@pytest.mark.parametrize(
    ("value", "text"),
    [
        ("50 W/(m^2)", "50 W/m^2"),  # si_unit kg/s**3
        ("12 kV", "12000 V"),
        ("200 GPa", "2e+11 Pa"),
        ("45 W/(m*K)", "45 W/(m*K)"),
        ("2 cm^2/s", "0.0002 m^2/s"),
        ("20 degC", "293.15 K"),
        ("9.81 m/s^2", "9.81 m/s**2"),  # no named unit: base units
        ("3 mol/m^3", "3 mol/m**3"),
    ],
)
def test_str_names_the_derived_unit_and_reads_back(value: str, text: str) -> None:
    quantity = Quantity.parse(value)
    assert str(quantity) == text
    assert Quantity.parse(str(quantity)) == quantity  # the value stays in SI


def test_dimension_error_names_the_unit() -> None:
    expected = r"k must have the dimension of 'W/\(m\*K\)', got 50 W/m\^2$"
    with pytest.raises(UnitError, match=expected):
        Quantity.parse("50 W/m^2").require_dimension("W/(m*K)", name="k")


def test_is_immutable() -> None:
    quantity = Quantity.of(1, "m")
    with pytest.raises(AttributeError):
        quantity.si_value = 2.0  # type: ignore[misc]


@pytest.mark.parametrize(
    ("text", "hint"),
    [
        ("1,5 mm", "use a point for decimals: 1.5 mm"),
        ("-0,25", "use a point for decimals: -0.25"),
        ("1,5e-3 m", "use a point for decimals: 1.5e-3 m"),
        ("1,500 m", "decimals, 1.500 m, and nothing between thousands, 1500 m"),
        ("0,001", "use a point for decimals: 0.001"),
        ("1.500,5 m", "as in 1.5, and nothing between thousands"),
        ("1,500,000", "as in 1.5, and nothing between thousands"),
    ],
)
def test_a_comma_is_refused_with_what_to_write(text: str, hint: str) -> None:
    with pytest.raises(UnitError, match=re.escape(hint)):
        Quantity.parse(text)


@pytest.mark.parametrize(
    "unit",
    ["9**9**9", "m^9^9^9", "m**(9**9)", "9**9999999", "K**-999999999", "m**1e400", "9⁹⁹⁹⁹⁹⁹⁹"],
)
def test_a_unit_with_a_huge_power_is_refused_at_once(unit: str) -> None:
    """pint works the powers out first: some of these would take for ever."""
    with pytest.raises(UnitError, match="a power is too high"):
        Quantity.of(1, unit)


@pytest.mark.parametrize("unit", ["m**m", "m*(((", "m/0", "50[W/m^2]"])
def test_a_text_that_is_no_unit_is_refused_without_the_words_of_python(unit: str) -> None:
    with pytest.raises(UnitError) as info:
        Quantity.of(1, unit)
    assert str(info.value) == f"cannot read unit {unit!r}: write it as in W/(m*K) or kg/m^3"


def test_a_very_long_unit_is_refused() -> None:
    with pytest.raises(
        UnitError, match=r"cannot read unit 'm\*m.*\.\.\.': it has 6001 characters"
    ):
        Quantity.of(1, "m" + "*m" * 3000)


@pytest.mark.parametrize(
    "unit", ["m^(1/2)", "(kg/m**3)**2", "m ** -2", "m^+2", "W/(m^2*K^4)", "m²"]
)
def test_ordinary_powers_are_read(unit: str) -> None:
    assert Quantity.of(1, unit).si_value == 1


def test_a_whole_number_too_large_for_a_real_one_is_refused() -> None:
    with pytest.raises(InvariantViolationError, match="must be finite"):
        Quantity.of(10**400, "m")


def test_a_unit_with_a_scale_of_its_own_in_a_product_is_refused() -> None:
    with pytest.raises(UnitError, match="cannot convert unit 'e dB' to SI"):
        Quantity.parse("1e dB")
