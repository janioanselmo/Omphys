"""Named physical parameters and the specifications they must meet."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from omphys.domain.shared import (
    Identifier,
    InvariantViolationError,
    Quantity,
    UnitError,
    UnknownEntityError,
)


@dataclass(frozen=True, slots=True)
class ParameterSpec:
    """What a parameter must look like: name, dimension, presence and bounds.

    Physics modules use it to declare the parameters of boundary conditions,
    sources and the material properties they need.

    Parameters
    ----------
    name : Identifier
        Parameter name (e.g. ``heat_transfer_coefficient``).
    unit : str
        Any unit with the expected dimension (e.g. ``"W/(m**2*K)"``); empty for
        dimensionless parameters.
    required : bool, optional
        Whether the parameter must be given. ``True`` by default.
    minimum, maximum : Quantity or None, optional
        Inclusive bounds, with the dimension of ``unit``.
    description : str, optional
        One line for documentation and error messages.
    needed_by_transient : bool, optional
        For an optional material property (``required=False``): whether every
        material of a physics solved in a transient step must give it (e.g.
        density and heat capacity for heat transfer). ``False`` by default.

    Raises
    ------
    UnitError
        If ``unit`` is unknown or a bound has another dimension.
    InvariantViolationError
        If ``minimum > maximum``, or ``needed_by_transient`` is set on a
        required parameter (it is needed everywhere already).
    """

    name: Identifier
    unit: str
    required: bool = True
    minimum: Quantity | None = None
    maximum: Quantity | None = None
    description: str = ""
    needed_by_transient: bool = False

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if self.required and self.needed_by_transient:
            msg = (
                f"parameter {self.name}: needed_by_transient applies only to optional "
                "parameters (required=False)"
            )
            raise InvariantViolationError(msg)
        Quantity.of(1, self.unit)  # raises UnitError if the unit is unknown
        for bound in (self.minimum, self.maximum):
            if bound is not None:
                bound.require_dimension(self.unit, name=f"bound of {self.name}")
        if (
            self.minimum is not None
            and self.maximum is not None
            and self.minimum.si_value > self.maximum.si_value
        ):
            msg = f"parameter {self.name}: minimum {self.minimum} exceeds maximum {self.maximum}"
            raise InvariantViolationError(msg)

    def check(self, value: Quantity, *, context: str = "") -> None:
        """Check a value against this specification.

        Parameters
        ----------
        value : Quantity
            The value given by the user.
        context : str, optional
            Where the value comes from, prefixed to error messages.

        Raises
        ------
        UnitError
            If the dimension is wrong.
        InvariantViolationError
            If the value is out of bounds.
        """
        where = f"{context}: " if context else ""
        if not value.has_dimension_of(self.unit):
            msg = f"{where}{self.name} must have the dimension of {self.unit!r}, got {value}"
            raise UnitError(msg)
        if self.minimum is not None and value.si_value < self.minimum.si_value:
            msg = (
                f"{where}{self.name} must be at least {self.show(self.minimum)}, "
                f"got {self.show(value)}"
            )
            raise InvariantViolationError(msg)
        if self.maximum is not None and value.si_value > self.maximum.si_value:
            msg = (
                f"{where}{self.name} must be at most {self.show(self.maximum)}, "
                f"got {self.show(value)}"
            )
            raise InvariantViolationError(msg)

    def show(self, value: Quantity) -> str:
        """Format a value in this parameter's unit, e.g. ``"-1 W/(m**2*K)"``."""
        return f"{value.to(self.unit):g} {self.unit}".rstrip()


@dataclass(frozen=True, slots=True)
class Parameters:
    """Immutable set of named parameter values, sorted by name.

    Build it with :meth:`of`. Supports ``len``, iteration over names, ``in``
    and :meth:`get`.

    Parameters
    ----------
    items : tuple of (Identifier, Quantity)
        Unique names.

    Raises
    ------
    InvariantViolationError
        If a name repeats.
    """

    items: tuple[tuple[Identifier, Quantity], ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants and sort by name."""
        names = [name for name, _ in self.items]
        if len(set(names)) != len(names):
            msg = "a parameter is given more than once"
            raise InvariantViolationError(msg)
        object.__setattr__(self, "items", tuple(sorted(self.items, key=lambda kv: kv[0])))

    @classmethod
    def of(cls, values: Mapping[str, Quantity] | Mapping[Identifier, Quantity]) -> Parameters:
        """Create parameters from a mapping of names (``str`` or ``Identifier``) to values."""
        return cls(tuple((Identifier(str(name)), value) for name, value in values.items()))

    @property
    def names(self) -> tuple[Identifier, ...]:
        """Parameter names, sorted."""
        return tuple(name for name, _ in self.items)

    def get(self, name: Identifier | str) -> Quantity:
        """Return the value of a parameter.

        Raises
        ------
        UnknownEntityError
            If there is no such parameter.
        """
        wanted = Identifier(str(name))
        for key, value in self.items:
            if key == wanted:
                return value
        msg = f"no parameter {str(wanted)!r}; given: {_listing(self.names)}"
        raise UnknownEntityError(msg)

    def __contains__(self, name: object) -> bool:
        """Whether a parameter with this name (``str`` or ``Identifier``) is present."""
        return isinstance(name, Identifier | str) and any(str(k) == str(name) for k in self.names)

    def __iter__(self) -> Iterator[Identifier]:
        """Iterate over the names."""
        return iter(self.names)

    def __len__(self) -> int:
        """Return the number of parameters."""
        return len(self.items)


def check_parameters(given: Parameters, specs: tuple[ParameterSpec, ...], *, context: str) -> None:
    """Check a set of values against their specifications.

    Raises
    ------
    InvariantViolationError
        If a required parameter is missing, an unknown one is given or a value
        is out of bounds.
    UnitError
        If a value has the wrong dimension.
    """
    by_name = {spec.name: spec for spec in specs}
    unknown = [name for name in given if name not in by_name]
    if unknown:
        msg = (
            f"{context}: unknown parameters {_listing(tuple(unknown))}; "
            f"accepted: {_listing(tuple(by_name))}"
        )
        raise InvariantViolationError(msg)
    missing = [spec.name for spec in specs if spec.required and spec.name not in given]
    if missing:
        msg = f"{context}: missing parameters {_listing(tuple(missing))}"
        raise InvariantViolationError(msg)
    for name, value in given.items:
        by_name[name].check(value, context=context)


def _listing(names: tuple[Identifier, ...]) -> str:
    return ", ".join(str(name) for name in names) or "(none)"
