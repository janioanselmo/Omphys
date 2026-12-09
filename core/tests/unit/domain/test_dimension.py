"""Tests for Dimension and Quantity.dimension (ADR 0015)."""

from fractions import Fraction

import pytest

from omphys.domain.shared import DIMENSIONLESS, Dimension, InvariantViolationError, Quantity
from omphys.domain.shared.dimension import exponent


def test_exponents_are_fractions() -> None:
    d = Dimension(length=0.25, time=-3)  # type: ignore[arg-type]
    assert d.length == Fraction(1, 4)
    assert d.time == Fraction(-3)
    assert d.exponents == (0, Fraction(1, 4), -3, 0, 0, 0, 0)


def test_arithmetic() -> None:
    length = Dimension(length=Fraction(1))
    time = Dimension(time=Fraction(1))
    speed = length / time
    assert speed == Dimension(length=Fraction(1), time=Fraction(-1))
    assert speed * time == length
    assert (length * length) ** 0.5 == length
    assert length**0 == DIMENSIONLESS
    assert DIMENSIONLESS.is_dimensionless
    assert not length.is_dimensionless


@pytest.mark.parametrize(
    ("unit", "text"),
    [
        ("", "dimensionless"),
        ("m", "m"),
        ("W/m^2", "W/m^2"),
        ("kg/s^3", "W/m^2"),
        ("W/(m*K)", "W/(m*K)"),
        ("kV", "V"),
        ("W/(m^1.75*K^1.25)", "kg*m^0.25/(s^3*K^1.25)"),
        ("1/s", "1/s"),
        ("mol/m^3", "mol/m^3"),
        ("A", "A"),
        ("cd", "cd"),
    ],
)
def test_text(unit: str, text: str) -> None:
    assert str(Quantity.of(1, unit).dimension) == text


@pytest.mark.parametrize(
    ("unit", "text"),
    [
        ("", "1"),
        ("W/m^2", "kg/s^3"),
        ("W/(m*K)", "kg*m/(s^3*K)"),
        ("V", "kg*m^2/(s^3*A)"),
    ],
)
def test_base_units(unit: str, text: str) -> None:
    assert Quantity.of(1, unit).dimension.base_units() == text


def test_quantity_dimension_of_temperatures() -> None:
    kelvin = Dimension(temperature=Fraction(1))
    assert Quantity.parse("20 degC").dimension == kelvin
    assert Quantity.parse("5 delta_degC").dimension == kelvin
    assert Quantity.parse("1 degC/min").dimension == kelvin / Dimension(time=Fraction(1))


def test_quantities_with_the_same_dimension_compare_equal() -> None:
    assert Quantity.parse("1 W").dimension == Quantity.parse("1 J/s").dimension
    assert Quantity.parse("1 W").dimension != Quantity.parse("1 J").dimension


@pytest.mark.parametrize("bad", [float("inf"), float("nan"), "1", True])
def test_bad_exponents(bad: object) -> None:
    with pytest.raises(InvariantViolationError):
        exponent(bad)  # type: ignore[arg-type]


def test_long_fractions_are_rounded() -> None:
    assert exponent(1 / 3) == Fraction(1, 3)
