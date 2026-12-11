"""A property linear in the temperature (sigma(T) of RF ablation) as a two-point table."""

from __future__ import annotations

import pytest

from omphys.domain.materials import Extrapolation
from omphys.domain.shared import InvariantViolationError, Quantity, UnitError
from omphys_bio.domain.conductivity import linear_in_temperature

SIGMA_0 = Quantity.parse("0.134 S/m")
ALPHA = Quantity.parse("0.02 1/K")
T_0 = Quantity.parse("37 degC")
T_MAX = Quantity.parse("100 degC")


def _at(table: object, text: str) -> float:
    return table.evaluate(Quantity.parse(text)).si_value  # type: ignore[attr-defined]


def test_the_table_is_the_line_between_its_points() -> None:
    table = linear_in_temperature(SIGMA_0, ALPHA, T_0, T_MAX)
    assert str(table.variable) == "temperature"
    assert [p.si_value for p in table.points] == pytest.approx([310.15, 373.15])
    assert table.si_unit == SIGMA_0.si_unit  # S/m in SI base units
    for celsius in (37.0, 42.5, 60.0, 81.25, 100.0):
        exact = 0.134 * (1 + 0.02 * (celsius - 37.0))
        assert _at(table, f"{celsius} degC") == pytest.approx(exact, rel=1e-12)
    assert _at(table, "100 degC") == pytest.approx(0.30284, rel=1e-12)


def test_outside_the_line_the_end_value_is_held_or_refused() -> None:
    table = linear_in_temperature(SIGMA_0, ALPHA, T_0, T_MAX)
    assert _at(table, "20 degC") == pytest.approx(0.134)
    assert _at(table, "150 degC") == pytest.approx(0.30284)
    strict = linear_in_temperature(SIGMA_0, ALPHA, T_0, T_MAX, extrapolation=Extrapolation.ERROR)
    with pytest.raises(InvariantViolationError, match="outside the table"):
        strict.evaluate(Quantity.parse("101 degC"))


def test_units_are_converted() -> None:
    percent = linear_in_temperature(
        Quantity.parse("1.34 mS/cm"),
        Quantity.parse("2 percent/K"),
        Quantity.parse("310.15 K"),
        Quantity.parse("373.15 K"),
    )
    assert _at(percent, "100 degC") == pytest.approx(0.30284, rel=1e-12)
    # Any property, with its own unit: a thermal conductivity falling with T.
    k = linear_in_temperature(
        Quantity.parse("0.5 W/(m*K)"), Quantity.parse("-1e-3 1/K"), T_0, T_MAX
    )
    assert _at(k, "100 degC") == pytest.approx(0.5 * (1 - 0.063), rel=1e-12)


@pytest.mark.parametrize(
    ("value", "alpha", "up_to", "error", "match"),
    [
        ("0 S/m", "0.02 1/K", "100 degC", InvariantViolationError, "positive"),
        ("0.134 S/m", "0.02 1/K", "37 degC", InvariantViolationError, "above"),
        ("0.134 S/m", "-0.02 1/K", "100 degC", InvariantViolationError, "reaches zero"),
        ("0.134 S/m", "0.02 1/s", "100 degC", UnitError, None),
        ("0.134 S/m", "0.02 1/K", "100 m", UnitError, None),
    ],
)
def test_bad_lines_are_refused(
    value: str, alpha: str, up_to: str, error: type[Exception], match: str | None
) -> None:
    with pytest.raises(error, match=match):
        linear_in_temperature(
            Quantity.parse(value), Quantity.parse(alpha), T_0, Quantity.parse(up_to)
        )
