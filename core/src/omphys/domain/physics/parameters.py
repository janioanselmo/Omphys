"""Named physical parameters and the specifications they must meet.

A parameter value is a constant :class:`Quantity` or, where the parameter
allows it (:attr:`ParameterSpec.varies_in`), an :class:`Expression`: a
formula or a table that varies in space, time or a solved field (ADR 0015).
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field

from omphys.domain.expressions import (
    Dependence,
    Expression,
    ExpressionError,
    Scope,
    Variable,
    check,
    dependence_of,
)
from omphys.domain.expressions.nodes import walk
from omphys.domain.shared import (
    Identifier,
    InvariantViolationError,
    Quantity,
    UnitError,
    UnknownEntityError,
)

ParameterValue = Quantity | Expression
"""A constant, or a value that varies (expression or table)."""

DEPENDENCE_ORDER = (Dependence.SPACE, Dependence.TIME, Dependence.FIELD)


def dependence_listing(dependences: frozenset[Dependence]) -> str:
    """``"space, time"``, in a fixed order; ``"nothing"`` when empty."""
    return ", ".join(d.value for d in DEPENDENCE_ORDER if d in dependences) or "nothing"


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
    varies_in : frozenset of Dependence, optional
        What the value may depend on when given as an expression or a table
        (ADR 0015). Empty by default: only constants are accepted.
    exclusive_minimum : bool, optional
        Whether ``minimum`` itself is refused (the value must be greater than
        it, e.g. a contact resistance > 0). ``False`` by default: inclusive.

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
    varies_in: frozenset[Dependence] = field(default_factory=frozenset)
    exclusive_minimum: bool = False

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "varies_in", frozenset(self.varies_in))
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

    def check(
        self, value: ParameterValue, *, context: str = "", scope: Scope | None = None
    ) -> None:
        """Check a value against this specification.

        Constants and table values are checked against the bounds; expressions
        are not (ADR 0015, answer 5).

        Parameters
        ----------
        value : Quantity or Expression
            The value given by the user.
        context : str, optional
            Where the value comes from, prefixed to error messages.
        scope : Scope, optional
            Variables an expression may use; every coordinate and no field
            by default.

        Raises
        ------
        UnitError
            If the dimension is wrong.
        InvariantViolationError
            If the value is out of bounds.
        ExpressionError
            If an expression is not allowed here, uses unknown variables,
            has inconsistent units or depends on something outside
            :attr:`varies_in` (with the column, when there is one).
        """
        where = f"{context}: " if context else ""
        if isinstance(value, Expression):
            self._check_expression(value, where, scope)
            return
        if not value.has_dimension_of(self.unit):
            msg = f"{where}{self.name} must have the dimension of {self.unit!r}, got {value}"
            raise UnitError(msg)
        if self.minimum is not None and (
            value.si_value < self.minimum.si_value
            or (self.exclusive_minimum and value.si_value == self.minimum.si_value)
        ):
            bound = "greater than" if self.exclusive_minimum else "at least"
            msg = (
                f"{where}{self.name} must be {bound} {self.show(self.minimum)}, "
                f"got {self.show(value)}"
            )
            raise InvariantViolationError(msg)
        if self.maximum is not None and value.si_value > self.maximum.si_value:
            msg = (
                f"{where}{self.name} must be at most {self.show(self.maximum)}, "
                f"got {self.show(value)}"
            )
            raise InvariantViolationError(msg)

    def _check_expression(self, value: Expression, where: str, scope: Scope | None) -> None:
        if not self.varies_in:
            msg = (
                f"{where}{self.name} must be a constant value with a unit, such as "
                f"'1 {self.unit}'; it does not take expressions or tables"
            )
            raise ExpressionError(msg)
        checked = check(value, scope)
        expected = Quantity.of(1, self.unit, difference=True).dimension
        if checked.dimension != expected:
            got = "its values have" if value.table else "the expression gives"
            msg = (
                f"{self.name} must have the dimension of {self.unit!r} ({expected}), "
                f"{got} {checked.dimension}"
            )
            raise ExpressionError(msg, value.text, 0, len(value.text))
        extra = checked.depends_on - self.varies_in
        if extra:
            allowed = dependence_listing(self.varies_in)
            first = next(d for d in DEPENDENCE_ORDER if d in extra)
            msg = f"{self.name} cannot vary in {first.value}; it may vary in: {allowed}"
            node = next(
                (
                    n
                    for n in walk(value.root)
                    if isinstance(n, Variable) and dependence_of(n.name) is first
                ),
                None,
            )
            if node is None:
                raise ExpressionError(where + msg)
            raise ExpressionError(msg, value.text, node.start, node.end)
        if value.table is not None:
            for item in value.table.values:
                self.check(item, context=where.removesuffix(": "))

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
    items : tuple of (Identifier, Quantity or Expression)
        Unique names.

    Raises
    ------
    InvariantViolationError
        If a name repeats.
    """

    items: tuple[tuple[Identifier, ParameterValue], ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants and sort by name."""
        names = [name for name, _ in self.items]
        if len(set(names)) != len(names):
            msg = "a parameter is given more than once"
            raise InvariantViolationError(msg)
        object.__setattr__(self, "items", tuple(sorted(self.items, key=lambda kv: kv[0])))

    @classmethod
    def of(
        cls, values: Mapping[str, ParameterValue] | Mapping[Identifier, ParameterValue]
    ) -> Parameters:
        """Create parameters from a mapping of names (``str`` or ``Identifier``) to values."""
        return cls(tuple((Identifier(str(name)), value) for name, value in values.items()))

    @property
    def names(self) -> tuple[Identifier, ...]:
        """Parameter names, sorted."""
        return tuple(name for name, _ in self.items)

    def get(self, name: Identifier | str) -> Quantity:
        """Return the constant value of a parameter.

        Formulations that do not handle varying values call this one, so that
        an expression or a table reaching them fails with a clear message.

        Raises
        ------
        UnknownEntityError
            If there is no such parameter.
        InvariantViolationError
            If the value is an expression or a table; use :meth:`value`.
        """
        value = self.value(name)
        if isinstance(value, Expression):
            msg = f"parameter {name} is not constant ({value}); this code needs a constant value"
            raise InvariantViolationError(msg)
        return value

    def value(self, name: Identifier | str) -> ParameterValue:
        """Return the value of a parameter: a constant, or an expression or table.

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

    @property
    def varying(self) -> tuple[tuple[Identifier, Expression], ...]:
        """Parameters given as expressions or tables, sorted by name."""
        return tuple((k, v) for k, v in self.items if isinstance(v, Expression))

    def __contains__(self, name: object) -> bool:
        """Whether a parameter with this name (``str`` or ``Identifier``) is present."""
        return isinstance(name, Identifier | str) and any(str(k) == str(name) for k in self.names)

    def __iter__(self) -> Iterator[Identifier]:
        """Iterate over the names."""
        return iter(self.names)

    def __len__(self) -> int:
        """Return the number of parameters."""
        return len(self.items)


def check_parameters(
    given: Parameters,
    specs: tuple[ParameterSpec, ...],
    *,
    context: str,
    scope: Scope | None = None,
) -> None:
    """Check a set of values against their specifications.

    ``scope`` gives the variables expressions may use (see :meth:`ParameterSpec.check`).

    Raises
    ------
    InvariantViolationError
        If a required parameter is missing, an unknown one is given or a value
        is out of bounds.
    UnitError
        If a value has the wrong dimension.
    ExpressionError
        If an expression or table is not acceptable.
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
        by_name[name].check(value, context=context, scope=scope)


def _listing(names: tuple[Identifier, ...]) -> str:
    return ", ".join(str(name) for name in names) or "(none)"
