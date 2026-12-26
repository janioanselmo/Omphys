"""Read a value with its unit from a document."""

from __future__ import annotations

from omphys.application.dto.schema import QuantityText
from omphys.application.ports.documents import Location, dotted
from omphys.application.ports.simulation import SimulationError
from omphys.domain.shared import DomainError, Quantity, UnitError


def quantity(value: QuantityText) -> Quantity:
    """Read a value written in a document: text with a unit, or a bare number.

    Raises
    ------
    UnitError
        If the value is neither.
    """
    if isinstance(value, str):
        return Quantity.parse(value)
    if isinstance(value, int | float) and not isinstance(value, bool):
        return Quantity.dimensionless(value)
    msg = f"expected a value with a unit, such as '5 mm', got {value!r}"
    raise UnitError(msg)


def meters(value: str | float, where: Location | str) -> float:
    """Read a length, in m.

    Parameters
    ----------
    value : str or float
        The length, with its unit.
    where : Location or str
        Location of the value in the model file, or its name when it does not
        come from one (an argument of ``omphys cad``).

    Raises
    ------
    SimulationError
        If it is not a length.
    """
    name, location = (where, ()) if isinstance(where, str) else (dotted(where), where)
    try:
        return quantity(value).require_dimension("m", name=name).si_value
    except DomainError as error:
        raise SimulationError(str(error), location) from error
