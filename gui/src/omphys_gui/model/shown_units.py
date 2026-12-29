"""The units that the results are shown in: a temperature in degC, a displacement in mm.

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
from typing import Any

ZERO_CELSIUS = 273.15
"""0 degC, in K."""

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
        return round(si - self.zero, DECIMALS) * self.factor if self.zero else si * self.factor

    def values(self, si: Any) -> Any:
        """Return a NumPy array of SI values in the unit."""
        import numpy as np

        if self.zero:
            return np.round(si - self.zero, DECIMALS) * self.factor
        return si if self.factor == 1.0 else si * self.factor

    def difference(self, si: float) -> float:
        """Return the difference of two SI values in the unit: 5 K are 5 degC."""
        return si * self.factor

    def label(self, si_unit: str) -> str:
        """Return the unit to write beside the values."""
        return self.unit or si_unit


SI = Scale()
"""The values as the engine wrote them."""

_DEGREES = {"degC": Scale("degC", zero=ZERO_CELSIUS), "K": Scale("K")}
_BY_SIZE: Mapping[str, tuple[tuple[float, Scale], ...]] = {
    "m": (
        (1.0, Scale("m")),
        (1e-4, Scale("mm", 1e3)),
        (0.0, Scale("um", 1e6)),
    ),
    "Pa": (
        (1e6, Scale("MPa", 1e-6)),
        (1e3, Scale("kPa", 1e-3)),
        (0.0, Scale("Pa")),
    ),
}
"""For an SI unit, those to choose from, each with the least size it is chosen for by itself."""


def by_size(si_unit: str, size: float | None) -> Scale:
    """Return the unit that suits values of a size, given in SI; the SI unit where none is known.

    Examples
    --------
    >>> [by_size("m", size).unit for size in (2.0, 0.1, 0.00016, 2e-5, 0.0)]
    ['m', 'mm', 'mm', 'um', 'm']
    >>> [by_size("Pa", size).unit for size in (2.5e8, 101325.0, 12.0)], by_size("W", 3.0) == SI
    (['MPa', 'kPa', 'Pa'], True)
    """
    known = _BY_SIZE.get(si_unit)
    if known is None:
        return SI
    if size is None or not math.isfinite(size) or size == 0.0:
        return Scale(si_unit)
    return next(shown for least, shown in known if abs(size) >= least)


def shown_in(si_unit: str, unit: str) -> Scale:
    """Return a unit by its name, for a field in an SI unit; :data:`SI` where it is not one."""
    known = _DEGREES.values() if si_unit == "K" else (s for _, s in _BY_SIZE.get(si_unit, ()))
    return next((shown for shown in known if shown.unit == unit), SI)


class ShownUnits:
    """The unit of each field of a run: the one chosen, or the one that suits its values.

    The size of a field is that of its largest value in the manifest, over all the steps of the
    run, so it has one unit in every picture, plot and table, and an animation keeps it.

    Parameters
    ----------
    manifest : mapping, optional
        The run's.
    chosen : iterable of (str, str, str), optional
        What was chosen: a physics, a field and its unit, as :attr:`chosen` gives them.
    """

    def __init__(
        self, manifest: Mapping[str, Any] | None = None, chosen: Iterable[Iterable[str]] = ()
    ) -> None:
        self._manifest: Mapping[str, Any] = manifest or {}
        self._model = _model_name(self._manifest)
        self._chosen = {(physics, name): unit for physics, name, unit in chosen}

    def follow(self, manifest: Mapping[str, Any]) -> None:
        """Pass to another run; what was chosen stays if it is of the same model."""
        self._manifest = manifest
        before, self._model = self._model, _model_name(manifest)
        if self._model != before:
            self._chosen.clear()

    @property
    def chosen(self) -> tuple[tuple[str, str, str], ...]:
        """What was chosen, to give to another process."""
        return tuple((physics, name, unit) for (physics, name), unit in self._chosen.items())

    def choices(self, physics: str, name: str, si_unit: str) -> tuple[str, ...]:
        """Return the units that a field can be shown in; none where there is only its own."""
        if self._absolute(physics, name, si_unit):
            return tuple(_DEGREES)
        return tuple(shown.unit for _, shown in reversed(_BY_SIZE.get(si_unit, ())))

    def choose(self, physics: str, name: str, si_unit: str, unit: str) -> None:
        """Show a field in a unit from now on; all the temperatures of a run go together."""
        if unit in self.choices(physics, name, si_unit):
            self._chosen[self._key(physics, name, si_unit)] = unit

    def of(self, physics: str, name: str, si_unit: str) -> Scale:
        """Return the unit that a field is shown in."""
        wanted = self._chosen.get(self._key(physics, name, si_unit))
        if self._absolute(physics, name, si_unit):
            return _DEGREES[wanted or "degC"]
        if wanted is not None:
            return shown_in(si_unit, wanted)
        return by_size(si_unit, self._size(physics, name))

    def _key(self, physics: str, name: str, si_unit: str) -> tuple[str, str]:
        return ("", TEMPERATURE) if self._absolute(physics, name, si_unit) else (physics, name)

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


def _model_name(manifest: Mapping[str, Any]) -> Any:
    model = manifest.get("model")
    return model.get("name") if isinstance(model, Mapping) else None
