"""The keys a type of co-simulation adds to the model file, as it declares them (ADR 0053).

A quantity is declared as for a boundary condition
(:class:`~omphys.domain.physics.ParameterSpec`); a text, a choice or a number, as a
:class:`SettingSpec`. The declaration is for forms and editors: the type reads and checks
its settings itself (:attr:`CoSimulationType.read
<omphys.domain.cosimulation.CoSimulationType.read>`).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum

from omphys.domain.physics import ParameterSpec
from omphys.domain.shared import Identifier, InvariantViolationError
from omphys.domain.shared.titles import check_title


class SettingKind(Enum):
    """What a setting takes: any text, a number or a whole number."""

    TEXT = "text"
    NUMBER = "number"
    INTEGER = "integer"


class ExchangePlace(Enum):
    """What the interfaces of a type name: boundaries, or regions (ADR 0065)."""

    BOUNDARIES = "boundaries"
    REGIONS = "regions"


@dataclass(frozen=True, slots=True)
class SettingSpec:
    """A key that takes a text, one of some choices or a number without a unit.

    Parameters
    ----------
    name : Identifier
        The key.
    description : str, optional
        What it is, in one line.
    required : bool, optional
        Whether it must be given. ``True`` by default.
    kind : SettingKind, optional
        What it takes; a text by default.
    choices : tuple of str, optional
        The texts it takes; any text when empty.
    minimum, maximum : float or None, optional
        Inclusive bounds of a number.
    default : str, float or None, optional
        The value used when an optional key is left out, for the help of a form.
    settings : tuple of ParameterSpec or SettingSpec, optional
        The keys of the map that a choice may be written as instead, with its details
        (``exchange: {scheme: implicit, tolerance: 1 mK}``).
    title : str, optional
        What a person reads for ``name``; made from it when empty.

    Raises
    ------
    InvariantViolationError
        If a required key has a default, the default is not a choice or is out of bounds, a
        text has bounds or a number has choices, or a key without choices has settings.
    """

    name: Identifier
    description: str = ""
    required: bool = True
    kind: SettingKind = SettingKind.TEXT
    choices: tuple[str, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    default: str | float | None = None
    settings: tuple[ParameterSpec | SettingSpec, ...] = ()
    title: str = ""

    def __post_init__(self) -> None:
        """Validate the invariants."""
        check_title(self.title, f"key {self.name}")
        object.__setattr__(self, "choices", tuple(self.choices))
        object.__setattr__(self, "settings", tuple(self.settings))
        bounded = self.minimum is not None or self.maximum is not None
        text = self.kind is SettingKind.TEXT
        problem = ""
        if self.required and self.default is not None:
            problem = "only an optional key takes a default"
        elif bounded if text else self.choices:
            problem = "bounds are for numbers and choices for texts"
        elif self.settings and not self.choices:
            problem = "only a choice takes settings"
        elif self.default is not None and not self.takes(self.default):
            problem = f"the default {self.default!r} is not a value it takes"
        if problem:
            msg = f"key {self.name}: {problem}"
            raise InvariantViolationError(msg)
        _check_unique(self.settings)

    def takes(self, value: object) -> bool:
        """Whether a value is of the kind declared, one of the choices and within the bounds."""
        if self.kind is SettingKind.TEXT:
            return isinstance(value, str) and (not self.choices or value in self.choices)
        numbers = int if self.kind is SettingKind.INTEGER else int | float
        if isinstance(value, bool) or not isinstance(value, numbers):
            return False
        low = self.minimum is None or value >= self.minimum
        return low and (self.maximum is None or value <= self.maximum)


@dataclass(frozen=True, slots=True)
class FlagSpec:
    """A key that takes ``true`` or ``false``, in an entry of ``read`` or ``write``.

    Parameters
    ----------
    name : Identifier
        The key.
    description : str, optional
        What ``true`` means, in one line.
    title : str, optional
        What a person reads for ``name``; made from it when empty.
    """

    name: Identifier
    description: str = ""
    title: str = ""

    def __post_init__(self) -> None:
        """Check the title."""
        check_title(self.title, f"key {self.name}")


CoSimulationKey = ParameterSpec | SettingSpec
"""A key of a co-simulation: a quantity with its unit, or a text, a choice or a number.

A quantity that ``varies_in`` time is a constant or a table: an expression would need the
fields of the model, which the settings of a type do not see.
"""


@dataclass(frozen=True, slots=True)
class CoSimulationKeys:
    """Every key a type of co-simulation takes besides those of the core.

    Parameters
    ----------
    block : tuple of ParameterSpec or SettingSpec, optional
        Keys beside ``type``, ``study``, ``step`` and ``interfaces``.
    interface : tuple of ParameterSpec or SettingSpec, optional
        Keys of each interface beside ``physics``, ``boundaries``, ``regions``, ``read`` and
        ``write``.
    place : ExchangePlace, optional
        What an interface names; the other one is refused by the type. Boundaries by default.
    writes : bool, optional
        Whether an interface takes ``write``. ``True`` by default.
    read_flags : tuple of FlagSpec, optional
        Keys of an entry of ``read`` beside ``name``, ``unit`` and ``vector``.
    flux_forms : tuple of FlagSpec, optional
        For a type whose entries of ``write`` are ``{field: ...}`` or ``{flux: ...}``: the ways
        to give a boundary flow, of which exactly one is ``true``. Empty (the default): what an
        entry of ``write`` holds is not declared.

    Raises
    ------
    InvariantViolationError
        If a key is declared twice or is one of the core's.
    """

    block: tuple[CoSimulationKey, ...] = ()
    interface: tuple[CoSimulationKey, ...] = ()
    place: ExchangePlace = ExchangePlace.BOUNDARIES
    writes: bool = True
    read_flags: tuple[FlagSpec, ...] = ()
    flux_forms: tuple[FlagSpec, ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "block", tuple(self.block))
        object.__setattr__(self, "interface", tuple(self.interface))
        object.__setattr__(self, "read_flags", tuple(self.read_flags))
        object.__setattr__(self, "flux_forms", tuple(self.flux_forms))
        _check_unique(self.block, ("type", "study", "step", "interfaces"))
        _check_unique(self.interface, ("physics", "boundaries", "regions", "read", "write"))
        _check_unique(self.read_flags, ("name", "unit", "vector"))
        _check_unique(self.flux_forms, ("field", "flux"))


def _check_unique(keys: Iterable[CoSimulationKey | FlagSpec], taken: tuple[str, ...] = ()) -> None:
    counts = Counter((*taken, *(str(key.name) for key in keys)))
    for name, count in counts.items():
        if count > 1:
            msg = f"key {name} of a co-simulation is declared twice"
            raise InvariantViolationError(msg)
