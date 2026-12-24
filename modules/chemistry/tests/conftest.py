"""An evaluator of expression trees, independent of the engine, for the chemistry tests."""

from __future__ import annotations

import cmath
from collections.abc import Callable, Mapping

import pytest

from omphys.domain.expressions import (
    Binary,
    Call,
    Conditional,
    Expression,
    Literal,
    Node,
    Unary,
    Variable,
)

Evaluate = Callable[[Expression, Mapping[str, complex]], complex]


def _compare(node: Node, values: Mapping[str, complex]) -> bool:
    assert isinstance(node, Binary)
    left, right = _value(node.left, values).real, _value(node.right, values).real
    return {"<=": left <= right, ">=": left >= right}[node.operator]


def _value(node: Node, values: Mapping[str, complex]) -> complex:
    if isinstance(node, Literal):
        return node.value
    if isinstance(node, Variable):
        return values[node.name]
    if isinstance(node, Unary):
        operand = _value(node.operand, values)
        return -operand if node.operator == "-" else operand
    if isinstance(node, Conditional):
        chosen = node.if_true if _compare(node.condition, values) else node.if_false
        return _value(chosen, values)
    if isinstance(node, Call):
        (argument,) = (_value(a, values) for a in node.arguments)
        return {"exp": cmath.exp, "log": cmath.log}[node.function](argument)
    assert isinstance(node, Binary)
    left, right = _value(node.left, values), _value(node.right, values)
    if node.operator == "+":
        return left + right
    if node.operator == "-":
        return left - right
    if node.operator == "*":
        return left * right
    if node.operator == "/":
        return left / right
    assert node.operator == "^"
    return left**right


@pytest.fixture
def evaluate() -> Evaluate:
    """Value of an expression in SI; an imaginary step in a variable gives its derivative."""
    return lambda expression, values: _value(expression.root, values)
