"""Comparing a field's range with a property's table and validity range (no dolfinx needed)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from omphys.domain.materials import ConstantModel, Property, TabulatedModel, ValidityRange
from omphys.domain.shared import Identifier, Quantity
from omphys.infrastructure.fenicsx import table_range
from omphys.infrastructure.fenicsx.table_range import (
    EXTRAPOLATED,
    OUTSIDE_VALID_FOR,
    CouplingTableMonitor,
    departures,
    watched,
)

T = Identifier("temperature")


def _k(*valid: tuple[str, str], variable: str = "temperature") -> Property:
    table = TabulatedModel(
        Identifier(variable),
        (Quantity.parse("300 K"), Quantity.parse("400 K"), Quantity.parse("600 K")),
        tuple(Quantity.parse(f"{v} W/(m*K)") for v in (10, 20, 30)),
    )
    ranges = tuple(
        ValidityRange(T, Quantity.parse(low), Quantity.parse(high)) for low, high in valid
    )
    return Property(Identifier("thermal_conductivity"), table, Identifier("ref"), ranges)


def test_inside_the_table_is_no_departure() -> None:
    assert departures(_k(), "temperature", "K", 300.0, 600.0) == []
    assert departures(_k(), "temperature", "K", 350.0, 450.0) == []


def test_round_off_at_an_end_point_is_no_departure() -> None:
    assert departures(_k(), "temperature", "K", 300.0 - 1e-8, 600.0 + 1e-8) == []


def test_below_or_above_the_table_is_extrapolated() -> None:
    assert departures(_k(), "temperature", "K", 250.0, 500.0) == [(EXTRAPOLATED, (300.0, 600.0))]
    assert departures(_k(), "temperature", "K", 350.0, 620.0) == [(EXTRAPOLATED, (300.0, 600.0))]


def test_valid_for_is_compared_in_si() -> None:
    prop = _k(("50 degC", "300 degC"))
    [(kind, (low, high))] = departures(prop, "temperature", "K", 310.0, 590.0)
    assert kind == OUTSIDE_VALID_FOR
    assert (low, high) == (323.15, 573.15)
    assert departures(prop, "temperature", "K", 330.0, 570.0) == []


def test_both_kinds_can_be_reported() -> None:
    found = departures(_k(("300 K", "500 K")), "temperature", "K", 280.0, 550.0)
    assert found == [(EXTRAPOLATED, (300.0, 600.0)), (OUTSIDE_VALID_FOR, (300.0, 500.0))]


def test_constant_property_has_only_its_validity_range() -> None:
    prop = Property(
        Identifier("density"),
        ConstantModel(Quantity.parse("1000 kg/m^3")),
        Identifier("ref"),
        (ValidityRange(T, Quantity.parse("280 K"), Quantity.parse("400 K")),),
    )
    assert watched(prop, "temperature")
    assert departures(prop, "temperature", "K", 300.0, 450.0) == [
        (OUTSIDE_VALID_FOR, (280.0, 400.0))
    ]


def _constant(low: str, high: str, variable: str = "temperature") -> Property:
    valid = ValidityRange(Identifier(variable), Quantity.parse(low), Quantity.parse(high))
    value = ConstantModel(Quantity.parse("1000 kg/m^3"))
    return Property(Identifier("density"), value, Identifier("ref"), (valid,))


@pytest.mark.parametrize(
    ("low", "high", "warns"),
    [
        (290.0, 310.0, False),  # the limits themselves
        (289.9, 300.0, True),
        (300.0, 310.1, True),
        (305.0, 306.0, False),  # never at the temperature of the value
        (320.0, 330.0, True),
    ],
)
def test_a_value_given_at_one_temperature_holds_within_10_k(
    low: float, high: float, warns: bool
) -> None:
    found = departures(_constant("300 K", "300 K"), "temperature", "K", low, high)
    assert found == ([(OUTSIDE_VALID_FOR, (300.0, 300.0))] if warns else [])


def test_the_slack_is_only_for_one_temperature() -> None:
    """Not for a range, however narrow, a table, or a value given at one pressure."""
    for upper in ("301 K", "400 K"):
        prop = _constant("300 K", upper)
        assert departures(prop, "temperature", "K", 299.0, 300.5) != []
    assert departures(_k(), "temperature", "K", 299.0, 500.0) != []
    at_one_pressure = _constant("101325 Pa", "101325 Pa", "pressure")
    assert departures(at_one_pressure, "pressure", "kg/m/s**2", 101320.0, 101325.0) != []


@pytest.mark.parametrize(("highest", "warns"), [(310.0, False), (310.1, True)])
def test_the_slack_holds_for_the_coefficient_of_a_coupling(
    monkeypatch: pytest.MonkeyPatch, highest: float, warns: bool
) -> None:
    """The constant coefficient of ``thermal_expansion`` has its range in a table of its own."""
    space: Any = SimpleNamespace(mesh=SimpleNamespace(comm=None))
    table: Any = SimpleNamespace(name="alpha", constant=True, limits=(300.0, 300.0))
    watch = table_range._CouplingWatch(
        "expansion",
        table,
        ("bar",),
        "heat",
        "temperature",
        "K",
        SimpleNamespace(function_space=space),
    )
    monkeypatch.setattr(table_range, "_over_processes", lambda comm, of: [(295.0, highest)])
    nothing: Any = None
    monitor = CouplingTableMonitor(nothing, [])
    monitor._watches.append(watch)
    assert [left.kind for _, left in monitor.departures()] == [OUTSIDE_VALID_FOR] * warns


def test_other_fields_and_units_are_not_compared() -> None:
    prop = _k(variable="pressure")
    assert not watched(prop, "temperature")
    assert watched(prop, "pressure")
    assert departures(prop, "temperature", "K", 0.0, 1e4) == []
    assert departures(prop, "pressure", "Pa", 0.0, 1e4) == []  # table points are in K here
    plain = Property(
        Identifier("density"), ConstantModel(Quantity.parse("1 kg/m^3")), Identifier("ref")
    )
    assert not watched(plain, "temperature")


def test_a_coupling_that_declares_no_tables_is_not_followed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The hook ``tables`` is optional: the couplings written before it work as they are."""
    monkeypatch.setattr(table_range, "load_coupling", lambda name: object())
    coupling: Any = SimpleNamespace(interface=SimpleNamespace(name="joule_heating"))
    nothing: Any = None
    monitor = CouplingTableMonitor(nothing, [(coupling, nothing)])
    monitor.observe()
    assert monitor.departures() == []
