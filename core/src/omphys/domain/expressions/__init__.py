"""Expressions context: values that vary in space, time or a solved field (ADR 0015).

A parameter value is either a constant :class:`~omphys.domain.shared.Quantity`
or an :class:`Expression`: text in a small language (``"20[degC] +
5[K/min]*t"``), parsed here by a hand-written parser into immutable nodes, or
a :class:`Table` in one variable. :func:`check` infers the dimension of an
expression, its dependences (space, time, field) and its warnings; errors
carry the column in the text. The translation to UFL lives in the
infrastructure.
"""

from omphys.domain.expressions.checker import Checked, Scope, check, constant_value
from omphys.domain.expressions.errors import ExpressionError, ExpressionWarning, excerpt
from omphys.domain.expressions.nodes import (
    CONSTANTS,
    COORDINATES,
    DIFF,
    TABLE_TIME,
    TEST,
    TIME,
    VECTOR_FUNCTIONS,
    Binary,
    Call,
    Conditional,
    Dependence,
    Derivative,
    Expression,
    ExternalDatum,
    Interpolation,
    Literal,
    Node,
    Table,
    TestFunction,
    Unary,
    Variable,
    dependence_of,
)
from omphys.domain.expressions.parser import (
    CHAIN_LIMIT,
    FUNCTIONS,
    MAX_DEPTH,
    MAX_LENGTH,
    MAX_NESTING,
    parse,
)
from omphys.domain.expressions.shapes import fields_in_effect, is_zero, vector_use

__all__ = [
    "CHAIN_LIMIT",
    "CONSTANTS",
    "COORDINATES",
    "DIFF",
    "FUNCTIONS",
    "MAX_DEPTH",
    "MAX_LENGTH",
    "MAX_NESTING",
    "TABLE_TIME",
    "TEST",
    "TIME",
    "VECTOR_FUNCTIONS",
    "Binary",
    "Call",
    "Checked",
    "Conditional",
    "Dependence",
    "Derivative",
    "Expression",
    "ExpressionError",
    "ExpressionWarning",
    "ExternalDatum",
    "Interpolation",
    "Literal",
    "Node",
    "Scope",
    "Table",
    "TestFunction",
    "Unary",
    "Variable",
    "check",
    "constant_value",
    "dependence_of",
    "excerpt",
    "fields_in_effect",
    "is_zero",
    "parse",
    "vector_use",
]
