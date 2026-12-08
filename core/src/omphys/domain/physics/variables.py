"""Field variables solved by a physics, and their initial values."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from omphys.domain.shared import Identifier, Quantity


class FieldRank(Enum):
    """Tensor rank of a field.

    Attributes
    ----------
    SCALAR
        One value per point (temperature, electric potential).
    VECTOR
        One vector per point (displacement, velocity).
    """

    SCALAR = "scalar"
    VECTOR = "vector"


@dataclass(frozen=True, slots=True)
class FieldVariable:
    """A field a physics solves for.

    Parameters
    ----------
    name : Identifier
        Field name (e.g. ``temperature``), also used in outputs.
    unit : str
        Any unit with the field's dimension (e.g. ``"K"``).
    rank : FieldRank, optional
        Scalar (default) or vector.
    description : str, optional
        One line.

    Raises
    ------
    UnitError
        If ``unit`` is unknown.
    """

    name: Identifier
    unit: str
    rank: FieldRank = FieldRank.SCALAR
    description: str = ""

    def __post_init__(self) -> None:
        """Validate the invariants."""
        Quantity.of(1, self.unit)  # raises UnitError if the unit is unknown

    @property
    def si_unit(self) -> str:
        """SI base unit of the field."""
        return Quantity.of(1, self.unit, difference=True).si_unit


@dataclass(frozen=True, slots=True)
class InitialCondition:
    """Uniform initial value of a field, for transient studies.

    Parameters
    ----------
    variable : Identifier
        Name of the field.
    value : Quantity
        Initial value; a temperature in °C is absolute here (37 °C → 310.15 K).
    """

    variable: Identifier
    value: Quantity
