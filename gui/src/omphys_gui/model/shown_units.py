"""The units that the results are shown in: a temperature in degC, a displacement in mm.

The units of each quantity, and those that suit the size of its values, are in
:mod:`~omphys_gui.model.unit_table`; pint has the conversions.

The engine writes its results in SI units, and the files stay so. What the window, its CSV
files and its report show goes through :class:`Scale`, which holds one unit and how to come to
it; :class:`ShownUnits` says which one each field of a run has, so that the picture, the plots
and the tables of a field agree.

Only what is known to be a temperature is moved by 273.15: the field ``temperature`` of a
physics of a module, which Omphys itself reads as an absolute one (in the data of the materials,
for example). A field in K with another name, or one that the user named in an equation of their
own, may be a difference, and stays in K.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from typing import Any

from omphys_gui.model.unit_table import System, family
from omphys_gui.model.units import Offer, display_unit, from_si, offered, system

DECIMALS = 9
"""Digits after the point kept of a shifted value: the subtraction leaves no more that mean
anything, and 20 degC would read 20.000000000000057."""

TEMPERATURE = "temperature"
"""The name of the absolute temperature, in the fields and in the data of the materials."""


@dataclass(frozen=True, slots=True)
class Scale:
    """A unit, and how to come to it from SI.

    Parameters
    ----------
    unit : str, optional
        The unit, as a model file writes it; empty for the SI unit of the value itself.
    factor : float, optional
        How many of the unit there are in one SI unit.
    zero : float, optional
        The SI value that reads 0: 273.15 (K) for degC.

    Examples
    --------
    >>> Scale("degC", zero=273.15).value(293.15), Scale("mm", 1e3).value(0.25)
    (20.0, 250.0)
    """

    unit: str = ""
    factor: float = 1.0
    zero: float = 0.0

    @property
    def shift(self) -> float:
        """How far the zero of the unit is from that of the quantity, in the unit."""
        return self.zero * self.factor

    def value(self, si: float) -> float:
        """Return an SI value in the unit; NaN stays NaN."""
        return round((si - self.zero) * self.factor, DECIMALS) if self.zero else si * self.factor

    def values(self, si: Any) -> Any:
        """Return a NumPy array of SI values in the unit."""
        import numpy as np

        if self.zero:
            return np.round((si - self.zero) * self.factor, DECIMALS)
        return si if self.factor == 1.0 else si * self.factor

    def difference(self, si: float) -> float:
        """Return the difference of two SI values in the unit: 5 K are 5 degC."""
        return si * self.factor

    def label(self, si_unit: str) -> str:
        """Return the unit to write beside the values."""
        return self.unit or si_unit


SI = Scale()
"""The values as the engine wrote them."""


@cache
def _scale(si_unit: str, unit: str, *, difference: bool = False) -> Scale:
    found = from_si(si_unit, unit)
    if found is None:
        return SI
    factor, zero = found
    return Scale(unit, factor, 0.0 if difference else zero)


def by_size(si_unit: str, size: float | None) -> Scale:
    """Return the unit that suits values of a size, given in SI, in the units in use.

    The SI unit where the quantity is not known, and for K: it may be a difference.

    Examples
    --------
    >>> [by_size("m", size).unit for size in (2.0, 0.1, 0.00016, 2e-5, 0.0)]
    ['m', 'mm', 'mm', 'um', 'm']
    >>> [by_size("Pa", size).unit for size in (2.5e8, 101325.0, 12.0)], by_size("", 3.0) == SI
    (['MPa', 'kPa', 'Pa'], True)
    """
    own = display_unit(si_unit)
    if own == "K" or family(own) is None:
        return SI
    return _scale(own, _suiting(own, size))


def _suiting(own: str, size: float | None) -> str:
    """Return the unit for a size, by the steps of the table."""
    known, now = family(own), system()
    if known is None or now is System.PURE:
        return own
    steps = known.everyday
    if now is System.IMPERIAL:
        steps = known.imperial or (((0, known.other[0]),) if known.other else steps)
    if not steps:
        return own
    if size is None or not math.isfinite(size) or size == 0.0:
        units = [unit for _, unit in steps]
        return own if own in units else units[-1]
    return next(unit for least, unit in steps if abs(size) >= least)


def shown_in(si_unit: str, unit: str) -> Scale:
    """Return a unit by its name, for a field in an SI unit; :data:`SI` where it is not one."""
    own = display_unit(si_unit)
    known = family(own)
    return _scale(own, unit) if known is not None and unit in known.units else SI


@dataclass(frozen=True, slots=True)
class Measured:
    """A quantity of the results, which can be shown in another unit.

    Parameters
    ----------
    physics, name : str
        Where it comes from and what it is, as the manifest calls them.
    si_unit : str
        Its SI unit.
    size : float, optional
        Its largest value, in SI, to choose a unit by; the range of the field when omitted.
    difference : bool, optional
        Whether the values are differences of the quantity: 5 K are 5 degC.
    """

    physics: str
    name: str
    si_unit: str
    size: float | None = None
    difference: bool = False


def largest(values: Iterable[Any]) -> float | None:
    """Return the largest size among some values that are numbers; ``None`` for none."""
    sizes = [abs(float(v)) for v in values if _number(v)]
    return max(sizes, default=None)


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


class ShownUnits:
    """The unit of each quantity of a run: the one chosen, or the one that suits its values.

    The size of a field is that of its largest value in the manifest, over all the steps of the
    run, so it has one unit in every picture, plot and table, and an animation keeps it. What was
    chosen holds for the quantity of that name in every model, till it is left to the size again.

    Parameters
    ----------
    manifest : mapping, optional
        The run's.
    chosen : iterable of (str, str, str), optional
        What was chosen: a name, its SI unit and the unit, as :attr:`chosen` gives them.
    """

    def __init__(
        self, manifest: Mapping[str, Any] | None = None, chosen: Iterable[Iterable[str]] = ()
    ) -> None:
        self._manifest: Mapping[str, Any] = manifest or {}
        self._chosen: dict[tuple[str, str], str] = {}
        self.restore(chosen)

    def follow(self, manifest: Mapping[str, Any]) -> None:
        """Pass to another run; what was chosen stays."""
        self._manifest = manifest

    def restore(self, chosen: Iterable[Iterable[str]]) -> None:
        """Take what was chosen before, in the place of what is chosen now."""
        self._chosen = {(name, si_unit): unit for name, si_unit, unit in chosen}

    @property
    def chosen(self) -> tuple[tuple[str, str, str], ...]:
        """What was chosen, to keep or to give to another process."""
        return tuple((name, si_unit, unit) for (name, si_unit), unit in self._chosen.items())

    def offer(self, what: Measured) -> Offer:
        """Return the units that a quantity can be shown in; none where there is only its own."""
        own = display_unit(what.si_unit)
        if own == "K" and not (what.difference or self._absolute(what.physics, what.name, own)):
            return Offer(())
        known = family(own)
        return offered(own) if known is not None and len(known.units) > 1 else Offer(())

    def choose(self, what: Measured, unit: str) -> None:
        """Show a quantity in a unit from now on; an empty one leaves it to the size again."""
        if not unit:
            self._chosen.pop(self._key(what), None)
        elif unit in self.offer(what).units:
            self._chosen[self._key(what)] = unit

    def is_chosen(self, what: Measured) -> bool:
        """Whether somebody chose the unit, and not the size of the values."""
        return self._chosen.get(self._key(what)) in self.offer(what).units

    def scale(self, what: Measured) -> Scale:
        """Return the unit that a quantity is shown in."""
        units = self.offer(what).units
        if not units:
            return SI
        own = display_unit(what.si_unit)
        unit = self._chosen.get(self._key(what), "")
        if unit not in units:
            size = self._size(what.physics, what.name) if what.size is None else what.size
            unit = _suiting(own, size)
            if what.difference and unit == "degC":
                unit = "K"  # 5 degC would read as a temperature
        return _scale(own, unit, difference=what.difference)

    def of(self, physics: str, name: str, si_unit: str) -> Scale:
        """Return the unit that a field is shown in."""
        return self.scale(Measured(physics, name, si_unit))

    @staticmethod
    def _key(what: Measured) -> tuple[str, str]:
        """Return what a choice holds for: a name, but one for all the frequencies of a mode."""
        own = display_unit(what.si_unit)
        name = "frequency" if own == "Hz" else what.name
        if name.startswith("effective_mass_"):
            name = "effective_mass"
        if what.difference and own == "K":
            name = f"difference of {name}"
        return name, own

    def _absolute(self, physics: str, name: str, si_unit: str) -> bool:
        """Whether a field is known to be a temperature and not a difference of two."""
        if name != TEMPERATURE or si_unit != "K":
            return False
        known = self._manifest.get("physics")
        entry = known.get(physics) if isinstance(known, Mapping) else None
        # An equation of the user's own names its field as the user likes.
        return isinstance(entry, Mapping) and "type" in entry and "equation" not in entry

    def _size(self, physics: str, name: str) -> float | None:
        ends = [
            abs(float(entry[key]))
            for entry in self._manifest.get("fields") or ()
            if isinstance(entry, Mapping)
            and (entry.get("physics"), entry.get("name")) == (physics, name)
            for key in ("min", "max")
            if isinstance(entry.get(key), int | float)
        ]
        return max(ends, default=None)
