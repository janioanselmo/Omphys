from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from omphys_gui.model.units import (
    COMMON_UNITS,
    SplitQuantity,
    convert,
    display_unit,
    is_temperature,
    join_quantity,
    split_quantity,
    starting_unit,
    unit_choices,
    unit_in_file,
    unit_sign,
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
    assert unit_choices("temperature", "K") == ("degC", "K", "degF")
    assert unit_choices("max_size", "m")[:3] == ("mm", "cm", "m")
    assert unit_choices("k", "W/(m**2*K)")[0] == "W/(m^2*K)"
    assert unit_choices("n", "") == ("",)
    assert unit_choices("n", "not_a_unit") == ("not_a_unit",)
    assert display_unit("kg/m**3") == "kg/m^3"


def test_a_difference_of_temperature_is_offered_no_degrees_celsius() -> None:
    assert starting_unit("ambient_temperature", "K") == "degC"
    assert starting_unit("tolerance", "K") == "K"
    assert unit_choices("tolerance", "K") == ("K",)
    assert starting_unit("max_size", "m") == "m"


def test_every_temperature_of_the_schema_is_known(complete_schema: dict[str, Any]) -> None:
    """A new key in K shows up here: it is a temperature by its name, or a difference."""
    found: dict[str, str] = {}

    def read(node: Any, key: str = "") -> None:
        if isinstance(node, dict):
            if node.get("x-omphys-unit") == "K":
                found[key] = str(node.get("description"))
            for name, inside in node.items():
                read(inside, name)
        elif isinstance(node, list):
            for inside in node:
                read(inside, key)

    read(complete_schema)
    differences = {key: text for key, text in found.items() if not is_temperature(key)}
    assert differences.keys() == {"tolerance"}
    assert "difference" in differences["tolerance"]
    assert not [k for k, text in found.items() if is_temperature(k) and "difference" in text]


def test_signs_go_back_to_the_names_of_the_file() -> None:
    for unit in COMMON_UNITS:
        assert unit_in_file(unit_sign(unit)) == unit


def test_the_units_come_from_the_cache_without_the_rest_of_omphys(tmp_path: Path) -> None:
    """Building pint's registry takes about a second; the API's import, more."""
    code = (
        "import json, sys; from omphys_gui.model import units; "
        "print(json.dumps([units.convert('25', 'degC', 'K'), str(units._registry().cache_folder), "
        "'omphys.interfaces.api' in sys.modules]))"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "OMPHYS_UNIT_CACHE": str(tmp_path)},
    )
    converted, folder, api = json.loads(done.stdout)
    assert converted == "298.15" and Path(folder).parent == tmp_path and not api
