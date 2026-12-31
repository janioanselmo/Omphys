"""Physical quantities with explicit units, stored in SI (ADR 0005, ADR 0010).

Every physical value enters the domain through :class:`Quantity`. The unit is
parsed with pint and the value is converted to SI base units once, at the
domain boundary; the rest of the code works with plain SI floats.

Temperatures need care because °C and °F have an offset:

- a lone ``degC`` or ``degF`` is an *absolute* temperature (20 °C → 293.15 K)
  unless ``difference=True`` is passed (a 20 °C rise → 20 K);
- inside a compound unit, such as ``J/(kg*degC)``, pint already treats the
  degree as a difference, which is the physically correct reading.
"""

from __future__ import annotations

import math
import re
import tokenize
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache, lru_cache
from typing import TYPE_CHECKING, Any

import pint

from omphys.domain.shared.dimension import Dimension, exponent
from omphys.domain.shared.errors import InvariantViolationError, UnitError
from omphys.domain.shared.unit_hints import suggested_units

if TYPE_CHECKING:
    from pint.facets.plain import PlainQuantity

_PINT_DIMENSIONS = {
    "[mass]": "mass",
    "[length]": "length",
    "[time]": "time",
    "[current]": "current",
    "[temperature]": "temperature",
    "[substance]": "amount",
    "[luminosity]": "luminosity",
}
"""pint's base dimensions, by the field name of :class:`Dimension`."""

_NUMBER_AND_UNIT = re.compile(
    r"^\s*(?P<number>[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*(?P<unit>.*?)\s*$"
)


_DECIMAL_COMMA = re.compile(r"\s*[+-]?(?P<before>[\d.]*),(?P<after>\d+)")
"""A number written with a comma."""


def decimal_comma(text: str) -> str:
    """Return what to write instead of a number with a comma, or ``""`` when there is none.

    The number is never read: ``1,500`` may be one and a half or one thousand five hundred.

    Examples
    --------
    >>> decimal_comma("1,5 mm")
    "'1,5 mm' has a comma: use a point for decimals: 1.5 mm"
    >>> decimal_comma("1,500")
    "'1,500' has a comma: use a point for decimals, 1.500, and nothing between thousands, 1500"
    >>> decimal_comma("1.5 mm")
    ''
    """
    match = _DECIMAL_COMMA.match(text)
    if match is None:
        return ""
    about = f"{text!r} has a comma: use a point for decimals"
    if match["before"].count(".") or text.count(",") > 1:
        return f"{about}, as in 1.5, and nothing between thousands"
    point, joined = (text.strip().replace(",", sign) for sign in (".", ""))
    if len(match["after"]) == len("000") and match["before"].strip("0"):
        return f"{about}, {point}, and nothing between thousands, {joined}"
    return f"{about}: {point}"


_UNREADABLE = (
    ArithmeticError,
    AssertionError,
    AttributeError,
    LookupError,
    RecursionError,
    TypeError,
    ValueError,
    tokenize.TokenError,
)
"""What pint raises for a text that is not a unit, besides its own errors."""

_registry_source: Callable[[], Any] = pint.UnitRegistry


def use_registry_source(source: Callable[[], Any]) -> None:
    """Set how the domain's unit registry is made; no effect once it is in use.

    The registry takes long to build, so the composition root gives a source
    that reads it from a cache; the domain itself does no input or output.

    Parameters
    ----------
    source : callable
        Returns a :class:`pint.UnitRegistry` with pint's default definitions.
    """
    global _registry_source
    _registry_source = source


@cache
def _registry() -> pint.UnitRegistry:  # type: ignore[type-arg,unused-ignore]  # generic in pint 0.25
    """Return the single unit registry used by the whole domain."""
    registry: pint.UnitRegistry = _registry_source()  # type: ignore[type-arg,unused-ignore]
    return registry


def _exists(unit: str) -> bool:
    """Whether pint knows a unit."""
    try:
        _registry().Unit(unit)
    except (*_UNREADABLE, pint.PintError):
        return False
    return True


_LONGEST_UNIT = 200
_HIGHEST_POWER = 10_000
_POWER = re.compile(r"(?:\*\*|\^)\s*(\([^()]*\)|[-+]?[\w.]+(?:(?<=[eE])[-+]\w+)?)")
_NUMBER = re.compile(r"(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_SUPERSCRIPTS = re.compile(r"[⁰¹²³⁴⁵⁶⁷⁸⁹]{3,}")


def _check_unit_size(unit: str) -> None:
    """Refuse a unit that pint would take for ever to read: ``m^9^9^9`` is worked out first."""
    if len(unit) > _LONGEST_UNIT:
        msg = f"cannot read unit '{unit[:40]}...': it has {len(unit)} characters"
        raise UnitError(msg)
    powers = _POWER.findall(unit)
    size = 1.0
    for power in powers:
        size *= max((float(n) for n in _NUMBER.findall(power)), default=1.0) or 1.0
    signs = unit.replace("**", "^").count("^")
    chained = _POWER.sub("^", unit)  # as in m^9^9, worked out from the right
    if (
        len(powers) != signs
        or re.search(r"\^\s*\^", chained)
        or size > _HIGHEST_POWER
        or _SUPERSCRIPTS.search(unit)
    ):
        msg = f"cannot read unit {unit!r}: a power is too high; write it as in kg/m^3"
        raise UnitError(msg)


def _is_finite(value: float) -> bool:
    try:
        return math.isfinite(value)
    except OverflowError:  # a whole number of more than 308 digits
        return False


def _as_pint(value: float, unit: str, *, difference: bool) -> PlainQuantity[Any]:
    """Build a pint quantity, turning offset units into differences on request."""
    _check_unit_size(unit)
    registry = _registry()
    try:
        quantity = registry.Quantity(value, unit)
        if difference:
            # Subtracting zero of the same unit yields a delta unit (degC -> delta_degC)
            # and leaves multiplicative units unchanged.
            quantity = quantity - registry.Quantity(0, unit)
    except (pint.UndefinedUnitError, pint.errors.DefinitionSyntaxError) as error:
        meant = " or ".join(map(repr, suggested_units(unit, _exists)))
        msg = f"unknown unit {unit!r}: " + (f"did you mean {meant}?" if meant else str(error))
        raise UnitError(msg) from error
    except pint.PintError as error:
        raise UnitError(f"cannot read unit {unit!r}: {error}") from error
    except _UNREADABLE as error:
        # pint evaluates the text: what goes wrong is said in the words of Python.
        why = "a unit has no number of its own; " if "scaling factor" in str(error) else ""
        msg = f"cannot read unit {unit!r}: {why}write it as in W/(m*K) or kg/m^3"
        raise UnitError(msg) from error
    return quantity


def _in_si(value: float, unit: str, *, difference: bool) -> PlainQuantity[Any]:
    """Build a pint quantity in SI base units."""
    quantity = _as_pint(value, unit, difference=difference)
    try:
        return quantity.to_base_units()
    except (pint.PintError, ArithmeticError) as error:  # as dB, or degC in a product
        msg = f"cannot convert unit {unit!r} to SI: it has a zero or a scale of its own"
        raise UnitError(msg) from error


ANGULAR_FREQUENCY = "rad/s"
"""The SI unit of an angular frequency, also of one given in rpm or in turns per second."""


def angular_frequency_message(name: str, value: float) -> str:
    """Say that an angular frequency, in rad/s, was given for a frequency, and what to write.

    Examples
    --------
    >>> angular_frequency_message("frequency", 1000)
    'frequency is asked in Hz, but 1000 rad/s is an angular frequency: write 159.155 Hz'
    """
    return (
        f"{name} is asked in Hz, but {value:g} rad/s is an angular frequency: "
        f"write {value / (2 * math.pi):g} Hz"
    )


@dataclass(frozen=True, slots=True)
class Quantity:
    """Immutable physical quantity, stored as an SI value and its SI base unit.

    Build it with :meth:`of`, :meth:`parse` or :meth:`dimensionless` rather than
    with the constructor, so that the unit is checked and converted.

    Parameters
    ----------
    si_value : float
        Magnitude in SI base units.
    si_unit : str
        SI base unit in pint's compact notation (e.g. ``"kg*m/K/s**3"`` for
        W/(m·K)); empty for dimensionless quantities.

    Raises
    ------
    InvariantViolationError
        If ``si_value`` is not a finite number.

    Examples
    --------
    >>> Quantity.parse("5 mm").si_value
    0.005
    >>> Quantity.of(20, "degC").si_value
    293.15
    >>> Quantity.of(20, "degC", difference=True).si_value
    20.0
    """

    si_value: float
    si_unit: str

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if isinstance(self.si_value, bool) or not isinstance(self.si_value, int | float):
            msg = f"quantity value must be a real number, got {self.si_value!r}"
            raise InvariantViolationError(msg)
        if not _is_finite(self.si_value):
            msg = f"quantity value must be finite, got {self.si_value!r}"
            raise InvariantViolationError(msg)
        object.__setattr__(self, "si_value", float(self.si_value))

    @classmethod
    def of(cls, value: float, unit: str, *, difference: bool = False) -> Quantity:
        """Create a quantity from a value and a unit, converting it to SI.

        Parameters
        ----------
        value : float
            Magnitude in ``unit``.
        unit : str
            Any unit pint understands (e.g. ``"mm"``, ``"mS/cm"``, ``"degC"``);
            an empty string means dimensionless.
        difference : bool, optional
            Read an offset unit (°C, °F) as a temperature difference instead of
            an absolute temperature. No effect on other units.

        Returns
        -------
        Quantity
            The quantity in SI base units.

        Raises
        ------
        UnitError
            If the unit is unknown or malformed.
        InvariantViolationError
            If the value is not a finite real number.
        """
        if isinstance(value, bool) or not isinstance(value, int | float):
            msg = f"quantity value must be a real number, got {value!r}"
            raise InvariantViolationError(msg)
        if not _is_finite(value):
            msg = f"quantity value must be finite, got {value!r}"
            raise InvariantViolationError(msg)
        base = _in_si(value, unit, difference=difference)
        return cls(si_value=float(base.magnitude), si_unit=f"{base.units:~C}")

    @classmethod
    def parse(cls, text: str, *, difference: bool = False) -> Quantity:
        """Create a quantity from text such as ``"5 mm"`` or ``"1.2e3 W/(m*K)"``.

        Parameters
        ----------
        text : str
            A number followed by an optional unit.
        difference : bool, optional
            As in :meth:`of`.

        Returns
        -------
        Quantity
            The quantity in SI base units.

        Raises
        ------
        UnitError
            If the text does not start with a number, or the unit is unknown.
        """
        if comma := decimal_comma(text):
            raise UnitError(comma)
        match = _NUMBER_AND_UNIT.match(text)
        if match is None:
            msg = f"cannot read quantity {text!r}: expected a number followed by a unit"
            raise UnitError(msg)
        return cls.of(float(match["number"]), match["unit"], difference=difference)

    @classmethod
    def dimensionless(cls, value: float) -> Quantity:
        """Create a dimensionless quantity (e.g. a ratio or an emissivity)."""
        return cls.of(value, "")

    @property
    def dimension(self) -> Dimension:
        """Physical dimension, as exponents of the SI base dimensions.

        Raises
        ------
        UnitError
            If the unit involves a dimension outside the seven SI base ones.
        """
        return _dimension_of(self.si_unit)

    @property
    def is_dimensionless(self) -> bool:
        """Whether the quantity has no physical dimension."""
        return self.si_unit == ""

    def to(self, unit: str, *, difference: bool = False) -> float:
        """Return the magnitude expressed in another unit.

        Parameters
        ----------
        unit : str
            Target unit, with the same dimension as this quantity.
        difference : bool, optional
            Read an offset target unit (°C, °F) as a difference, so that 20 K
            becomes 20 °C rather than -253.15 °C.

        Returns
        -------
        float
            The magnitude in ``unit``.

        Raises
        ------
        UnitError
            If the unit is unknown or has a different dimension.
        """
        target = _as_pint(0, unit, difference=difference).units
        try:
            converted = _registry().Quantity(self.si_value, self.si_unit).to(target)
        except pint.DimensionalityError as error:
            msg = f"cannot express {self} in {unit!r}: {error}"
            raise UnitError(msg) from error
        return float(converted.magnitude)

    def has_dimension_of(self, unit: str) -> bool:
        """Whether this quantity has the same physical dimension as ``unit``.

        Raises
        ------
        UnitError
            If ``unit`` is unknown.
        """
        return si_unit_of(unit) == self.si_unit

    def require_dimension(self, unit: str, *, name: str = "quantity") -> Quantity:
        """Return ``self`` if it has the dimension of ``unit``; raise otherwise.

        Parameters
        ----------
        unit : str
            Unit that sets the expected dimension (e.g. ``"W/(m*K)"``).
        name : str, optional
            What the quantity is, for the error message (e.g. ``"thermal conductivity"``).

        Returns
        -------
        Quantity
            This quantity, unchanged.

        Raises
        ------
        UnitError
            If the dimensions differ or ``unit`` is unknown.
        """
        if not self.has_dimension_of(unit):
            raise UnitError(self.misfit(unit, name=name))
        return self

    def misfit(self, unit: str, *, name: str) -> str:
        """Return why this quantity, of another unit, does not do where ``unit`` is asked.

        An angular frequency in the place of one in Hz is told by its name, with the value to
        write: 2 pi times smaller. So are ``C``, the coulomb, for a temperature, and a kelvin
        left out of a denominator (``W/m^2 K``, or ``W/mK``, with millikelvins).
        """
        if unit == "Hz" and self.si_unit == ANGULAR_FREQUENCY:
            return angular_frequency_message(name, self.si_value)
        problem = f"{name} must have the dimension of {unit!r}, got {self}"
        if self.has_dimension_of("coulomb") and si_unit_of(unit) == "K":
            return f"{problem}: C is the coulomb, write {self.si_value:g} degC"
        if "K)" in unit and si_unit_of(f"{unit}*K^2") == self.si_unit:
            return f"{problem}: K is outside the denominator, write {unit}"
        if unit == "W/(m*K)" and si_unit_of("W/mK") == self.si_unit:
            return f"{problem}: mK is the millikelvin, write {unit}"
        return problem

    def __str__(self) -> str:
        """Return ``"<value> <SI unit>"`` for messages, e.g. ``"0.005 m"`` or ``"50 W/m^2"``.

        The unit is written with the named SI units (:func:`~omphys.domain.shared.units.si_symbol`:
        ``W/m^2`` rather than ``kg/s**3``); the value stays in SI, so pint reads
        the text back as the same quantity. Code compares :attr:`si_unit`, never
        this text.
        """
        # Imported here: units.py builds on this module's pint registry.
        from omphys.domain.shared.units import si_symbol

        return f"{self.si_value:g} {si_symbol(self.si_unit)}".rstrip()


@lru_cache(maxsize=1024)
def angle_power(unit: str) -> float:
    """Return the power of the angle in a unit: 1 for ``rpm`` and ``rad/s``, 0 for ``Hz``.

    An angle has no dimension, so :class:`~omphys.domain.shared.Dimension` does not tell it.

    Raises
    ------
    UnitError
        If the unit is unknown or malformed.
    """
    base = _in_si(1, unit, difference=True)
    powers: dict[str, Any] = dict(base.unit_items())
    return float(powers.get("radian", 0))


@lru_cache(maxsize=1024)
def si_unit_of(unit: str) -> str:
    """SI base unit of ``unit``, an offset unit read as a difference; pint reads each unit once.

    Raises
    ------
    UnitError
        If the unit is unknown or malformed.
    """
    return Quantity.of(1, unit, difference=True).si_unit


def unit_dimension(unit: str) -> Dimension:
    """Dimension of ``unit``, as :attr:`Quantity.dimension` of one of it.

    Raises
    ------
    UnitError
        As :func:`si_unit_of`, or if it involves a dimension outside the seven SI base ones.
    """
    return _dimension_of(si_unit_of(unit))


@cache
def _dimension_of(si_unit: str) -> Dimension:
    """Dimension of an SI base unit written by :meth:`Quantity.of`."""
    dimensionality = _registry().Quantity(1, si_unit).dimensionality
    exponents: dict[str, float] = {}
    for key, power in dimensionality.items():
        name = _PINT_DIMENSIONS.get(str(key))
        if name is None:
            msg = f"unit {si_unit!r} has the dimension {key}, which is not an SI base dimension"
            raise UnitError(msg)
        exponents[name] = float(power.real)
    return Dimension(**{k: exponent(v) for k, v in exponents.items()})
