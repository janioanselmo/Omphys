"""What a value makes of the fields it reads: a number or not, and which count (ADR 0045).

:func:`~omphys.domain.expressions.check` takes a field for a number of its dimension, so
``displacement`` passes where a number is needed and only the solver found the vector. This
follows the solver's algebra instead: which operations take a vector and what they give.

Pure Python.
"""

from __future__ import annotations

from collections.abc import Collection

from omphys.domain.expressions.checker import constant_value
from omphys.domain.expressions.errors import ExpressionError
from omphys.domain.expressions.nodes import (
    Binary,
    Call,
    Conditional,
    Derivative,
    Expression,
    Node,
    Table,
    Unary,
    Variable,
    children,
)


class _NoOperationError(Exception):
    """An operation that does not take operands of these ranks."""


class _VanishingTermError(Exception):
    """A zero next to a vector: the solver drops the term, whatever the ranks."""


def vector_use(expression: Expression, vectors: Collection[str]) -> str | None:
    """Say why the value of an expression is not a number, given which fields are vectors.

    Parameters
    ----------
    expression : Expression
        A value whose units and names are right (:func:`~omphys.domain.expressions.check`).
    vectors : collection of str
        Names of the vector fields.

    Returns
    -------
    str or None
        ``"is a vector"`` (``displacement``, ``2*velocity``) or ``"uses a vector"``, in an
        operation that does not exist for one (``velocity + 1[m/s]``,
        ``max(velocity, 1[m/s])``); ``None`` for a number (``norm(velocity)``).
    """
    if not any(name in vectors for name in expression.fields):
        return None
    try:
        return "is a vector" if _rank(expression.root, vectors) else None
    except _NoOperationError:
        return "uses a vector"
    except _VanishingTermError:
        return None


def _rank(node: Node, vectors: Collection[str]) -> int:
    """0 for a number, 1 for a vector, 2 for a matrix (``grad(displacement)``)."""
    if isinstance(node, Variable):
        return int(node.name in vectors)
    if isinstance(node, Derivative):  # of a number only: ``diff(displacement_x, y)``
        return _numbers(int(node.field in vectors))
    if isinstance(node, Unary):
        return _rank(node.operand, vectors)
    if isinstance(node, Binary):
        return _binary(node, vectors)
    if isinstance(node, Call):
        return _call(node, vectors)
    if isinstance(node, Conditional):
        _rank(node.condition, vectors)
        return _same(_rank(node.if_true, vectors), _rank(node.if_false, vectors))
    if isinstance(node, Table):
        return _numbers(int(node.variable in vectors))
    return 0


def _same(*ranks: int) -> int:
    """Rank of a sum, or of a choice: every operand has it."""
    if len(set(ranks)) > 1:
        raise _NoOperationError
    return ranks[0]


def _numbers(*ranks: int) -> int:
    """Rank of what takes numbers only: 0."""
    if any(ranks):
        raise _NoOperationError
    return 0


def _binary(node: Binary, vectors: Collection[str]) -> int:
    left, right = _rank(node.left, vectors), _rank(node.right, vectors)
    if left != right and 0 in (_constant(node.left), _constant(node.right)):
        raise _VanishingTermError
    if node.operator in ("+", "-"):
        return _same(left, right)
    if node.operator == "*":
        if left and right:
            return _product(left, right, least=2)
        return left or right
    if node.operator == "/":
        _numbers(right)
        return left
    if node.operator == "^" and left and not right and _constant(node.right) == 2:
        return 0  # the square of a vector is its inner product with itself
    return _numbers(left, right)


def _constant(node: Node) -> float | None:
    try:
        return constant_value(Expression(node))
    except ExpressionError:  # it reads a field
        return None


def _product(left: int, right: int, *, least: int) -> int:
    """Rank of ``left`` contracted with ``right`` over one index."""
    if left < least or right < 1:
        raise _NoOperationError
    return left + right - 2


def _call(node: Call, vectors: Collection[str]) -> int:
    ranks = [_rank(argument, vectors) for argument in node.arguments]
    if node.function == "grad":
        return ranks[0] + 1
    if node.function == "abs":
        return ranks[0]
    if node.function == "norm":
        return 0
    if node.function == "inner":
        _same(*ranks)
        return 0
    if node.function == "dot":
        return _product(*ranks, least=1) if any(ranks) else 0
    return _numbers(*ranks)


def fields_in_effect(expression: Expression) -> frozenset[str]:
    """Fields a value reads, without those a zero multiplies (``0*temperature``).

    A model parameter set to 0 turns a term off, and the solver drops it.
    """
    return _in_effect(expression.root) & frozenset(expression.fields)


def is_zero(expression: Expression) -> bool:
    """Whether a value is zero whatever its variables are (``0[m/s]*x/1[m]``)."""
    return _is_zero(expression.root)


def _is_zero(node: Node) -> bool:
    if isinstance(node, Unary):
        return node.operator == "-" and _is_zero(node.operand)
    if isinstance(node, Binary):
        left, right = _is_zero(node.left), _is_zero(node.right)
        if node.operator == "*":
            return left or right
        if node.operator == "/":
            return left
        if node.operator in ("+", "-") and left and right:
            return True
    return _constant(node) == 0


def _in_effect(node: Node) -> frozenset[str]:
    if isinstance(node, Binary) and node.operator in ("*", "/"):
        factors = (node.left, node.right) if node.operator == "*" else (node.left,)
        if any(_is_zero(factor) for factor in factors):
            return frozenset()
    if isinstance(node, Variable):
        return frozenset({node.name})
    if isinstance(node, Derivative):
        return frozenset({node.field})
    if isinstance(node, Table):
        return frozenset({node.variable})
    return frozenset().union(*(_in_effect(child) for child in children(node)))
