"""Field variables solved by a physics, and their initial values."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from omphys.domain.expressions import Dependence, Expression
from omphys.domain.shared import (
    Dimension,
    Identifier,
    InvariantViolationError,
    Quantity,
    si_symbol,
)

TIME_ORDERS = (1, 2)
"""Orders of the highest time derivative a field may have (ADR 0028)."""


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
    initial_varies_in : frozenset of Dependence, optional
        What an initial value given as an expression or a table may depend on
        (ADR 0015); empty by default: only constants.
    time_order : int, optional
        Order of the highest time derivative of the field in its equation
        (ADR 0028): 1 (the default) for a diffusion-type field such as a
        temperature, whose ``mass`` form multiplies ``du/dt`` and whose
        eigenvalue steps give decay rates in 1/s; 2 for an inertial field such
        as a displacement, whose ``mass`` form multiplies ``d2u/dt2`` and whose
        eigenfrequency steps give natural frequencies in Hz.

    Raises
    ------
    UnitError
        If ``unit`` is unknown.
    InvariantViolationError
        If ``time_order`` is not 1 or 2.
    """

    name: Identifier
    unit: str
    rank: FieldRank = FieldRank.SCALAR
    description: str = ""
    initial_varies_in: frozenset[Dependence] = field(default_factory=frozenset)
    time_order: int = 1

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "initial_varies_in", frozenset(self.initial_varies_in))
        Quantity.of(1, self.unit)  # raises UnitError if the unit is unknown
        if type(self.time_order) is not int or self.time_order not in TIME_ORDERS:
            msg = f"field {self.name}: time_order must be 1 or 2, got {self.time_order!r}"
            raise InvariantViolationError(msg)

    @property
    def si_unit(self) -> str:
        """SI base unit of the field (``"kg*m**2/A/s**3"``), the form the code compares."""
        return Quantity.of(1, self.unit, difference=True).si_unit

    @property
    def si_symbol(self) -> str:
        """SI unit of the field by the name of the derived unit (``"V"``), for outputs.

        See :func:`~omphys.domain.shared.units.si_symbol`; the values stay in SI.
        """
        return si_symbol(self.unit)

    @property
    def dimension(self) -> Dimension:
        """Dimension of the field."""
        return Quantity.of(1, self.unit, difference=True).dimension


@dataclass(frozen=True, slots=True)
class InitialCondition:
    """Initial value of a field, for transient studies.

    Parameters
    ----------
    variable : Identifier
        Name of the field.
    value : Quantity or Expression
        Initial value; a temperature in °C is absolute here (37 °C → 310.15 K).
        An expression or a table is accepted where the field's
        ``initial_varies_in`` allows it (ADR 0015).
    """

    variable: Identifier
    value: Quantity | Expression
