"""What the messages say to write instead of a unit that does not exist."""

from __future__ import annotations

import pytest

from omphys.domain.shared import Quantity, UnitError


@pytest.mark.parametrize(
    ("written", "meant"),
    [
        ("kg/m3", "'kg/m^3'"),
        ("Mpa", "'MPa'"),
        ("mpa", "'mPa' or 'MPa'"),
        ("GPA", "'GPa'"),
        ("Kpa", "'kPa'"),
        ("KW", "'kW'"),
        ("Kg", "'kg'"),
        ("Ohm", "'ohm'"),
        ("J/kgK", "'J/(kg*K)'"),
        ("KJ/KgK", "'kJ/(kg*K)'"),
        ("W/m2K", "'W/(m^2*K)'"),
        ("w/m2k", "'W/(m^2*K)'"),
        ("mol/m3s", "'mol/(m^3*s)'"),
        ("N/mm2", "'N/mm^2'"),
        ("mm2", "'mm^2'"),
        ("s-1", "'s^-1'"),
        ("Nm", "'N*m'"),
        ("ºC", "'degC'"),
        ("oC", "'degC'"),
    ],
)
def test_a_unit_that_resembles_a_usual_one_is_refused_with_it(written: str, meant: str) -> None:
    with pytest.raises(UnitError) as refused:
        Quantity.parse(f"5 {written}")
    assert str(refused.value) == f"unknown unit {written!r}: did you mean {meant}?"


@pytest.mark.parametrize("written", ["bogons", "blarg", "kg/blarg", "ohm.m"])
def test_nothing_is_suggested_for_what_resembles_no_unit(written: str) -> None:
    with pytest.raises(UnitError, match="unknown unit") as refused:
        Quantity.parse(f"5 {written}")
    assert "did you mean" not in str(refused.value)


@pytest.mark.parametrize(
    ("written", "asked", "said"),
    [
        ("200 C", "K", "C is the coulomb, write 200 degC"),
        ("5 W/m^2 K", "W/(m^2*K)", "K is outside the denominator, write W/(m^2*K)"),
        ("5 J/kg K", "J/(kg*K)", "K is outside the denominator, write J/(kg*K)"),
        ("5 W/mK", "W/(m*K)", "mK is the millikelvin, write W/(m*K)"),
    ],
)
def test_a_unit_that_exists_but_is_not_the_meant_one(written: str, asked: str, said: str) -> None:
    with pytest.raises(UnitError) as refused:
        Quantity.parse(written).require_dimension(asked)
    assert str(refused.value).endswith(f": {said}")


def test_another_wrong_unit_is_told_without_a_guess() -> None:
    message = Quantity.parse("5 Pa").misfit("K", name="T")
    assert message == "T must have the dimension of 'K', got 5 Pa"
