"""Physical dimensions as exponents of the seven SI base dimensions (ADR 0015).

A :class:`Dimension` is what a value *is* (a length, a heat flux...), without
its magnitude or unit. It lets the expression checker multiply, divide and
raise dimensions to powers without handing pint objects out of the shared
kernel (ADR 0010).
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from fractions import Fraction

from omphys.domain.shared.errors import InvariantViolationError

_MAX_DENOMINATOR = 1000
"""Exponents are kept as fractions; 0.25 or 1/3 are exact, 0.1234567 is rounded."""

BASE_SYMBOLS: tuple[tuple[str, str], ...] = (
    ("mass", "kg"),
    ("length", "m"),
    ("time", "s"),
    ("current", "A"),
    ("temperature", "K"),
    ("amount", "mol"),
    ("luminosity", "cd"),
)
"""Base dimensions in display order, with the symbol of their SI base unit."""


def exponent(value: float | Fraction) -> Fraction:
    """Return ``value`` as a fraction with a small denominator.

    Raises
    ------
    InvariantViolationError
        If ``value`` is not a finite real number.
    """
    if isinstance(value, bool) or not isinstance(value, int | float | Fraction):
        msg = f"a dimension exponent must be a real number, got {value!r}"
        raise InvariantViolationError(msg)
    if type(value) is Fraction and value.denominator <= _MAX_DENOMINATOR:
        return value  # already exact: the case of every product of two dimensions
    try:
        return Fraction(value).limit_denominator(_MAX_DENOMINATOR)
    except (OverflowError, ValueError) as error:
        msg = f"a dimension exponent must be finite, got {value!r}"
        raise InvariantViolationError(msg) from error


@dataclass(frozen=True, slots=True)
class Dimension:
    """Exponents of the seven SI base dimensions.

    Parameters
    ----------
    mass, length, time, current, temperature, amount, luminosity : Fraction
        Exponent of each base dimension; plain numbers are converted to
        fractions (``0.25`` → ``1/4``). All zero for a dimensionless value.

    Examples
    --------
    >>> heat_flux = Dimension(mass=1, time=-3)  # W/m^2 = kg/s^3
    >>> str(heat_flux)
    'kg/s^3'
    >>> str(Dimension(length=2) ** 0.5)
    'm'
    """

    mass: Fraction = Fraction(0)
    length: Fraction = Fraction(0)
    time: Fraction = Fraction(0)
    current: Fraction = Fraction(0)
    temperature: Fraction = Fraction(0)
    amount: Fraction = Fraction(0)
    luminosity: Fraction = Fraction(0)

    def __post_init__(self) -> None:
        """Store every exponent as a fraction."""
        for item in fields(self):
            object.__setattr__(self, item.name, exponent(getattr(self, item.name)))

    @property
    def exponents(self) -> tuple[Fraction, ...]:
        """Exponents in the order of :data:`BASE_SYMBOLS`."""
        return tuple(getattr(self, name) for name, _ in BASE_SYMBOLS)

    @property
    def is_dimensionless(self) -> bool:
        """Whether every exponent is zero."""
        return not any(self.exponents)

    def __mul__(self, other: Dimension) -> Dimension:
        """Dimension of a product."""
        return Dimension(*(a + b for a, b in zip(self.exponents, other.exponents, strict=True)))

    def __truediv__(self, other: Dimension) -> Dimension:
        """Dimension of a quotient."""
        return Dimension(*(a - b for a, b in zip(self.exponents, other.exponents, strict=True)))

    def __pow__(self, power: float | Fraction) -> Dimension:
        """Dimension of a power: every exponent multiplied by ``power``."""
        factor = exponent(power)
        return Dimension(*(a * factor for a in self.exponents))

    def __str__(self) -> str:
        """Return the SI unit of the dimension for messages, or ``"dimensionless"``.

        A dimension with a named SI unit in
        :data:`~omphys.domain.shared.units.NAMED_SI_UNITS` is written with it
        (``"W/m^2"``); any other in SI base units (``"kg/(s^4*K)"``). pint reads
        both.
        """
        if self.is_dimensionless:
            return "dimensionless"
        # Imported here: units.py builds on quantity.py, which builds on this module.
        from omphys.domain.shared.units import NAMED_SI_UNITS, si_symbol

        text = self.base_units()
        named = si_symbol(text)
        return named if named in NAMED_SI_UNITS else text

    def base_units(self) -> str:
        """Return the dimension in SI base units, e.g. ``"kg/s^3"``; ``"1"`` if dimensionless."""
        up = [
            _power(sym, e)
            for (_, sym), e in zip(BASE_SYMBOLS, self.exponents, strict=True)
            if e > 0
        ]
        down = [
            _power(sym, -e)
            for (_, sym), e in zip(BASE_SYMBOLS, self.exponents, strict=True)
            if e < 0
        ]
        text = "*".join(up) or "1"
        if len(down) == 1:
            text += f"/{down[0]}"
        elif down:
            text += f"/({'*'.join(down)})"
        return text


DIMENSIONLESS = Dimension()
"""The dimension of pure numbers."""


def _power(symbol: str, power: Fraction) -> str:
    if power == 1:
        return symbol
    text = str(power.numerator) if power.denominator == 1 else f"{float(power):g}"
    return f"{symbol}^{text}"
