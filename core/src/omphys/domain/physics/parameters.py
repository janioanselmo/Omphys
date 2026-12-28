"""Named physical parameters and the specifications they must meet.

A parameter value is a constant :class:`Quantity` or, where the parameter
allows it (:attr:`ParameterSpec.varies_in`), an :class:`Expression`: a
formula or a table that varies in space, time or a solved field (ADR 0015).
A parameter of kind :attr:`ParameterKind.IDENTIFIER` takes a name instead
(an :class:`Identifier`, such as the enclosure of a radiating surface,
ADR 0022).
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from enum import Enum

from omphys.domain.expressions import (
    Dependence,
    Derivative,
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
    close_names,
    did_you_mean,
)
from omphys.domain.shared.quantity import unit_dimension
from omphys.domain.shared.titles import check_title

ParameterValue = Quantity | Expression
"""A constant, or a value that varies (expression or table)."""

ParameterInput = Quantity | Expression | Identifier
"""Anything a parameter may be given: a value, or a name for identifier parameters."""


class ParameterKind(Enum):
    """What a parameter takes (ADR 0022, answer 3).

    Attributes
    ----------
    QUANTITY
        A physical value: a constant with a unit or, where allowed, an
        expression or a table.
    IDENTIFIER
        A name (letters, digits, ``_``, ``-``, ``.``), e.g. the enclosure a
        radiating surface belongs to. Not a quantity: no unit, no bounds.
    """

    QUANTITY = "quantity"
    IDENTIFIER = "identifier"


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
    kind : ParameterKind, optional
        A quantity (default) or an identifier (a name, ADR 0022). An
        identifier parameter has an empty ``unit``, no bounds, no
        ``varies_in`` and is not a material property.
    default : Quantity or None, optional
        Value used when an optional parameter (``required=False``) is left
        out; it must meet the specification. Read by physics-level parameters
        (:meth:`PhysicsSetup.parameter
        <omphys.domain.physics.PhysicsSetup.parameter>`, ADR 0027 section 2);
        ``None`` by default (no value: the formulation decides).
    tests : tuple of str, optional
        Fields whose test function ``test(field)`` an expression of this
        parameter may use: the parameter is a weak contribution, which must be
        linear in it (ADR 0026, item 8). Empty by default.
    derivatives : tuple of str, optional
        Fields whose derivatives (``diff``, ``grad``) an expression of this
        parameter may use, besides those of the scope it is checked in (ADR
        0026). Empty by default.
    tensor : bool, optional
        For a material property: whether it may be anisotropic, a symmetric
        tensor given in full or by principal values and local axes (RF-08,
        ADR 0048). The bounds then apply to its eigenvalues (or to each
        principal value). ``False`` by default: a tensor is refused.
    zero_needs_storage : str, optional
        For a value whose ``minimum`` is an inclusive zero that makes sense only with the
        storage term of the field, and in every region alike (no diffusion): what to do
        instead, for the message with which the model refuses it elsewhere. Empty by
        default: zero is accepted wherever the bounds accept it.
    title : str, optional
        What a person reads for ``name``; made from it when empty.

    Raises
    ------
    UnitError
        If ``unit`` is unknown or a bound has another dimension.
    InvariantViolationError
        If ``minimum > maximum``, ``needed_by_transient`` is set on a
        required parameter (it is needed everywhere already), or an
        identifier parameter has a unit, bounds or ``varies_in``, or a
        ``default`` is given to a required or identifier parameter or does not
        meet the specification.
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
    kind: ParameterKind = ParameterKind.QUANTITY
    default: Quantity | None = None
    tests: tuple[str, ...] = ()
    derivatives: tuple[str, ...] = ()
    tensor: bool = False
    zero_needs_storage: str = ""
    title: str = ""

    def __post_init__(self) -> None:
        """Validate the invariants."""
        check_title(self.title, f"parameter {self.name}")
        object.__setattr__(self, "varies_in", frozenset(self.varies_in))
        object.__setattr__(self, "tests", tuple(self.tests))
        object.__setattr__(self, "derivatives", tuple(self.derivatives))
        if self.kind is ParameterKind.IDENTIFIER:
            extras = [
                what
                for what, given in (
                    ("unit", bool(self.unit)),
                    ("minimum", self.minimum is not None),
                    ("maximum", self.maximum is not None),
                    ("varies_in", bool(self.varies_in)),
                    ("needed_by_transient", self.needed_by_transient),
                    ("default", self.default is not None),
                    ("tensor", self.tensor),
                )
                if given
            ]
            if extras:
                msg = f"identifier parameter {self.name} takes no {', '.join(extras)}"
                raise InvariantViolationError(msg)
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
        if self.default is not None:
            if self.required:
                msg = f"parameter {self.name}: only an optional parameter takes a default"
                raise InvariantViolationError(msg)
            self.check(self.default, context="default")

    @property
    def is_identifier(self) -> bool:
        """Whether the parameter takes a name rather than a value."""
        return self.kind is ParameterKind.IDENTIFIER

    def check(
        self, value: ParameterInput, *, context: str = "", scope: Scope | None = None
    ) -> None:
        """Check a value against this specification.

        Constants and table values are checked against the bounds; expressions
        are not (ADR 0015, answer 5). An identifier parameter takes only an
        :class:`Identifier`, and a quantity parameter never takes one.

        Parameters
        ----------
        value : Quantity, Expression or Identifier
            The value given by the user.
        context : str, optional
            Where the value comes from, prefixed to error messages.
        scope : Scope, optional
            Variables an expression may use; every coordinate and no field
            by default.

        Raises
        ------
        UnitError
            If the dimension is wrong, or a name is given for a quantity.
        InvariantViolationError
            If the value is out of bounds, or an identifier parameter is given
            a value.
        ExpressionError
            If an expression is not allowed here, uses unknown variables,
            has inconsistent units or depends on something outside
            :attr:`varies_in` (with the column, when there is one).
        """
        where = f"{context}: " if context else ""
        if self.is_identifier:
            if not isinstance(value, Identifier):
                msg = f"{where}{self.name} must be a name, such as 'main', got {value}"
                raise InvariantViolationError(msg)
            return
        if isinstance(value, Identifier):
            msg = f"{where}{self.name} must be a value with a unit, got the name {value}"
            raise UnitError(msg)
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

    def scope_for(self, scope: Scope | None = None) -> Scope:
        """Return the scope an expression of this parameter is checked in.

        ``scope`` (every coordinate and no field by default) with the test
        functions and derivatives this parameter allows (:attr:`tests`,
        :attr:`derivatives`).
        """
        base = scope or Scope()
        if not self.tests and not self.derivatives:
            return base
        derivatives = (
            *base.derivatives,
            *(d for d in self.derivatives if d not in base.derivatives),
        )
        return replace(base, derivatives=derivatives, tests=self.tests)

    def _check_expression(self, value: Expression, where: str, scope: Scope | None) -> None:
        if not self.varies_in:
            msg = (
                f"{where}{self.name} must be a constant value with a unit, such as "
                f"'1 {self.unit}'; it does not take expressions or tables"
            )
            raise ExpressionError(msg)
        checked = check(value, self.scope_for(scope))
        expected = unit_dimension(self.unit)
        if checked.dimension != expected:
            got = "its values have" if value.table else "the expression gives"
            msg = (
                f"{self.name} must have the dimension of {self.unit!r}, {got} {checked.dimension}"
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
                    if (isinstance(n, Variable) and dependence_of(n.name) is first)
                    or (isinstance(n, Derivative) and first is Dependence.FIELD)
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
    and :meth:`get`. Values (constants, expressions, tables) are in
    :attr:`items`; names given to identifier parameters (ADR 0022) are kept
    apart in :attr:`labels`, so code that reads values never meets one.

    Parameters
    ----------
    items : tuple of (Identifier, Quantity or Expression)
        Unique names.
    labels : tuple of (Identifier, Identifier), optional
        Identifier parameters and the names they were given.

    Raises
    ------
    InvariantViolationError
        If a name repeats (also between ``items`` and ``labels``).
    """

    items: tuple[tuple[Identifier, ParameterValue], ...] = ()
    labels: tuple[tuple[Identifier, Identifier], ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants and sort by name."""
        names = [name for name, _ in self.items] + [name for name, _ in self.labels]
        if len(set(names)) != len(names):
            msg = "a parameter is given more than once"
            raise InvariantViolationError(msg)
        object.__setattr__(self, "items", tuple(sorted(self.items, key=lambda kv: kv[0])))
        object.__setattr__(self, "labels", tuple(sorted(self.labels, key=lambda kv: kv[0])))

    @classmethod
    def of(
        cls, values: Mapping[str, ParameterInput] | Mapping[Identifier, ParameterInput]
    ) -> Parameters:
        """Create parameters from a mapping of names (``str`` or ``Identifier``) to values.

        An :class:`Identifier` value goes to :attr:`labels`; anything else to :attr:`items`.
        """
        items: list[tuple[Identifier, ParameterValue]] = []
        labels: list[tuple[Identifier, Identifier]] = []
        for name, value in values.items():
            key = Identifier(str(name))
            if isinstance(value, Identifier):
                labels.append((key, value))
            else:
                items.append((key, value))
        return cls(tuple(items), tuple(labels))

    @property
    def names(self) -> tuple[Identifier, ...]:
        """Parameter names, sorted (values and identifiers together)."""
        return tuple(name for name, _ in self.given)

    @property
    def given(self) -> tuple[tuple[Identifier, ParameterInput], ...]:
        """Every parameter and what it was given, values and identifiers, sorted by name."""
        pairs: list[tuple[Identifier, ParameterInput]] = [*self.items, *self.labels]
        return tuple(sorted(pairs, key=lambda kv: kv[0]))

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
        InvariantViolationError
            If the parameter is an identifier; use :meth:`identifier`.
        """
        wanted = Identifier(str(name))
        for key, value in self.items:
            if key == wanted:
                return value
        if any(key == wanted for key, _ in self.labels):
            msg = f"parameter {wanted} is a name, not a value; read it with identifier()"
            raise InvariantViolationError(msg)
        msg = f"no parameter {str(wanted)!r}; given: {_listing(self.names)}"
        raise UnknownEntityError(msg)

    def identifier(self, name: Identifier | str) -> Identifier:
        """Return the name given to an identifier parameter (ADR 0022).

        Raises
        ------
        UnknownEntityError
            If there is no such parameter.
        InvariantViolationError
            If the parameter holds a value; use :meth:`value`.
        """
        wanted = Identifier(str(name))
        for key, label in self.labels:
            if key == wanted:
                return label
        if any(key == wanted for key, _ in self.items):
            msg = f"parameter {wanted} is a value, not a name; read it with value()"
            raise InvariantViolationError(msg)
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
        return len(self.items) + len(self.labels)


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
            f"accepted: {_listing(tuple(by_name))}{_hints(unknown, tuple(by_name))}"
        )
        raise InvariantViolationError(msg)
    missing = [spec.name for spec in specs if spec.required and spec.name not in given]
    if missing:
        msg = f"{context}: missing parameters {_listing(tuple(missing))}"
        raise InvariantViolationError(msg)
    for name, value in given.given:
        by_name[name].check(value, context=context, scope=scope)


def _hints(unknown: list[Identifier], valid: tuple[Identifier, ...]) -> str:
    """``; did you mean ...?`` for misspelt names (RNF-11), naming each one when several."""
    if len(unknown) == 1:
        hint = did_you_mean(unknown[0], valid)
        return f"; {hint}" if hint else ""
    pairs = [(name, close_names(name, valid)) for name in unknown]
    named = [f"{', '.join(found)} for {name}" for name, found in pairs if found]
    return f"; did you mean {'; '.join(named)}?" if named else ""


def _listing(names: tuple[Identifier, ...]) -> str:
    return ", ".join(str(name) for name in names) or "(none)"
