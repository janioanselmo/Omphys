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
from collections.abc import Mapping
from dataclasses import dataclass

from omphys.domain.expressions import (
    CONSTANTS,
    COORDINATES,
    DIFF,
    FUNCTIONS,
    TABLE_TIME,
    TIME,
    Expression,
    ExpressionError,
    check,
    constant_value,
)
from omphys.domain.expressions.parser import KEYWORDS, tokenize
from omphys.domain.shared import Dimension, InvariantViolationError, Quantity, si_symbol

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
