"""Model parameters: named constant quantities, referred to across the model file (ADR 0031).

A model declares ``parameters: {k: 14.9 W/(m*K), L: 10 cm}``. A value of the
file refers to them as ``$k`` (the parameter alone) or ``$(L/10)`` (a constant
expression of parameters, in the language of ADR 0015); an expression
(``{expression: "..."}``) uses them by their bare names. A parameter may be
defined from earlier ones (``A: $(L^2)``).

This module holds the rules on the names and the text substitution; the walk
over the document lives in the application layer.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass

from omphys.domain.expressions import (
    CONSTANTS,
    COORDINATES,
    DIFF,
    FUNCTIONS,
    TABLE_TIME,
    TIME,
    Binary,
    Call,
    Conditional,
    Expression,
    ExpressionError,
    Literal,
    Node,
    Table,
    Unary,
    Variable,
    check,
    constant_value,
)
from omphys.domain.expressions.parser import KEYWORDS, tokenize
from omphys.domain.shared import (
    Dimension,
    InvariantViolationError,
    Quantity,
    angle_power,
    si_symbol,
)

PARAMETER_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
"""A parameter name: a name of the expression language."""

MAX_PARAMETER_NAME_LENGTH = 64

RESERVED_NAMES = frozenset(
    (*COORDINATES, TIME, TABLE_TIME, *CONSTANTS, *FUNCTIONS, DIFF, *KEYWORDS)
)
"""Names an expression already gives a meaning to; no parameter may take them."""

REFERENCE = re.compile(r"^\s*\$(?:(?P<name>[A-Za-z_][A-Za-z0-9_]*)|\((?P<expression>.*)\))\s*$")
"""``$name`` or ``$(expression)``, the whole of a value."""


def check_parameter_name(name: str) -> str:
    """Return ``name`` if it can name a parameter; raise otherwise.

    Raises
    ------
    InvariantViolationError
        If the name is malformed, too long or taken by the expression
        language (coordinates, ``t``, ``pi``, function names, ``and``...).
    """
    if len(name) > MAX_PARAMETER_NAME_LENGTH:
        msg = f"parameter name {name!r} is longer than {MAX_PARAMETER_NAME_LENGTH} characters"
        raise InvariantViolationError(msg)
    if not PARAMETER_NAME.match(name):
        msg = (
            f"invalid parameter name {name!r}: start with a letter or '_' and use only "
            "letters, digits and '_'"
        )
        raise InvariantViolationError(msg)
    if name in RESERVED_NAMES:
        msg = (
            f"{name!r} cannot name a parameter: the expression language uses it "
            "(coordinates, t, time, pi, functions and and/or/not)"
        )
        raise InvariantViolationError(msg)
    return name


@dataclass(frozen=True, slots=True)
class ModelParameter:
    """A named constant of the model.

    Parameters
    ----------
    name : str
        See :func:`check_parameter_name`.
    value : Quantity
        Its value, in SI.

    Raises
    ------
    InvariantViolationError
        If the name is not valid.
    """

    name: str
    value: Quantity

    def __post_init__(self) -> None:
        """Validate the name."""
        check_parameter_name(self.name)


def literal(value: Quantity) -> str:
    """Return an expression literal for ``value``, e.g. ``(0.1[m])`` or ``(3.0)``.

    The value is written in SI with its full precision (``repr``), so the
    expression reads back the same number.
    """
    number = repr(value.si_value)
    if value.is_dimensionless:
        return f"({number})"
    return f"({number}[{si_symbol(value.si_unit)}])"


def quantity_text(value: Quantity) -> str | int | float:
    """Return how a parameter is written into a value of the model file.

    A dimensionless value becomes a number (an ``int`` when it is a whole
    number, for counts such as ``points`` or ``modes``); any other the text
    ``"<SI value> <SI unit>"``, which :meth:`Quantity.parse` reads back exactly.
    An angle keeps its unit (``"0.5 rad"``), which has no named SI symbol.
    """
    if value.is_dimensionless:
        v = value.si_value
        return int(v) if v.is_integer() and abs(v) < 2**53 else v
    return f"{value.si_value!r} {si_symbol(value.si_unit) or value.si_unit}"


def substitute(text: str, values: Mapping[str, Quantity]) -> str:
    """Replace every parameter name in an expression by its value as a literal.

    Only bare names that are parameters change; units in brackets, functions,
    coordinates, ``t`` and field names stay. The result has the same tokens
    otherwise, so it parses to the same tree with the values folded in.

    Raises
    ------
    ExpressionError
        If the text cannot be split into tokens.
    """
    pieces: list[str] = []
    position = 0
    for token in tokenize(text):
        if token.kind == "name" and token.text in values:
            pieces.append(text[position : token.start])
            pieces.append(literal(values[token.text]))
            position = token.end
    pieces.append(text[position:])
    return "".join(pieces)


def evaluate(text: str, values: Mapping[str, Quantity]) -> Quantity:
    """Value of a constant expression of parameters, as in ``$(L/10)``.

    Parameters
    ----------
    text : str
        The expression between the parentheses.
    values : mapping of str to Quantity
        The parameters it may use.

    Returns
    -------
    Quantity
        The value, in SI.

    Raises
    ------
    ExpressionError
        If it uses a name that is not a parameter (coordinates, ``t`` and
        fields included: the value must be a constant), is malformed, or its
        units do not agree.
    """
    for token in tokenize(text):
        if token.kind != "name" or token.text in values or token.text in RESERVED_NAMES:
            if token.kind == "name" and token.text in (*COORDINATES, TIME, TABLE_TIME):
                msg = (
                    f"{token.text!r} cannot be used here: a $(...) value is a constant, "
                    "made of parameters, numbers and units"
                )
                raise ExpressionError(msg, text, token.start, token.end)
            continue
        known = ", ".join(values) or "none"
        msg = f"unknown parameter {token.text!r}; parameters: {known}"
        raise ExpressionError(msg, text, token.start, token.end)
    expression = Expression.parse(substitute(text, values))
    dimension = check(expression).dimension
    value = constant_value(expression)
    if value is None or not math.isfinite(value):
        msg = "the value is not a finite constant"
        raise ExpressionError(msg, text)
    return _quantity(value, dimension)


def _quantity(value: float, dimension: Dimension) -> Quantity:
    """Return a quantity of SI ``value`` and ``dimension``."""
    if dimension.is_dimensionless:
        return Quantity.dimensionless(value)
    return Quantity.of(value, dimension.base_units())


def angle_of(text: str, values: Mapping[str, Quantity], angles: Mapping[str, float]) -> float:
    """Return the power of the angle in a constant expression: 1 for ``2*w``, ``w`` in rad/s.

    The value itself has none: an angle has no dimension, so ``w*r`` is a speed, and ``2*w``
    passes for a frequency in Hz, 2 pi too high. Zero where the expression uses 2 pi or pi, as
    ``w/(2*pi)`` and ``w/6.2832`` do: it converts the angle.

    Parameters
    ----------
    text : str
        The expression between the parentheses, one that :func:`evaluate` takes.
    values : mapping of str to Quantity
        The parameters.
    angles : mapping of str to float
        The power of the angle in each of them.
    """
    root = Expression.parse(text).root
    if isinstance(root, Table):
        return 0.0
    if any(_turns(value) for value in _numbers(root, values)):
        return 0.0
    return _angle(root, values, angles)


def _turns(value: float) -> bool:
    """Whether a number is pi or 2 pi, or one over them, as anybody would round it."""
    return any(
        math.isclose(abs(value), known, rel_tol=5e-3)
        for known in (math.pi, 2 * math.pi, 1 / math.pi, 1 / (2 * math.pi))
    )


def _numbers(node: Node, values: Mapping[str, Quantity]) -> Iterator[float]:
    """Give the values without unit of an expression."""
    if isinstance(node, Literal) and not node.unit:
        yield node.value
    elif isinstance(node, Variable) and node.name in values:
        if values[node.name].is_dimensionless:
            yield values[node.name].si_value
    else:
        for part in _parts(node):
            yield from _numbers(part, values)


def _parts(node: Node) -> tuple[Node, ...]:
    if isinstance(node, Unary):
        return (node.operand,)
    if isinstance(node, Binary):
        return node.left, node.right
    if isinstance(node, Call):
        return node.arguments
    if isinstance(node, Conditional):
        return node.condition, node.if_true, node.if_false
    return ()


def _angle(node: Node, values: Mapping[str, Quantity], angles: Mapping[str, float]) -> float:
    if isinstance(node, Literal):
        return angle_power(node.unit) if node.unit else 0.0
    if isinstance(node, Variable):
        return angles.get(node.name, 0.0)
    if isinstance(node, Conditional):
        return _either(_angle(part, values, angles) for part in (node.if_true, node.if_false))
    parts = [_angle(part, values, angles) for part in _parts(node)]
    if isinstance(node, Unary):
        return parts[0]
    if isinstance(node, Binary):
        left, right = parts
        if node.operator in ("*", "/"):
            return left + right if node.operator == "*" else left - right
        if node.operator == "^":
            power = _number(node.right, values)
            return left * power if power is not None else 0.0
        return _either(parts)
    if isinstance(node, Call):
        if node.function == "sqrt":
            return parts[0] / 2
        return _either(parts) if node.function in ("abs", "min", "max") else 0.0
    return 0.0


def _number(node: Node, values: Mapping[str, Quantity]) -> float | None:
    """Return the value of an exponent that is a number or a parameter, with its sign."""
    if isinstance(node, Unary):
        value = _number(node.operand, values)
        return -value if value is not None else None
    if isinstance(node, Variable):
        return values[node.name].si_value if node.name in values else None
    return node.value if isinstance(node, Literal) else None


def _either(powers: Iterable[float]) -> float:
    """Return the power of the terms of a sum: that of the first that has an angle."""
    return next((power for power in powers if power), 0.0)
