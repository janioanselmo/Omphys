"""Names, property values and the YAML writer."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from omphys_freecad.naming import MAX_NAME_LENGTH, group_name, identifier
from omphys_freecad.values import (
    PropertyValueError,
    amplitude_table,
    magnitude,
    number_text,
    quantity_text,
    split_quantity_text,
)
from omphys_freecad.yamlio import dump_yaml

# ---------------------------------------------------------------------------- names


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("ConstraintTemperature001", "ConstraintTemperature001"),
        ("Heat flux (top)", "Heat_flux__top_"),
        ("Aço", "A_o"),
        ("_Hidden", "fc__Hidden"),
        ("3faces", "fc_3faces"),
        ("", "fc_"),
    ],
)
def test_identifier_makes_valid_omphys_names(text: str, name: str) -> None:
    assert identifier(text) == name


def test_identifier_is_cut_at_the_omphys_limit() -> None:
    assert len(identifier("a" * 100)) == MAX_NAME_LENGTH


def test_group_name_uses_the_internal_name_not_the_label() -> None:
    obj = SimpleNamespace(Name="ConstraintHeatflux001", Label="Convection on the skin")
    assert group_name(obj) == "ConstraintHeatflux001"


# ---------------------------------------------------------------------------- values


def test_magnitude_converts_a_quantity_with_get_value_as() -> None:
    class Quantity:
        def getValueAs(self, unit: str) -> Any:  # noqa: N802
            assert unit == "W/m^2"
            return SimpleNamespace(Value=12.5)

    assert magnitude(Quantity(), "W/m^2") == 12.5


def test_magnitude_accepts_a_float_from_get_value_as_before_1_0() -> None:
    quantity = SimpleNamespace(getValueAs=lambda unit: 7.0)
    assert magnitude(quantity, "K") == 7.0


def test_magnitude_of_a_plain_number_uses_the_internal_factor() -> None:
    assert magnitude(3, "W/kg", 1e-6) == pytest.approx(3e-6)


def test_magnitude_of_text_needs_the_same_unit() -> None:
    assert magnitude("300 K", "K") == 300.0
    assert magnitude("5 W/m**2", "W/m^2") == 5.0
    with pytest.raises(PropertyValueError, match="expected a value in K"):
        magnitude("20 degC", "K")


@pytest.mark.parametrize("value", [True, None, [1]])
def test_magnitude_refuses_other_values(value: Any) -> None:
    with pytest.raises(PropertyValueError):
        magnitude(value, "K")


def test_numbers_are_written_compactly() -> None:
    assert number_text(1 / 3) == "0.333333333333"
    assert quantity_text(2.0, "s") == "2 s"
    assert quantity_text(0.5, "") == "0.5"


@pytest.mark.parametrize(
    ("text", "parts"),
    [("2700 kg/m^3", (2700.0, "kg/m^3")), ("-1.5e3 W", (-1500.0, "W")), (".5", (0.5, ""))],
)
def test_split_quantity_text(text: str, parts: tuple[float, str]) -> None:
    assert split_quantity_text(text) == parts


def test_split_quantity_text_needs_a_number() -> None:
    with pytest.raises(PropertyValueError):
        split_quantity_text("kg/m^3")


def test_amplitude_table() -> None:
    assert amplitude_table(["0, 0", "10;1", " 20 , 0.5 "]) == [(0, 0), (10, 1), (20, 0.5)]


@pytest.mark.parametrize(
    "rows", [["0, 0"], ["0, 0", "1"], ["0, 0", "a, 1"], ["0, 0", "0, 1"], ["5, 0", "1, 1"]]
)
def test_malformed_amplitudes_are_refused(rows: list[str]) -> None:
    with pytest.raises(PropertyValueError):
        amplitude_table(rows)


# ---------------------------------------------------------------------------- YAML


def test_dump_yaml_round_trips_through_pyyaml() -> None:
    data = {
        "schema_version": 1,
        "name": "plate",
        "flag": True,
        "nothing": None,
        "geometry": {"regions": ["a", "b"], "source": {"mesh": "mesh.msh"}, "empty": {}},
        "list_of_maps": [{"type": "x", "boundaries": ["on"]}, {"type": "y", "nested": [[1, 2]]}],
        "numbers": [1, 2.5, -3e-9, 1e20, 0.1],
        "tricky": ["yes", "1e3", "null", 'quote " and \\ and ünïcode', "a: b"],
        "empty_list": [],
    }
    text = dump_yaml(data, "first line\nsecond line")
    assert text.startswith("# first line\n# second line\n")
    assert yaml.safe_load(text) == data


def test_dump_yaml_quotes_keys_yaml_1_1_would_misread() -> None:
    text = dump_yaml({"on": 1, "Yes": 2, "with space": 3, "plain_key": 4})
    assert yaml.safe_load(text) == {"on": 1, "Yes": 2, "with space": 3, "plain_key": 4}
    assert "plain_key: 4" in text


def test_dump_yaml_refuses_other_objects() -> None:
    with pytest.raises(TypeError, match="object"):
        dump_yaml({"x": object()})


def test_dump_yaml_refuses_infinite_numbers() -> None:
    with pytest.raises(ValueError, match="inf"):
        dump_yaml({"x": float("inf")})
