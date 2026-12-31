"""A value of a model file read alone, for a drawing that needs its sign."""

from __future__ import annotations

from typing import Any

import pytest

from omphys.interfaces.api import constant_in

PARAMETERS = {"load": "3 kN", "area": "2 m^2", "stress": "$(-load/area)"}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("-10 kPa", -10e3),
        ("$stress", -1500.0),
        ("$(2*stress + 1 [kPa])", -2000.0),
        ("$(x*stress)", None),
        ("$missing", None),
        ("-1e6*x Pa", None),
        ("5 kg", None),
        (3, None),
        (None, None),
        ({"table": "t.csv"}, None),
    ],
)
def test_a_constant_has_a_value_and_nothing_else_has(value: Any, expected: float | None) -> None:
    found = constant_in(value, "Pa", PARAMETERS)
    assert found == (None if expected is None else pytest.approx(expected))


def test_parameters_that_cannot_be_read_only_matter_where_they_are_used() -> None:
    assert constant_in("2 bar", "Pa", {"broken": "three"}) == pytest.approx(2e5)
    assert constant_in("$load", "Pa", {"load": "1 Pa", "broken": "three"}) is None
