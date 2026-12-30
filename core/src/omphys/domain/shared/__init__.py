"""Shared kernel used by every bounded context.

Holds the domain errors, :class:`Quantity` (value + unit, converted to SI at the
domain boundary, ADR 0005 and ADR 0010), :class:`Dimension` (ADR 0015) and
:class:`Identifier`, and :func:`si_symbol` (SI units by the names of the
derived units, for outputs). Domain events
will join later.
"""

from omphys.domain.shared.dimension import DIMENSIONLESS, Dimension
from omphys.domain.shared.errors import (
    DomainError,
    InvariantViolationError,
    UnitError,
    UnknownEntityError,
)
from omphys.domain.shared.identifiers import MAX_IDENTIFIER_LENGTH, Identifier
from omphys.domain.shared.quantity import (
    ANGULAR_FREQUENCY,
    Quantity,
    angle_power,
    angular_frequency_message,
)
from omphys.domain.shared.suggest import close_names, did_you_mean
from omphys.domain.shared.units import NAMED_SI_UNITS, si_symbol

__all__ = [
    "ANGULAR_FREQUENCY",
    "DIMENSIONLESS",
    "MAX_IDENTIFIER_LENGTH",
    "NAMED_SI_UNITS",
    "Dimension",
    "DomainError",
    "Identifier",
    "InvariantViolationError",
    "Quantity",
    "UnitError",
    "UnknownEntityError",
    "angle_power",
    "angular_frequency_message",
    "close_names",
    "did_you_mean",
    "si_symbol",
]
