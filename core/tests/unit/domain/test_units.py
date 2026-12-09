"""SI units by the names of the derived units, for outputs."""

from __future__ import annotations

import pint
import pytest

from omphys.domain.physics import FieldVariable
from omphys.domain.shared import NAMED_SI_UNITS, Identifier, Quantity, UnitError, si_symbol


@pytest.mark.parametrize(
    ("unit", "expected"),
    [
        ("kg*m**2/A/s**3", "V"),
        ("mV", "V"),
        ("kg*m**2/s**3", "W"),
        ("kg/s**3", "W/m^2"),
        ("kg*m/s**3", "W/m"),
        ("A", "A"),
        ("A/m**2", "A/m^2"),
        ("mS/cm", "S/m"),
        ("W/(m*K)", "W/(m*K)"),
        ("K", "K"),
        ("degC", "K"),
        ("kg/m/s**2", "Pa"),
        ("J/m**3", "Pa"),
        ("kg*m**2/s**2", "J"),
        ("ohm*cm", "ohm*m"),
        ("m", "m"),
    ],
)
def test_named_symbol_of_a_dimension(unit: str, expected: str) -> None:
    assert si_symbol(unit) == expected


@pytest.mark.parametrize(
    ("unit", "expected"), [("m/s**2", "m/s**2"), ("1/s", "1/s"), ("kg*m/s", "kg*m/s")]
)
def test_unnamed_dimension_keeps_the_base_form(unit: str, expected: str) -> None:
    assert si_symbol(unit) == expected


@pytest.mark.parametrize("unit", ["", "percent", "m/mm"])
def test_dimensionless_is_empty(unit: str) -> None:
    assert si_symbol(unit) == ""


def test_unknown_unit_is_refused() -> None:
    with pytest.raises(UnitError, match="unknown unit"):
        si_symbol("furlongs_per_wombat")


def test_table_has_one_symbol_per_dimension_and_pint_reads_them_back() -> None:
    registry = pint.UnitRegistry()
    dimensions = {registry.Quantity(1, s).dimensionality for s in NAMED_SI_UNITS}
    assert len(dimensions) == len(NAMED_SI_UNITS)
    for symbol in NAMED_SI_UNITS:
        assert si_symbol(symbol) == symbol
        # An SI symbol, so the magnitude does not change: the values stay in SI.
        assert Quantity.of(1, symbol).si_value == pytest.approx(1.0)


@pytest.mark.parametrize("unit", ["kg*m**2/A/s**3", "kg/s**3", "m/s**2"])
def test_symbol_has_the_same_si_base_unit(unit: str) -> None:
    assert Quantity.of(1, si_symbol(unit)).si_unit == Quantity.of(1, unit).si_unit


def test_field_variable_gives_both_forms() -> None:
    potential = FieldVariable(Identifier("electric_potential"), "V")
    assert potential.si_unit == "kg*m**2/A/s**3"
    assert potential.si_symbol == "V"
    temperature = FieldVariable(Identifier("temperature"), "degC")
    assert (temperature.si_unit, temperature.si_symbol) == ("K", "K")
