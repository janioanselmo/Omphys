"""Immutable nodes of the expression tree, tables, and the :class:`Expression` value (ADR 0015).

Positions (``start``, ``end``) are 0-based character offsets into the text
the node was parsed from, ``end`` excluded; errors show them as 1-based columns.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import Enum
from itertools import pairwise
from typing import Any
from weakref import WeakValueDictionary

from omphys.domain.materials import Extrapolation
from omphys.domain.shared import (
    Dimension,
    Identifier,
    InvariantViolationError,
    Quantity,
    UnitError,
)

COORDINATES = ("x", "y", "z", "r")
"""Every coordinate name an expression may use; the model's ``space`` picks some of them."""

TIME = "t"
"""Name of time in expressions."""

TABLE_TIME = "time"
"""Name of time as the variable of a table, as in ``table: {time: [...], value: [...]}``."""

CONSTANTS = {"pi": 3.141592653589793}
"""Named dimensionless constants."""

DIFF = "diff"
"""Name of the partial derivative, ``diff(<field>, <coordinate>)`` (ADR 0026, item 2)."""

TEST = "test"
"""Name of the test function of a field, ``test(<field>)``, in a weak form (ADR 0026, item 8)."""

VECTOR_FUNCTIONS = ("grad", "dot", "inner")
"""Vector operators (ADR 0026, item 8; ADR 0041): ``grad``, ``dot`` and ``inner``.

Allowed in a weak contribution and wherever the scope allows derivatives."""

NORM = "norm"
"""Euclidean norm of a vector, or absolute value of a scalar (ADR 0041)."""


class Dependence(Enum):
    """What a value may depend on (``ParameterSpec.varies_in``).

    Attributes
    ----------
    SPACE
        A coordinate (``x``, ``y``, ``z`` or ``r``).
    TIME
        Time (``t`` in expressions, ``time`` in tables).
    FIELD
        A field solved by the physics (e.g. ``temperature``); makes the problem nonlinear.
    """

    SPACE = "space"
    TIME = "time"
    FIELD = "field"


def dependence_of(name: str) -> Dependence:
    """Return what a variable name stands for: a coordinate, time or a field."""
    if name in COORDINATES:
        return Dependence.SPACE
    if name in (TIME, TABLE_TIME):
        return Dependence.TIME
    return Dependence.FIELD


class Interpolation(Enum):
    """How a table is evaluated between its points.

    Attributes
    ----------
    LINEAR
        Straight line between neighbouring points.
    PREVIOUS
        Value of the last point at or before the variable (piecewise constant).
    """

    LINEAR = "linear"
    PREVIOUS = "previous"


@dataclass(frozen=True, slots=True)
class Literal:
    """A number, optionally with a unit: ``2``, ``5[K/min]``, ``pi``.

    Parameters
    ----------
    value : float
        Value in SI base units.
    dimension : Dimension
        Its dimension.
    start, end : int
        Position in the text.
    unit : str, optional
        The unit as written in brackets; empty for plain numbers.
    absolute : bool, optional
        Whether it is a lone offset unit (``[degC]``, ``[degF]``), hence an
        absolute temperature (ADR 0010).
    """

    value: float
    dimension: Dimension
    start: int
    end: int
    unit: str = ""
    absolute: bool = False


@dataclass(frozen=True, slots=True)
class Variable:
    """A coordinate, time or a solved field, by name."""

    name: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class ExternalDatum:
    """A datum given by another program during a co-simulation, by name (ADR 0053).

    It varies in space and time, not with a solved field: whatever the other
    program does, the value is fixed while a step is solved. It carries its own
    dimension, since no scope lists it. :meth:`Expression.with_external` puts it in
    place of the variable of that name.

    Parameters
    ----------
    name : str
        Name of the external field.
    dimension : Dimension
        Its declared dimension.
    start, end : int
        Position in the text.
    """

    name: str
    dimension: Dimension
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Unary:
    """``-a`` or ``not a``; ``start`` is the position of the operator."""

    operator: str
    operand: Node
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Binary:
    """``a op b`` for ``+ - * / ^ < <= > >= and or``.

    ``at`` is the position of the operator, where dimension errors point.
    """

    operator: str
    left: Node
    right: Node
    start: int
    end: int
    at: int


@dataclass(frozen=True, slots=True)
class Call:
    """A call of a built-in function, such as ``exp(-t/30[s])``."""

    function: str
    arguments: tuple[Node, ...]
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Derivative:
    """``diff(field, coordinate)``: the partial derivative of a solved field (ADR 0026).

    Parameters
    ----------
    field : str
        The solved field, by name.
    coordinate : str
        The coordinate it is differentiated along (``x``, ``y``, ``z`` or ``r``).
    start, end : int
        Position in the text (the whole call).
    """

    field: str
    coordinate: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class TestFunction:
    """``test(field)``: the test function of a solved field, in a weak form (ADR 0026, item 8).

    It does not read the field: an expression whose only mention of ``u`` is
    ``test(u)`` does not depend on ``u``.

    Parameters
    ----------
    field : str
        The solved field, by name.
    start, end : int
        Position in the text (the whole call).
    """

    __test__ = False  # not a pytest class

    field: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Conditional:
    """``if(condition, if_true, if_false)``."""

    condition: Node
    if_true: Node
    if_false: Node
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Table:
    """A value tabulated in one variable: time, a coordinate or a solved field.

    Parameters
    ----------
    variable : str
        ``time``, a coordinate (``x``, ``y``, ``z``, ``r``) or a field name.
    points : tuple of Quantity
        Values of the variable, strictly increasing, all of one dimension.
    values : tuple of Quantity
        Values at ``points``, all of one dimension.
    interpolation : Interpolation, optional
        Linear (default) or previous (piecewise constant).
    extrapolation : Extrapolation, optional
        Outside the points: hold the end value (default) or refuse.

    Raises
    ------
    InvariantViolationError
        Fewer than two points, different lengths, or points not strictly increasing.
    UnitError
        Points or values of mixed dimensions.
    """

    variable: str
    points: tuple[Quantity, ...]
    values: tuple[Quantity, ...]
    interpolation: Interpolation = Interpolation.LINEAR
    extrapolation: Extrapolation = Extrapolation.CONSTANT

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "points", tuple(self.points))
        object.__setattr__(self, "values", tuple(self.values))
        if len(self.points) < 2:
            msg = f"a table in {self.variable} needs at least two points"
            raise InvariantViolationError(msg)
        if len(self.points) != len(self.values):
            msg = (
                f"a table in {self.variable} has {len(self.points)} points "
                f"but {len(self.values)} values"
            )
            raise InvariantViolationError(msg)
        for what, items in (("points", self.points), ("values", self.values)):
            if len({q.si_unit for q in items}) > 1:
                listed = ", ".join(str(q) for q in items)
                msg = f"the {what} of a table in {self.variable} mix dimensions: {listed}"
                raise UnitError(msg)
        if any(b.si_value <= a.si_value for a, b in pairwise(self.points)):
            msg = f"the points of a table in {self.variable} must be strictly increasing"
            raise InvariantViolationError(msg)

    @property
    def start(self) -> int:
        """Position in the text: tables are not text, so 0."""
        return 0

    @property
    def end(self) -> int:
        """Position in the text: tables are not text, so 0."""
        return 0


Node = (
    Literal
    | Variable
    | ExternalDatum
    | Unary
    | Binary
    | Call
    | Derivative
    | TestFunction
    | Conditional
    | Table
)
"""Any node of an expression tree."""


def children(node: Node) -> tuple[Node, ...]:
    """Direct sub-nodes of a node."""
    if isinstance(node, Unary):
        return (node.operand,)
    if isinstance(node, Binary):
        return (node.left, node.right)
    if isinstance(node, Call):
        return node.arguments
    if isinstance(node, Conditional):
        return (node.condition, node.if_true, node.if_false)
    return ()


def _bound(node: Node, external: Mapping[str, Dimension]) -> Node:
    """Return the tree with the variables named in ``external`` replaced by external data."""
    if isinstance(node, Variable) and node.name in external:
        return ExternalDatum(node.name, external[node.name], node.start, node.end)
    if isinstance(node, Unary):
        return replace(node, operand=_bound(node.operand, external))
    if isinstance(node, Binary):
        return replace(node, left=_bound(node.left, external), right=_bound(node.right, external))
    if isinstance(node, Call):
        return replace(node, arguments=tuple(_bound(a, external) for a in node.arguments))
    if isinstance(node, Conditional):
        return replace(
            node,
            condition=_bound(node.condition, external),
            if_true=_bound(node.if_true, external),
            if_false=_bound(node.if_false, external),
        )
    return node


def walk(node: Node) -> tuple[Node, ...]:
    """Every node of a tree, parents before children, left to right."""
    found: list[Node] = []
    stack = [node]
    while stack:
        current = stack.pop()
        found.append(current)
        stack.extend(reversed(children(current)))
    return tuple(found)


@dataclass(frozen=True, slots=True)
class Reading:
    """What a tree mentions, whatever the scope: the outcome of a single walk over it."""

    variables: tuple[str, ...]
    derivatives: tuple[tuple[str, str], ...]
    tests: tuple[str, ...]
    external: tuple[ExternalDatum, ...]
    vectors: bool
    """Whether it uses one of :data:`VECTOR_FUNCTIONS`."""

    @classmethod
    def of(cls, root: Node) -> Reading:
        """Read a tree."""
        names: set[str] = set()
        derivatives: set[tuple[str, str]] = set()
        tests: set[str] = set()
        external: list[ExternalDatum] = []
        vectors = False
        for node in walk(root):
            if isinstance(node, Variable):
                names.add(node.name)
            elif isinstance(node, Derivative):
                names.add(node.field)
                derivatives.add((node.field, node.coordinate))
            elif isinstance(node, TestFunction):
                tests.add(node.field)
            elif isinstance(node, Table):
                names.add(node.variable)
            elif isinstance(node, ExternalDatum):
                external.append(node)
            elif isinstance(node, Call) and node.function in VECTOR_FUNCTIONS:
                vectors = True
        return cls(
            tuple(sorted(names)),
            tuple(sorted(derivatives)),
            tuple(sorted(tests)),
            tuple(external),
            vectors,
        )


@dataclass(frozen=True, slots=True, weakref_slot=True)
class Expression:
    """A value that may vary in space, time or a solved field (ADR 0015).

    Build it with :meth:`parse` (text such as ``"20[degC] + 5[K/min]*t"``) or
    :meth:`tabulated`. It is checked against units and variables by
    :func:`omphys.domain.expressions.check`.

    The value never changes, so what is learnt from its tree is kept with it, and
    :meth:`parse` returns the same object for a text while something still uses it.

    Parameters
    ----------
    root : Node
        The tree; a :class:`Table` for tabulated values.
    text : str, optional
        The text it was parsed from; empty for tables.
    """

    root: Node
    text: str = ""
    _reading: Reading | None = field(default=None, init=False, repr=False, compare=False)
    _checks: dict[Any, Any] = field(default_factory=dict, init=False, repr=False, compare=False)
    """Results of :func:`~omphys.domain.expressions.check` that passed; only for its use."""

    @classmethod
    def parse(cls, text: str) -> Expression:
        """Parse an expression.

        Raises
        ------
        ExpressionError
            With the column of the problem, if the text is malformed, too
            long, nested too deeply, or uses an unknown function or unit, or a
            name that no field can have (``_x``).
        """
        from omphys.domain.expressions.parser import parse

        found = _PARSED.get(text)
        if found is None:
            found = cls(parse(text), text)
            found._check_names()
            _PARSED[text] = found
        return found

    def _check_names(self) -> None:
        from omphys.domain.expressions.errors import ExpressionError

        for name in self.fields:
            try:
                Identifier(name)
            except InvariantViolationError as error:
                place = re.search(rf"\b{name}\b", self.text)
                start, end = place.span() if place else (None, None)
                raise ExpressionError(str(error), self.text, start, end) from error

    @classmethod
    def tabulated(cls, table: Table) -> Expression:
        """Wrap a table."""
        return cls(table)

    def with_external(self, external: Mapping[str, Dimension]) -> Expression:
        """Return the expression with some names read from another program (ADR 0053).

        Each variable named in ``external`` becomes an :class:`ExternalDatum` of
        that dimension; the text is unchanged. A table is returned as it is.
        """
        return replace(self, root=_bound(self.root, external))

    @property
    def reading(self) -> Reading:
        """What the tree mentions, read once."""
        found = self._reading
        if found is None:
            found = Reading.of(self.root)
            object.__setattr__(self, "_reading", found)
        return found

    @property
    def external(self) -> tuple[ExternalDatum, ...]:
        """The external data used (ADR 0053), in the order of the text."""
        return self.reading.external

    @property
    def table(self) -> Table | None:
        """The table, if this value is one."""
        return self.root if isinstance(self.root, Table) else None

    @property
    def variables(self) -> tuple[str, ...]:
        """Names of the variables used, sorted, without repeats (``pi`` is a constant)."""
        return self.reading.variables

    @property
    def derivatives(self) -> tuple[tuple[str, str], ...]:
        """Every ``diff(field, coordinate)`` used, as sorted (field, coordinate) pairs."""
        return self.reading.derivatives

    @property
    def tests(self) -> tuple[str, ...]:
        """Fields whose test function ``test(field)`` is used, sorted (ADR 0026, item 8)."""
        return self.reading.tests

    @property
    def fields(self) -> tuple[str, ...]:
        """Names of the solved fields used, sorted."""
        return tuple(v for v in self.variables if dependence_of(v) is Dependence.FIELD)

    def depends_on(self) -> frozenset[Dependence]:
        """Return what the value depends on: space, time and/or a field; empty if constant.

        An external datum (ADR 0053) varies in space and time.
        """
        found = {dependence_of(name) for name in self.variables}
        if self.external:
            found |= {Dependence.SPACE, Dependence.TIME}
        return frozenset(found)

    def __str__(self) -> str:
        """Return the text, or a short description of a table."""
        if isinstance(self.root, Table):
            return f"table in {self.root.variable} ({len(self.root.points)} points)"
        return self.text


_PARSED: WeakValueDictionary[str, Expression] = WeakValueDictionary()
"""Expressions in use, by text; an entry goes away with the last reference to its value."""
