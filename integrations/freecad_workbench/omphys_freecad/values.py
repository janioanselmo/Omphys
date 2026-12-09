"""Read FreeCAD property values as numbers or text with a unit.

FreeCAD stores physical properties as ``Quantity`` objects in its internal
units (mm, kg, s, K); ``getValueAs("W/m^2")`` converts them. Material cards
hold text such as ``"237 W/m/K"``. Omphys reads values as text with a unit and
checks the unit itself (pint), so the add-on converts as little as it can:
it passes text through and converts only what it must compute with.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from itertools import pairwise
from typing import Any

_NUMBER_AND_UNIT = re.compile(
    r"^\s*(?P<number>[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(?P<unit>.*?)\s*$"
)


class PropertyValueError(ValueError):
    """A property value the add-on cannot read."""


def number_text(value: float) -> str:
    """Write a number compactly, with up to 12 significant digits.

    Examples
    --------
    >>> number_text(300.0), number_text(6.75e6), number_text(1e-5)
    ('300', '6750000', '1e-05')
    """
    return f"{value:.12g}"


def quantity_text(value: float, unit: str) -> str:
    """Write a value with its unit, as Omphys reads it (``"300 K"``)."""
    return f"{number_text(value)} {unit}" if unit else number_text(value)


def split_quantity_text(text: str) -> tuple[float, str]:
    """Split text such as ``"2700 kg/m^3"`` into its number and its unit.

    Raises
    ------
    PropertyValueError
        If the text does not start with a number.
    """
    match = _NUMBER_AND_UNIT.match(text)
    if match is None:
        msg = f"expected a number followed by a unit, got {text!r}"
        raise PropertyValueError(msg)
    return float(match["number"]), match["unit"]


def _same_unit(first: str, second: str) -> bool:
    def norm(unit: str) -> str:
        return unit.replace(" ", "").replace("**", "^")

    return norm(first) == norm(second)


def magnitude(value: Any, unit: str, internal_factor: float = 1.0) -> float:
    """Read a property value as a number in ``unit``.

    Parameters
    ----------
    value : Any
        A FreeCAD ``Quantity`` (anything with ``getValueAs``), a plain number in
        FreeCAD's internal unit for that quantity, or text such as ``"300 K"``
        whose unit is exactly ``unit``.
    unit : str
        The unit wanted, in FreeCAD's unit syntax (``"W/m^2"``, ``"K"``).
    internal_factor : float, optional
        How many ``unit`` one internal unit is, for plain numbers. FreeCAD's
        internal units are mm, kg, s and K, so it is 1 for K, W/m^2 and
        W/(m^2*K) and 1e-6 for W/kg (mm^2/s^3) and W (kg*mm^2/s^3).

    Returns
    -------
    float
        The value in ``unit``.

    Raises
    ------
    PropertyValueError
        If the value cannot be read, or text has another unit.
    """
    if hasattr(value, "getValueAs"):
        converted = value.getValueAs(unit)
        # getValueAs returns a Quantity in FreeCAD 1.x and a float before.
        return float(getattr(converted, "Value", converted))
    if isinstance(value, bool):
        msg = f"expected a value in {unit}, got {value!r}"
        raise PropertyValueError(msg)
    if isinstance(value, int | float):
        return float(value) * internal_factor
    if isinstance(value, str):
        number, text_unit = split_quantity_text(value)
        if _same_unit(text_unit, unit):
            return number
        msg = f"expected a value in {unit}, got {value!r}"
        raise PropertyValueError(msg)
    msg = f"expected a value in {unit}, got {value!r}"
    raise PropertyValueError(msg)


def amplitude_table(rows: Sequence[str]) -> list[tuple[float, float]]:
    """Read FreeCAD amplitude rows (``["0, 0", "10, 1"]``: time in s, factor).

    Raises
    ------
    PropertyValueError
        If a row is not two numbers, there are fewer than two rows, or the
        times do not increase.
    """
    points: list[tuple[float, float]] = []
    for row in rows:
        parts = [part.strip() for part in str(row).replace(";", ",").split(",")]
        if len(parts) != 2:
            msg = f"amplitude row {row!r}: expected 'time, factor'"
            raise PropertyValueError(msg)
        try:
            points.append((float(parts[0]), float(parts[1])))
        except ValueError as error:
            msg = f"amplitude row {row!r}: expected two numbers"
            raise PropertyValueError(msg) from error
    if len(points) < 2:
        msg = "an amplitude needs at least two rows"
        raise PropertyValueError(msg)
    if any(later[0] <= earlier[0] for earlier, later in pairwise(points)):
        msg = "amplitude times must increase"
        raise PropertyValueError(msg)
    return points
