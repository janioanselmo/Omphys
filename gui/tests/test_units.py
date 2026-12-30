from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Quantity
from omphys_gui.model.unit_table import FAMILIES, System, family, note
from omphys_gui.model.units import (
    COMMON_UNITS,
    Offer,
    SplitQuantity,
    convert,
    display_unit,
    fits,
    is_difference,
    is_temperature,
    join_quantity,
    offered,
    split_quantity,
    starting_unit,
    unit_in_file,
    unit_sign,
    use_system,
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


def test_the_units_offered_are_few_at_first() -> None:
    assert offered("K").first == ("degC", "K")
    assert offered("m").first[:3] == ("mm", "cm", "m")
    assert offered("W/(m**2*K)").first[0] == "W/(m^2*K)"
    assert offered("") == Offer(("",))
    assert offered("not_a_unit").units == ("not_a_unit",)
    assert display_unit("kg/m**3") == "kg/m^3"
    assert all(2 <= len(f.first) <= 6 for unit, f in FAMILIES.items() if unit != "1/s^2")


def test_the_system_says_what_comes_first() -> None:
    try:
        use_system(System.PURE)
        assert offered("Pa").first[0] == "Pa"
        assert starting_unit("temperature", "K") == "K"
        use_system(System.IMPERIAL)
        assert offered("Pa").first[:2] == ("psi", "ksi")
        assert set(offered("Pa").units) == set(FAMILIES["Pa"].units)
        assert starting_unit("temperature", "K") == "degF"
        assert starting_unit("max_size", "m") == "in"
        assert starting_unit("electric_potential", "V") == "V"
    finally:
        use_system(System.EVERYDAY)


def test_only_a_temperature_starts_in_degrees_celsius() -> None:
    assert starting_unit("ambient_temperature", "K") == "degC"
    assert starting_unit("tolerance", "K") == "K"
    assert starting_unit("max_size", "m") == "m"


KNOWN = {
    # NIST SP 811 (2008), appendix B.8, and the definitions of the units.
    "in": 0.0254, "ft": 0.3048, "yd": 0.9144, "mile": 1609.344, "thou": 2.54e-5,
    "in^2": 6.4516e-4, "ft^2": 9.290304e-2, "darcy": 9.869233e-13, "millidarcy": 9.869233e-16,
    "in^3": 1.6387064e-5, "ft^3": 2.831685e-2, "gallon": 3.785412e-3,
    "min": 60, "h": 3600, "day": 86400, "year": 3.15576e7,
    "lb": 0.45359237, "oz": 2.834952e-2, "tonne": 1000,
    "bar": 1e5, "mbar": 100, "atm": 101325, "psi": 6894.757, "ksi": 6.894757e6,
    "mmHg": 133.3224, "torr": 133.3224, "kgf/cm^2": 98066.5, "inHg": 3386.389,
    "inH2O": 249.0889, "cmH2O": 98.0665,
    "lbf": 4.448222, "kgf": 9.80665, "dyn": 1e-5, "lbf/in": 175.1268, "lbf/ft": 14.59390,
    "kgf/m": 9.80665, "lbf/ft^3": 157.0875, "lbf/in^3": 271447.1, "kgf/m^3": 9.80665,
    "ft*lbf": 1.355818, "in*lbf": 0.1129848, "kgf*m": 9.80665,
    "Wh": 3600, "kWh": 3.6e6, "BTU": 1055.056, "cal": 4.184, "kcal": 4184, "eV": 1.602177e-19,
    "BTU/ft": 3461.470, "BTU/ft^2": 11356.53, "BTU/ft^3": 37258.95,
    "BTU/h": 0.2930711, "hp": 745.6999, "metric_horsepower": 735.4988, "kcal/h": 1.162222,
    "BTU/(h*ft)": 0.9615194, "BTU/(h*ft^2)": 3.154591, "kcal/(h*m^2)": 1.162222,
    "BTU/(h*ft^3)": 10.34971, "BTU/(h*lb)": 0.6461112,
    "BTU/(h*ft*degF)": 1.730735, "kcal/(h*m*degC)": 1.162222,
    "BTU/(h*ft^2*degF)": 5.678263, "kcal/(h*m^2*degC)": 1.162222,
    "ft^2*h*degF/BTU": 0.1761102, "BTU/(lb*degF)": 4186.8, "cal/(g*degC)": 4184,
    "1/degF": 1.8, "kcal/mol": 4184, "cal/mol": 4.184, "BTU/lb": 2326, "kcal/kg": 4184,
    "lb/ft^3": 16.01846, "lb/in^3": 27679.90, "cP": 1e-3, "poise": 0.1, "lb/(ft*s)": 1.488164,
    "cSt": 1e-6, "stokes": 1e-4, "ft^2/s": 9.290304e-2, "ft^2/h": 2.58064e-5,
    "km/h": 0.2777778, "m/min": 1.666667e-2, "ft/s": 0.3048, "ft/min": 5.08e-3, "mile/h": 0.44704,
    "g_0": 9.80665, "ft/s^2": 0.3048, "in/s^2": 0.0254,
    "L/min": 1.666667e-5, "m^3/h": 2.777778e-4, "mL/min": 1.666667e-8, "mL/h": 2.777778e-10,
    "uL/min": 1.666667e-11, "gallon/min": 6.309020e-5, "ft^3/min": 4.719474e-4,
    "kg/h": 2.777778e-4, "g/min": 1.666667e-5, "tonne/h": 0.2777778,
    "lb/s": 0.45359237, "lb/h": 1.259979e-4, "A/in^2": 1550.003, "mAh": 3.6, "Ah": 3600,
    "deg": 1.745329e-2, "turn": 6.283185, "arcminute": 2.908882e-4, "arcsecond": 4.848137e-6,
    "1/min": 1.666667e-2, "1/h": 2.777778e-4, "1/day": 1.157407e-5,
    "mol/h": 2.777778e-4, "mol/min": 1.666667e-2, "kmol/h": 0.2777778,
    "mol/(m^2*h)": 2.777778e-4, "mol/(m^3*h)": 2.777778e-4, "mmol/(L*min)": 1.666667e-2,
    "mol/(L*h)": 0.2777778, "L/(mol*min)": 1.666667e-5,
}  # fmt: skip
"""One of each unit that is no power of ten of the SI one, in SI."""

DEGREES = {"degC": (100, 373.15), "degF": (212, 373.15), "degR": (671.67, 373.15), "K": (300, 300)}


@pytest.mark.parametrize("si_unit", FAMILIES)
def test_every_unit_offered_goes_there_and_back(si_unit: str) -> None:
    for unit in FAMILIES[si_unit].units:
        assert fits(unit, si_unit), unit
        there = convert("37.25", unit, si_unit)
        assert there is not None
        back = convert(there, si_unit, unit)
        assert back is not None and float(back) == pytest.approx(37.25, rel=1e-9), unit
        # The engine reads the same as the window converts.
        assert Quantity.parse(f"37.25 {unit}").si_value == pytest.approx(float(there), rel=1e-11)


@pytest.mark.parametrize("si_unit", FAMILIES)
def test_every_unit_has_the_size_it_has_in_books(si_unit: str) -> None:
    for unit in FAMILIES[si_unit].units:
        if unit in DEGREES:
            value, kelvins = DEGREES[unit]
            assert float(convert(str(value), unit, "K") or "nan") == pytest.approx(kelvins)
            continue
        size = float(convert("1", unit, si_unit) or "nan")
        if unit in KNOWN:
            assert size == pytest.approx(KNOWN[unit], rel=5e-7), unit
        else:  # prefixes alone: the first figure is all there is
            mantissa, exponent = f"{size:.10e}".split("e")
            assert float(mantissa) == 1.0, (unit, size)
            assert int(exponent) == _power(unit) - _power(si_unit), unit


PREFIXES = {"T": 12, "G": 9, "M": 6, "k": 3, "h": 2, "c": -2, "m": -3, "u": -6, "n": -9,
            "p": -12, "f": -15}  # fmt: skip
PLAIN = {"m": 0, "s": 0, "g": -3, "Pa": 0, "N": 0, "J": 0, "W": 0, "V": 0, "A": 0, "C": 0, "F": 0,
         "S": 0, "ohm": 0, "Hz": 0, "mol": 0, "L": -3, "K": 0, "degC": 0, "ppm": -6, "bar": 5,
         "rad": 0, "dyn": -5, "1": 0}  # fmt: skip


def _power(unit: str) -> int:
    """Return the power of ten of a unit made of prefixes, read here without pint."""
    total, sign, inside = 0, 1, False
    for piece in re.findall(r"[A-Za-z0-9]+(?:\^\d)?|[*/()]", unit):
        if piece == "/":
            sign = -1
        elif piece == "(":
            inside = True
        elif piece == ")":
            sign, inside = 1, False
        elif piece == "*":
            sign = sign if inside else 1
        else:
            name, _, times = piece.partition("^")
            if name not in PLAIN:
                name, prefix = name[1:], PREFIXES[name[0]]
            else:
                prefix = 0
            total += sign * int(times or 1) * (prefix + PLAIN[name])
    return total


def test_every_unit_with_an_ambiguous_name_says_which_one_it_is() -> None:
    for unit in ("BTU", "cal", "kcal", "hp", "gallon", "gallon/min", "BTU/(h*ft^2)", "kcal/mol"):
        assert note(unit), unit
    assert not note("MPa")


def test_a_quantity_takes_no_unit_of_another() -> None:
    assert not fits("rpm", "Hz") and not fits("rad/s", "1/s")
    assert not fits("kg", "N") and not fits("M", "Pa") and not fits("", "Pa")


def test_a_difference_of_temperature_is_not_moved() -> None:
    assert convert("5", "K", "degC", difference=True) == "5"
    assert convert("9", "degF", "K", difference=True) == "5"
    assert convert("5", "K", "degC") == "-268.15"
    assert convert("2", "W/(m^2*degC)", "W/(m^2*K)") == "2"


def test_every_quantity_of_the_schema_has_units_to_choose_from(
    complete_schema: dict[str, Any],
) -> None:
    """Read from the schema of all the modules, so that a new quantity shows up here."""
    asked: set[str] = set()

    def read(node: Any) -> None:
        if isinstance(node, dict):
            asked.add(str(node.get("x-omphys-unit") or ""))
            for inside in node.values():
                read(inside)
        elif isinstance(node, list):
            for inside in node:
                read(inside)

    read(complete_schema)
    without = {unit for unit in asked - {""} if family(unit) is None}
    assert len(asked) > 30 and not without
    assert all(display_unit(u) in offered(u).units for u in asked)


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
    assert all(is_difference(key) for key in differences)
    assert not any(is_difference(key) for key in found.keys() - differences.keys())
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
