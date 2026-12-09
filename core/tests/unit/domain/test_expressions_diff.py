"""Tests for ``diff(field, coordinate)`` in expressions (ADR 0026, item 2)."""

import re
from fractions import Fraction

import pytest

from omphys.domain.expressions import (
    Dependence,
    Derivative,
    Expression,
    ExpressionError,
    Scope,
    check,
    parse,
)
from omphys.domain.physics import ParameterSpec
from omphys.domain.shared import Dimension, Identifier

KELVIN = Dimension(temperature=Fraction(1))
KELVIN_PER_METRE = Dimension(temperature=Fraction(1), length=Fraction(-1))
MOLAR = Dimension(amount=Fraction(1), length=Fraction(-3))
SCOPE = Scope.of({"u": KELVIN, "c": MOLAR}, ("x", "y"), derivatives=("u",))


def test_diff_parses_into_a_derivative_node() -> None:
    assert parse("diff(u, x)") == Derivative("u", "x", 0, 10)


def test_diff_has_the_dimension_of_the_field_per_metre() -> None:
    checked = check(Expression.parse("diff(u, y)"), SCOPE)
    assert checked.dimension == KELVIN_PER_METRE
    assert checked.depends_on == frozenset({Dependence.FIELD})


def test_gradient_norm_is_a_temperature_per_metre() -> None:
    text = "sqrt(diff(u, x)^2 + diff(u, y)^2)"
    assert check(Expression.parse(text), SCOPE).dimension == KELVIN_PER_METRE


def test_diff_counts_as_a_field_but_not_as_space() -> None:
    expression = Expression.parse("1[m] * diff(u, x)")
    assert expression.fields == ("u",)
    assert expression.variables == ("u",)
    assert expression.derivatives == (("u", "x"),)
    assert expression.depends_on() == frozenset({Dependence.FIELD})


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("diff(u)", "diff takes 2 argument(s), got 1"),
        ("diff(u, x, y)", "diff takes 2 argument(s), got 3"),
        ("diff(u, t)", "time derivatives are not available"),
        ("diff(u, 2*x)", "must be a coordinate"),
        ("diff(u + 1[K], x)", "must be the name of a solved field"),
        ("diff(x, y)", "must be the name of a solved field"),
        ("diff(u, w)", "must be a coordinate"),
        ("diff", "diff is a function"),
    ],
)
def test_malformed_diff_is_refused_by_the_parser(text: str, message: str) -> None:
    with pytest.raises(ExpressionError, match=re.escape(message)):
        parse(text)


def test_diff_is_refused_where_the_scope_allows_no_derivative() -> None:
    plain = Scope.of({"u": KELVIN}, ("x", "y"))
    with pytest.raises(ExpressionError, match=re.escape("derivatives (diff) are not allowed")):
        check(Expression.parse("2 * diff(u, x)"), plain)


def test_diff_of_another_field_is_refused_with_the_allowed_ones() -> None:
    with pytest.raises(ExpressionError, match="diff of 'c' is not allowed here; only of: u") as e:
        check(Expression.parse("diff(c, x)"), SCOPE)
    assert (e.value.start, e.value.end) == (0, 10)


def test_diff_of_an_unknown_field_lists_the_fields() -> None:
    with pytest.raises(ExpressionError, match="no such field here; fields: u, c"):
        check(Expression.parse("diff(v, x)"), SCOPE)


def test_diff_along_a_coordinate_outside_the_space_is_refused() -> None:
    with pytest.raises(ExpressionError, match="coordinate z does not exist"):
        check(Expression.parse("diff(u, z)"), SCOPE)


def test_parameter_spec_without_field_dependence_points_at_diff() -> None:
    spec = ParameterSpec(
        Identifier("k"),
        "W/(m*K)",
        varies_in=frozenset({Dependence.SPACE, Dependence.TIME}),
    )
    value = Expression.parse("1[W/(m*K)] + 1[W/K^2] * abs(diff(u, x))")
    with pytest.raises(ExpressionError, match="cannot vary in field") as e:
        spec.check(value, scope=SCOPE)
    assert value.text[e.value.start : e.value.end] == "diff(u, x)"
