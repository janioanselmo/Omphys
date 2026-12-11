"""Tests for the weak-form operators in expressions: test, grad, dot, inner (ADR 0026, item 8)."""

import re
from fractions import Fraction

import pytest

from omphys.domain.expressions import (
    Dependence,
    Expression,
    ExpressionError,
    Scope,
    TestFunction,
    check,
    constant_value,
    parse,
)
from omphys.domain.physics import ParameterSpec
from omphys.domain.shared import Dimension, Identifier

KELVIN = Dimension(temperature=Fraction(1))
WEAK = Scope.of({"u": KELVIN, "w": KELVIN}, ("x", "y"), derivatives=("u",), tests=("u",))
PLAIN = Scope.of({"u": KELVIN}, ("x", "y"), derivatives=("u",))
NO_DERIVATIVES = Scope.of({"u": KELVIN}, ("x", "y"))
METRE = Dimension(length=Fraction(1))


def test_test_parses_into_a_test_function_node() -> None:
    assert parse("test(u)") == TestFunction("u", 0, 7)


def test_the_test_function_does_not_read_the_field() -> None:
    expression = Expression.parse("1[K/m^2]*test(u)")
    assert expression.fields == ()
    assert expression.tests == ("u",)
    assert expression.depends_on() == frozenset()


def test_a_diffusion_term_has_the_dimension_of_the_field_squared_per_square_metre() -> None:
    checked = check(Expression.parse("-inner(grad(u), grad(test(u)))"), WEAK)
    assert checked.dimension == KELVIN**2 / Dimension(length=Fraction(2))
    assert checked.depends_on == frozenset({Dependence.FIELD})


@pytest.mark.parametrize(
    "text",
    [
        "-(1 + u^2/1[K^2])*dot(grad(u), grad(test(u))) + 1[K/m^2]*test(u)",
        "test(u)*1[K/m^2] - inner(grad(u), grad(test(u)))",
        "(diff(u, x)/1[m] + u/1[m^2])*test(u)",
        "-dot(grad(u)*(1 + x/1[m]), grad(test(u)))",
        "-dot(grad(test(u)), grad(u))/2 + 0*test(u)*1[K/m^2]",
        "inner(1[K/m^2], test(u))",
        "if(x < 0.5[m], 1[K/m^2], 2[K/m^2])*test(u) + 3[K/m^2]*test(u)",
        "-inner(grad(u^2/1[K]), grad(test(u)))",
    ],
)
def test_weak_contributions_linear_in_the_test_function_are_accepted(text: str) -> None:
    assert check(Expression.parse(text), WEAK).dimension == KELVIN**2 / Dimension(
        length=Fraction(2)
    )


@pytest.mark.parametrize(
    ("text", "message", "column"),
    [
        ("u*test(u) + 1[K^2/m^2]", "must hold test(u) once: one side of this +", 11),
        ("test(u)*test(u)*1[1/m^2]", "multiplies it by itself", 8),
        ("dot(grad(test(u)), grad(test(u)))", "dot has it twice", 1),
        ("exp(test(u)/1[K])*1[K^2/m^2]", "cannot be inside exp", 5),
        ("test(u)^2*1[1/m^2]", "cannot be inside a power", 1),
        ("1[K^3/m^2]/test(u)", "cannot be in a denominator", 12),
        ("if(test(u) < 0[K], 1, 2)*1[K^2/m^2]", "cannot be inside a comparison", 4),
        ("if(x < 0[m], test(u), 0[K])*1[K/m^2]", "cannot be inside if", 14),
        ("grad(u)", "a weak contribution is a scalar", 1),
        ("grad(u)*grad(test(u))", "cannot multiply two vectors", 8),
        ("grad(u) + test(u)*1[1/m]", "cannot add a vector of 2 and a scalar", 9),
        ("dot(u, grad(test(u)))", "dot takes two vectors", 5),
        ("exp(grad(u))", "exp takes scalars", 5),
        ("grad(diff(u, x))", "second derivative", 6),
        ("grad(w)*1[1/m]", "grad of 'w' is not allowed here", 6),
        ("test(w)*1[K/m^2]", "test(w) is not available here; only test(u)", 1),
        ("foo*test(u)", "unknown variable 'foo'", 1),
        ("u*1[K/m^2]", "must hold the test function test(u) in every term", 1),
    ],
)
def test_weak_contributions_are_refused_with_the_column(
    text: str, message: str, column: int
) -> None:
    with pytest.raises(ExpressionError, match=re.escape(message)) as error:
        check(Expression.parse(text), WEAK)
    assert error.value.column == column


def test_the_test_function_is_refused_outside_a_weak_contribution() -> None:
    with pytest.raises(ExpressionError, match="available only in the weak form") as error:
        check(Expression.parse("test(u)"), PLAIN)
    assert error.value.column == 1


@pytest.mark.parametrize("text", ["grad(u)", "dot(grad(u), grad(u))", "inner(u, u)"])
def test_gradients_are_refused_where_derivatives_are_not_allowed(text: str) -> None:
    with pytest.raises(ExpressionError, match="gradients are available in") as error:
        check(Expression.parse(text), NO_DERIVATIVES)
    assert error.value.column == 1


@pytest.mark.parametrize(
    ("text", "dimension"),
    [
        ("norm(grad(u))", KELVIN / METRE),
        ("dot(grad(u), grad(u))", KELVIN**2 / METRE**2),
        ("norm(u)", KELVIN),
    ],
)
def test_gradients_and_norm_are_allowed_where_derivatives_are(
    text: str, dimension: Dimension | None
) -> None:
    checked = check(Expression.parse(text), PLAIN)
    if dimension is not None:
        assert checked.dimension == dimension
    assert checked.depends_on == frozenset({Dependence.FIELD})


def test_norm_of_a_scalar_is_allowed_everywhere_and_folds() -> None:
    assert check(Expression.parse("norm(-2[K])"), NO_DERIVATIVES).dimension == KELVIN
    assert constant_value(Expression.parse("norm(-2)")) == 2


def test_a_vector_value_is_refused_outside_a_weak_contribution() -> None:
    with pytest.raises(ExpressionError, match="the value is a vector; make a scalar with norm"):
        check(Expression.parse("grad(u)"), PLAIN)


def test_norm_cannot_hold_the_test_function() -> None:
    with pytest.raises(ExpressionError, match="cannot be inside norm"):
        check(Expression.parse("norm(grad(test(u)))*1[K/m]"), WEAK)


def test_grad_of_a_field_without_derivatives_is_refused() -> None:
    scope = Scope.of({"u": KELVIN, "w": KELVIN}, ("x", "y"), derivatives=("u",))
    with pytest.raises(ExpressionError, match="grad of 'w' is not allowed here"):
        check(Expression.parse("norm(grad(w))"), scope)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("test(x)", "the argument of test must be the name of a solved field"),
        ("test(2*u)", "the argument of test must be the name of a solved field"),
        ("test(u, x)", "test takes 1 argument(s), got 2"),
        ("grad", "grad is a function"),
        ("dot(u)", "dot takes 2 argument(s), got 1"),
    ],
)
def test_malformed_weak_operators_are_parse_errors(text: str, message: str) -> None:
    with pytest.raises(ExpressionError, match=re.escape(message)):
        parse(text)


def test_a_parameter_spec_lends_its_test_functions_and_derivatives() -> None:
    spec = ParameterSpec(
        Identifier("contribution"),
        "K**2/m",
        varies_in=frozenset(Dependence),
        tests=("u",),
        derivatives=("u",),
    )
    plain = Scope.of({"u": KELVIN}, ("x", "y"))
    scope = spec.scope_for(plain)
    assert scope.tests == ("u",)
    assert scope.derivatives == ("u",)
    spec.check(Expression.parse("1[1/m]*u*test(u)"), scope=plain)
    with pytest.raises(ExpressionError, match="must have the dimension"):
        spec.check(Expression.parse("u*test(u)"), scope=plain)
    other = ParameterSpec(Identifier("q"), "W/m**3", varies_in=frozenset(Dependence))
    assert other.scope_for(plain) is plain
    with pytest.raises(ExpressionError, match="available only in the weak form"):
        other.check(Expression.parse("1[W/m^3/K]*test(u)"), scope=plain)
