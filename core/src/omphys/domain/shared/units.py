"""SI units written with the names of the derived units, for outputs (ADR 0005).

:class:`~omphys.domain.shared.quantity.Quantity` keeps its unit in SI base units
(``kg*m**2/A/s**3``), a canonical form that the code compares. People read
``V``: :func:`si_symbol` gives the named SI unit with the same dimension, for
the command line, the probe tables, the run manifest and the error and warning
messages (through ``str`` of a quantity or a dimension). Only the text changes;
the values stay in SI, and the symbol is one that pint reads back.

One dimension can stand for several quantities (J/m^3 and Pa, N/m and J/m^2,
1/s and Hz or Bq): the table keeps the reading most common in the physics of
the project, and a dimension it does not hold keeps the base-unit form.
"""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING

from omphys.domain.shared.quantity import _as_pint, _registry

if TYPE_CHECKING:
    from pint.util import UnitsContainer

NAMED_SI_UNITS = (
    # Base units, written as such (K rather than kelvin).
    "m",
    "kg",
    "s",
    "A",
    "K",
    "mol",
    "cd",
    # Derived units with a special name.
    "N",
    "Pa",
    "J",
    "W",
    "C",
    "V",
    "F",
    "ohm",
    "S",
    "Wb",
    "T",
    "H",
    # Their usual combinations, mostly per unit length, area or volume.
    "m^2",
    "m^3",
    "W/m",
    "W/m^2",
    "W/m^3",
    "W/(m*K)",
    "W/(m^2*K)",
    "A/m",
    "A/m^2",
    "A/m^3",
    "S/m",
    "ohm*m",
    "V/m",
    "C/m^3",
    "F/m",
    "N/m",
    "N/m^3",
    "J/K",
    "J/(kg*K)",
    "kg/m^3",
    "m/s",
    "m^2/s",
)
"""Symbols :func:`si_symbol` may return, one per dimension; the first one wins."""


@cache
def _symbols() -> dict[UnitsContainer, str]:
    """Named SI symbol of each dimension in :data:`NAMED_SI_UNITS`."""
    found: dict[UnitsContainer, str] = {}
    for symbol in NAMED_SI_UNITS:
        found.setdefault(_registry().Quantity(1, symbol).dimensionality, symbol)
    return found


@cache
def si_symbol(unit: str) -> str:
    """SI unit of the dimension of ``unit``, written with the named derived units.

    Parameters
    ----------
    unit : str
        Any unit pint reads, usually an SI base unit such as
        :attr:`Quantity.si_unit <omphys.domain.shared.quantity.Quantity.si_unit>`
        (``"kg*m**2/A/s**3"``); an offset unit (°C) counts as a difference.

    Returns
    -------
    str
        A symbol from :data:`NAMED_SI_UNITS` (``"V"``), or the SI base-unit form
        when the dimension has no named symbol there; empty for a plain number,
        while an angle keeps ``"rad"`` and a count ``"count"``.
        Either way pint reads it back, with the same SI magnitude as ``unit``'s
        base form.

    Raises
    ------
    UnitError
        If the unit is unknown or malformed.

    Examples
    --------
    >>> si_symbol("kg*m**2/A/s**3")
    'V'
    >>> si_symbol("kg/s**3")
    'W/m^2'
    >>> si_symbol("m/s**2")
    'm/s**2'
    >>> si_symbol("deg")
    'rad'
    """
    base = _as_pint(1, unit, difference=True).to_base_units()
    return _symbols().get(base.dimensionality, f"{base.units:~C}")
