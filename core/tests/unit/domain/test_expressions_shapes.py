"""Which values made of vector fields are numbers (``omphys.domain.expressions.shapes``).

The expected answers are what UFL does with the same expression.
"""

from __future__ import annotations

import pytest

from omphys.domain.expressions import Expression, fields_in_effect, is_zero, vector_use


@pytest.mark.parametrize(
    "text",
    [
        "3", "u", "x*u", "norm(v)", "norm(2*v - v)", "v^2", "v^(4/2)", "inner(v, v)",
        "inner(grad(v), grad(v))", "dot(v, v)", "norm(grad(v))", "if(norm(v) > 1, 1, 2)",
        "diff(u, x)", "norm(if(x > 1, v, -v))", "0 + norm(v)", "norm(0 + v)", "sqrt(v^2)",
    ],
)  # fmt: skip
def test_numbers(text: str) -> None:
    assert vector_use(Expression.parse(text), {"v"}) is None


@pytest.mark.parametrize(
    "text",
    [
        "v", "-v", "2*v", "v/3", "v + v", "abs(v)", "v + 1", "v*v", "1/v", "v^3", "v^u", "2^v",
        "sqrt(v)", "max(v, 1)", "min(v, v)", "if(v > 1, 1, 2)", "if(x > 1, v, 1)",
        "if(x > 1, v, v)", "dot(grad(v), v)", "dot(grad(v), grad(v))", "dot(v, u)", "grad(v)",
        "diff(v, x)", "norm(diff(v, x))", "grad(v)*v", "inner(v, u)",
    ],
)  # fmt: skip
def test_vectors_and_what_takes_none(text: str) -> None:
    value = Expression.parse(text)
    assert vector_use(value, {"v"}) is not None
    assert vector_use(value, set()) is None  # the same names, of numbers


def test_a_vector_and_an_operation_that_takes_none() -> None:
    assert vector_use(Expression.parse("2*v"), {"v"}) == "is a vector"
    assert vector_use(Expression.parse("v + 1"), {"v"}) == "uses a vector"


def test_a_zero_turns_a_term_off() -> None:
    value = Expression.parse("0*(c - 1) + d + 0/e*x")
    assert fields_in_effect(value) == {"d"}
    assert not is_zero(value)
    assert is_zero(Expression.parse("-(0*c)/x + (2 - 2)*d"))
    assert not is_zero(Expression.parse("c"))
