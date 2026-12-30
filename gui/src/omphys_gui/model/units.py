"""Values with units in the forms: split, join, convert and the units offered (ADR 0005, 0036).

A quantity field shows a number and a unit box. The model keeps the text the user gave
(``"25 degC"``), so a value is never rewritten in SI; changing the unit box converts the
number (pint) when the units are compatible.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache
from typing import Any

from omphys_gui.model.unit_table import FAMILIES, METRIC, OTHER, Family, System, family

_NUMBER = re.compile(r"^\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*(.*?)\s*$")
_POWER = re.compile(r"(?<=[\w)]) ?\*\* ?(?=-?[\d.])")

COMMON_UNITS = tuple(dict.fromkeys(unit for each in FAMILIES.values() for unit in each.first))
"""The units of everyday use of every quantity, for a field that takes a unit of any."""

_DECIMAL_COMMA = re.compile(r"([+-]?\d+),(\d+)((?:[eE][+-]?\d+)?(?:\s*[^\d\s.,$][^,$]*)?)$")
"""A number with one comma and no point, its decimals, and an exponent or a unit after it."""


def pointed(text: str) -> str:
    """Write the decimal comma of one number as a point, and leave any other text as it is.

    ``1,500``, which may be 1.5 or 1500, stays as it is typed, and the check of the model asks for
    a number. So does what has more than one comma, a point too, or is an expression.

    Examples
    --------
    >>> pointed("1,5"), pointed("-0,125 mm"), pointed("2,5e-3")
    ('1.5', '-0.125 mm', '2.5e-3')
    >>> pointed("1,500"), pointed("1.000,5"), pointed("0 m, 50 mm"), pointed("$(max(1,5))")
    ('1,500', '1.000,5', '0 m, 50 mm', '$(max(1,5))')
    """
    comma = _DECIMAL_COMMA.match(text.strip())
    if comma is None or (len(comma[2]) == 3 and int(comma[1])):
        return text
    return f"{comma[1]}.{comma[2]}{comma[3]}"


@dataclass(frozen=True, slots=True)
class SplitQuantity:
    """A value with a unit, split for the form.

    Parameters
    ----------
    number : str
        The number as written.
    unit : str
        The unit as written (``""`` for a dimensionless value).
    """

    number: str
    unit: str


def split_quantity(value: Any) -> SplitQuantity | None:
    """Split ``"25 degC"`` into number and unit; ``None`` for anything else (``$k``, maps).

    Examples
    --------
    >>> split_quantity("1.5e3 W/(m^2*K)")
    SplitQuantity(number='1.5e3', unit='W/(m^2*K)')
    >>> split_quantity(0.3)
    SplitQuantity(number='0.3', unit='')
    >>> split_quantity("$(L/10)") is None
    True
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return SplitQuantity(repr(value) if isinstance(value, float) else str(value), "")
    if not isinstance(value, str):
        return None
    match = _NUMBER.match(value)
    if match is None:
        return None
    return SplitQuantity(match.group(1), match.group(2))


def join_quantity(number: str, unit: str) -> str | float | int:
    """Write a number and a unit as the model does: ``"25 degC"``, or a bare number."""
    number = number.strip()
    unit = unit.strip()
    if unit:
        return f"{number} {unit}"
    try:
        return int(number)
    except ValueError:
        try:
            return float(number)
        except ValueError:
            return number


def display_unit(unit: str) -> str:
    """Write a pint unit the way model files do: ``m**2`` as ``m^2``."""
    return unit.replace("**", "^")


_MICRO = ("m", "s", "g", "L", "N", "W", "V", "A", "C", "F", "S", "mol", "Pa", "ohm")
_SIGNS = {
    "degC": "\N{DEGREE SIGN}C",
    "degF": "\N{DEGREE SIGN}F",
    "degR": "\N{DEGREE SIGN}R",
    **{f"u{unit}": f"\N{MICRO SIGN}{unit}" for unit in _MICRO},
}
_NAMED = re.compile(rf"\b(?:{'|'.join(_SIGNS)})\b")
_WRITTEN = re.compile("|".join(sorted(map(re.escape, _SIGNS.values()), key=len, reverse=True)))
_NAMES = {written: name for name, written in _SIGNS.items()}


def unit_sign(unit: str) -> str:
    """Return a unit as a person writes it; the model files keep :func:`display_unit`'s.

    Examples
    --------
    >>> unit_sign("degC"), unit_sign("um"), unit_sign("W/(m**2*degC)")
    ('\N{DEGREE SIGN}C', '\N{MICRO SIGN}m', 'W/(m^2*\N{DEGREE SIGN}C)')
    """
    return _NAMED.sub(lambda found: _SIGNS[found[0]], display_unit(unit))


def unit_in_file(sign: str) -> str:
    """Return a unit as a model file writes it, from the way a person does.

    Examples
    --------
    >>> unit_in_file("\N{DEGREE SIGN}C"), unit_in_file("\N{MASCULINE ORDINAL INDICATOR}C")
    ('degC', 'degC')
    >>> unit_in_file("\N{GREEK SMALL LETTER MU}m"), unit_in_file("W/(m^2*K)")
    ('um', 'W/(m^2*K)')
    """
    found = sign.replace("\N{MASCULINE ORDINAL INDICATOR}", "\N{DEGREE SIGN}")
    found = found.replace("\N{GREEK SMALL LETTER MU}", "\N{MICRO SIGN}")
    return _WRITTEN.sub(lambda written: _NAMES[written[0]], found)


def with_carets(message: str) -> str:
    """Write the units inside a message of the core as the fields beside it do.

    Omphys has no other power than ``^`` in what a user writes, so only units have ``**``.

    Examples
    --------
    >>> with_carets("h must have the dimension of 'W/(m**2*K)', got 50 W/m^2")
    "h must have the dimension of 'W/(m^2*K)', got 50 W/m^2"
    >>> with_carets("use ^ for powers, not **")
    'use ^ for powers, not **'
    """
    return _POWER.sub("^", message)


def convert(number: str, source: str, target: str, *, difference: bool = False) -> str | None:
    """Convert a number between two units; ``None`` if either is unknown or they do not fit.

    With ``difference`` the number is the difference of two values: 5 K are 5 degC.

    Examples
    --------
    >>> convert("25", "degC", "K")
    '298.15'
    >>> convert("9", "degF", "K", difference=True)
    '5'
    >>> convert("1", "m", "s") is None, convert("60", "rpm", "Hz") is None
    (True, True)
    """
    registry = _registry()
    try:
        if _turns(source) != _turns(target):
            return None  # an angle has no dimension: pint makes 6.28 Hz of 60 rpm
        value = registry.Quantity(float(number), source or "dimensionless")
        converted = value.to(target or "dimensionless").magnitude
        if difference:
            zero = registry.Quantity(0.0, source or "dimensionless")
            converted -= zero.to(target or "dimensionless").magnitude
    except Exception:  # noqa: BLE001 (pint raises many kinds for an unknown or unfit unit)
        return None
    return f"{float(converted):.12g}"


@cache
def from_si(si_unit: str, unit: str) -> tuple[float, float] | None:
    """Return how to come to a unit from SI: a factor, and the SI value that reads 0.

    ``None`` where they do not fit.

    Examples
    --------
    >>> from_si("K", "degF"), from_si("Pa", "MPa"), from_si("m", "s")
    ((1.8, 255.372222222222), (1e-06, 0.0), None)
    """
    if convert("1", unit, si_unit) is None:
        return None
    registry = _registry()
    step = {"degC": "delta_degC", "degF": "delta_degF"}.get(unit, unit)
    size = registry.Quantity(1.0, step).to(si_unit).magnitude
    zero = registry.Quantity(0.0, unit).to(si_unit).magnitude
    return float(f"{1.0 / size:.15g}"), float(f"{zero:.15g}")


def spacing(start: str, stop: str, parts: int) -> str | None:
    """Return the step that goes from ``start`` to ``stop`` in ``parts`` equal parts.

    In the unit of ``start``; between two temperatures in degC it is a difference, in K.
    ``None`` when one is not a value with a unit, or they do not fit.

    Examples
    --------
    >>> spacing("5 cm", "20 cm", 3)
    '5 cm'
    >>> spacing("20 degC", "30 degC", 2)
    '5 K'
    """
    first, last = split_quantity(start), split_quantity(stop)
    if first is None or last is None or parts < 1:
        return None
    registry = _registry()
    try:
        unit = first.unit or "dimensionless"
        shifted = registry.Quantity(0.0, unit).to_base_units().magnitude != 0.0
        unit = "K" if shifted else unit
        ends = [registry.Quantity(float(e.number), e.unit or unit).to(unit) for e in (first, last)]
        step = (ends[1].magnitude - ends[0].magnitude) / parts
    except Exception:  # noqa: BLE001 (pint raises many kinds for an unknown or unfit unit)
        return None
    return f"{step:.12g} {'K' if shifted else first.unit}".strip()


def moved(value: str, difference: str, times: float) -> str | None:
    """Return a value and ``times`` a difference added to it, in the value's unit.

    ``None`` when one is not a value with a unit, or they do not fit.

    Examples
    --------
    >>> moved("20 degC", "5 K", -2)
    '10 degC'
    >>> moved("$k", "1 m", 1) is None
    True
    """
    first, step = split_quantity(value), split_quantity(difference)
    if first is None or step is None:
        return None
    registry = _registry()
    try:
        unit, other = first.unit or "dimensionless", step.unit or "dimensionless"
        size = registry.Quantity(float(step.number), other).to_base_units()
        zero = registry.Quantity(0.0, other).to_base_units()  # 5 degC as a difference is 5 K
        start = registry.Quantity(float(first.number), unit).to_base_units()
        if size.units != start.units:
            return None
        end = start.magnitude + times * (size.magnitude - zero.magnitude)
        number = registry.Quantity(end, start.units).to(unit).magnitude
    except Exception:  # noqa: BLE001 (pint raises many kinds for an unknown or unfit unit)
        return None
    return f"{number:.12g} {first.unit}".strip()


def is_temperature(key: str) -> bool:
    """Whether a key of a model file holds a temperature, and not a difference of two.

    The schema says that both are in K. The name tells them apart: what is not called a
    temperature, such as the tolerance of an exchange, may be a difference.

    Examples
    --------
    >>> [is_temperature(key) for key in ("temperature", "external_temperature", "tolerance")]
    [True, True, False]
    """
    return key == "temperature" or key.endswith("_temperature")


def is_difference(key: str) -> bool:
    """Whether a key of a model file in K holds the difference of two temperatures.

    A test holds every such key of the schema to be this or :func:`is_temperature`.
    """
    return key == "tolerance" or key.endswith(("_tolerance", "_difference"))


_system = System.EVERYDAY


def use_system(system: System) -> None:
    """Choose what units are offered first, and shown where none was chosen."""
    global _system
    _system = system


def system() -> System:
    """Return the units in use."""
    return _system


def starting_unit(key: str, unit: str) -> str:
    """Return the unit that an empty field starts with.

    Its own in SI, but degC for a temperature, unless SI alone is wanted; the usual imperial one
    where those are wanted.
    """
    known = family(unit)
    if known is not None and _system is System.IMPERIAL:
        return _imperial_first(known)[0]
    if unit == "K" and is_temperature(key) and _system is not System.PURE:
        return "degC"
    return display_unit(unit)


@dataclass(frozen=True, slots=True)
class Offer:
    """The units of a field.

    Parameters
    ----------
    first : tuple of str
        Those shown at once.
    more : tuple of (str, tuple of str), optional
        The rest, under their headings (to show with ``tr()``).
    """

    first: tuple[str, ...]
    more: tuple[tuple[str, tuple[str, ...]], ...] = ()

    @property
    def units(self) -> tuple[str, ...]:
        """Every unit offered."""
        return (*self.first, *(unit for _, units in self.more for unit in units))


def offered(unit: str) -> Offer:
    """Return the units to offer for a quantity whose SI unit is ``unit``.

    Only its own for a quantity that the table does not have.
    """
    own, known = display_unit(unit), family(unit)
    if known is None:
        return Offer((own,))
    if _system is System.IMPERIAL and known.other:
        first = _imperial_first(known)
        rest = tuple(u for u in (*known.first, *known.metric) if u not in first)
        return Offer(first, ((METRIC, rest),) if rest else ())
    first = known.first
    if _system is System.PURE:
        first = (own, *(u for u in first if u != own))
    groups = ((METRIC, known.metric), (OTHER, known.other))
    return Offer(first, tuple((title, units) for title, units in groups if units))


def _imperial_first(known: Family) -> tuple[str, ...]:
    wanted = known.imperial[-1][1] if known.imperial else ""
    order = (wanted, *known.other) if known.other else (*known.first,)
    return tuple(dict.fromkeys(filter(None, order)))


def fits(unit: str, si_unit: str) -> bool:
    """Whether a unit is one of the quantity that has this SI unit.

    Examples
    --------
    >>> fits("kgf/cm^2", "Pa"), fits("kg", "Pa"), fits("no such", "Pa"), fits("rpm", "Hz")
    (True, False, False, False)
    """
    return convert("1", unit, si_unit) is not None


@cache
def _turns(unit: str) -> bool:
    """Whether a unit has an angle in it, which gives it no dimension."""
    if not unit or unit == "dimensionless":
        return False
    _, root = _registry().get_root_units(_registry().Unit(unit))
    return "radian" in str(root)


@cache
def _registry() -> Any:
    from omphys.interfaces.units import unit_registry  # read from Omphys's cache on disk

    return unit_registry()
