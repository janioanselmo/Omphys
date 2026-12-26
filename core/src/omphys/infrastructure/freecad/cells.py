"""Cells of the Spreadsheets of a FreeCAD document as quantities (ADR 0067, §2).

The document keeps the content of a cell as FreeCAD writes it: ``=40 mm``, ``=-1 mm``, ``=30 deg``,
``3``, ``'text`` or a formula. Only a number with or without a unit can be set from a model:
setting a cell that has a formula would erase it.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from omphys.domain.shared import Quantity
from omphys.infrastructure.freecad.errors import FreeCadError

SAME = 1e-9
"""Relative difference below which two values of a cell are the same.

FreeCAD saves 15 digits of a number.
"""

_CONSTANT = re.compile(
    r"=?\s*(?P<sign>[+-]?)\s*(?P<number>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*(?P<unit>[^\d\s]*)"
)

_UNITS = {
    "": "",
    **{u: u for u in ("nm", "mm", "cm", "dm", "m", "km", "in", "ft", "yd", "mi", "deg", "rad")},
    **{"um": "um", "µm": "um", "μm": "um", "thou": "thou", "mil": "thou"},
    **{'"': "in", "'": "ft", "°": "deg", "gon": "grade"},
}
"""Units of length and angle of FreeCAD, and what Omphys calls them.

A list of its own because the same text may be another unit there (``M`` is a minute of arc).
"""

_WRITTEN = {"m": (1e3, "mm", "Length"), "rad": (180 / math.pi, "deg", "Angle"), "": (1.0, "", "")}
"""By SI unit: the factor to FreeCAD's own unit, that unit, and FreeCAD's name of the kind."""

_WHAT = {"m": "a length", "rad": "an angle", "": "a number without a unit"}


@dataclass(frozen=True, slots=True)
class Cell:
    """A cell that has an alias.

    Parameters
    ----------
    sheet, label : str
        Internal name and label of its Spreadsheet.
    address : str
        Such as ``B2``.
    alias : str
        Its name in expressions.
    content : str
        What it holds, as saved.
    """

    sheet: str
    label: str
    address: str
    alias: str
    content: str

    @property
    def value(self) -> Quantity:
        """The value it holds.

        Raises
        ------
        FreeCadError
            If it is not a number, with a unit of length or angle or without one.
        """
        where = f"the cell {self.label}.{self.alias} ({self.address})"
        content = self.content.strip()
        if not content or content.startswith("'"):
            msg = f"{where} holds {f'the text {content[1:]!r}' if content else 'nothing'}, "
            raise FreeCadError(msg + "not a number")
        found = _CONSTANT.fullmatch(content)
        if found is None:
            msg = (
                f"{where} has the formula {content}, which setting the cell would erase; set the "
                "cells it reads, or write its value in the cell as a number with a unit"
            )
            raise FreeCadError(msg)
        unit = _UNITS.get(found["unit"])
        if unit is None:
            msg = (
                f"{where} holds {content.removeprefix('=')}; only lengths, angles and numbers "
                "without a unit are set from a model"
            )
            raise FreeCadError(msg)
        return Quantity.of(float(found["sign"] + found["number"]), unit)


def content_of(value: Quantity) -> str:
    """Return what to write in a cell. A formula, as FreeCAD takes ``-1 mm`` for a text."""
    return f"={shown(value)}"


def shown(value: Quantity) -> str:
    """Return a value in FreeCAD's units, with the digits it keeps."""
    factor, unit, _ = _WRITTEN[value.si_unit]
    return f"{value.si_value * factor:.15g} {unit}".rstrip()


def check_dimension(cell: Cell, value: Quantity) -> None:
    """Raise unless a value is of the dimension of what the cell holds.

    Raises
    ------
    FreeCadError
        Naming both.
    """
    held = cell.value
    if held.si_unit != value.si_unit:
        msg = (
            f"the cell {cell.label}.{cell.alias} holds {_WHAT[held.si_unit]} ({shown(held)}), "
            f"and the model gives {_WHAT.get(value.si_unit, str(value))}"
        )
        raise FreeCadError(msg)


def is_same(value: Quantity, other: Quantity) -> bool:
    """Whether two values of a cell are equal, to the digits that FreeCAD keeps."""
    return value.si_unit == other.si_unit and math.isclose(
        value.si_value, other.si_value, rel_tol=SAME
    )


def is_read_back(value: Quantity, number: object, kind: str) -> bool:
    """Whether FreeCAD has a value: its number, in its own units, and the kind of unit."""
    factor, _, expected = _WRITTEN[value.si_unit]
    return (
        kind == expected
        and isinstance(number, int | float)
        and math.isclose(value.si_value * factor, number, rel_tol=SAME)
    )
