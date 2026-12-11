from __future__ import annotations

from omphys_gui.model.units import (
    SplitQuantity,
    convert,
    display_unit,
    join_quantity,
    split_quantity,
    unit_choices,
)


def test_split_and_join() -> None:
    assert split_quantity("25 degC") == SplitQuantity("25", "degC")
    assert split_quantity("-1.5e-3 m") == SplitQuantity("-1.5e-3", "m")
    assert split_quantity(3) == SplitQuantity("3", "")
    assert split_quantity("$k") is None
    assert split_quantity({"expression": "x"}) is None
    assert split_quantity(True) is None
    assert join_quantity("25", "degC") == "25 degC"
    assert join_quantity("2", "") == 2
    assert join_quantity("0.5", "") == 0.5
    assert join_quantity("$k", "") == "$k"


def test_convert() -> None:
    assert convert("25", "degC", "K") == "298.15"
    assert convert("1500", "mm", "m") == "1.5"
    assert convert("1", "W/(m**2*K)", "W/(m^2*K)") == "1"
    assert convert("1", "m", "s") is None
    assert convert("x", "m", "mm") is None


def test_unit_choices() -> None:
    temperature = unit_choices("K")
    assert temperature[0] == "K" and "degC" in temperature and "m" not in temperature
    assert unit_choices("W/(m**2*K)")[0] == "W/(m^2*K)"
    assert unit_choices("") == ("",)
    assert unit_choices("not_a_unit") == ("not_a_unit",)
    assert display_unit("kg/m**3") == "kg/m^3"
