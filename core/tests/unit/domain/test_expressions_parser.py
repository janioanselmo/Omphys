"""Tests for the expression parser (ADR 0015): grammar, precedence, malformed input, limits."""

import math

import pytest

from omphys.domain.expressions import (
    CHAIN_LIMIT,
    MAX_DEPTH,
    MAX_LENGTH,
    MAX_NESTING,
    Binary,
    Call,
    Conditional,
    Expression,
    ExpressionError,
    Literal,
    Unary,
    Variable,
    check,
    constant_value,
    excerpt,
    parse,
)
from omphys.domain.expressions.parser import tokenize
from omphys.domain.shared import DIMENSIONLESS, Dimension


def shape(node: object) -> object:
    """A compact, comparable picture of a tree."""
    if isinstance(node, Literal):
        return node.value if not node.unit else f"{node.value:g}[{node.unit}]"
    if isinstance(node, Variable):
        return node.name
    if isinstance(node, Unary):
        return (node.operator, shape(node.operand))
    if isinstance(node, Binary):
        return (node.operator, shape(node.left), shape(node.right))
    if isinstance(node, Call):
        return (node.function, *(shape(a) for a in node.arguments))
    if isinstance(node, Conditional):
        return ("if", shape(node.condition), shape(node.if_true), shape(node.if_false))
    raise AssertionError(node)


# ----------------------------------------------------------------- grammar


@pytest.mark.parametrize(
    ("text", "tree"),
    [
        ("1 + 2 * 3", ("+", 1.0, ("*", 2.0, 3.0))),
        ("(1 + 2) * 3", ("*", ("+", 1.0, 2.0), 3.0)),
        ("1 - 2 - 3", ("-", ("-", 1.0, 2.0), 3.0)),
        ("8 / 4 / 2", ("/", ("/", 8.0, 4.0), 2.0)),
        ("-2^2", ("-", ("^", 2.0, 2.0))),
        ("2^3^2", ("^", 2.0, ("^", 3.0, 2.0))),
        ("2^-1", ("^", 2.0, ("-", 1.0))),
        ("2*x^2", ("*", 2.0, ("^", "x", 2.0))),
        ("+x", "x"),
        ("--x", ("-", ("-", "x"))),
        ("t/30[s]", ("/", "t", "30[s]")),
        (
            "x < 1 and t >= 2 or not y > 3",
            (
                "or",
                ("and", ("<", "x", 1.0), (">=", "t", 2.0)),
                ("not", (">", "y", 3.0)),
            ),
        ),
        ("min(x, y, 1)", ("min", "x", "y", 1.0)),
        ("if(t < 1, 2, 3)", ("if", ("<", "t", 1.0), 2.0, 3.0)),
        ("atan2(y, x)", ("atan2", "y", "x")),
        ("exp(-t)", ("exp", ("-", "t"))),
        ("1.5e-3 + .5 + 2.", ("+", ("+", 0.0015, 0.5), 2.0)),
        ("temperature_2", "temperature_2"),
    ],
)
def test_precedence_and_associativity(text: str, tree: object) -> None:
    assert shape(parse(text)) == tree


def test_pi_is_a_dimensionless_constant() -> None:
    node = parse("pi")
    assert isinstance(node, Literal)
    assert node.value == pytest.approx(math.pi)
    assert node.dimension == DIMENSIONLESS


def test_unit_literals_are_one_atom_in_si() -> None:
    node = parse("5 [K/min]")
    assert isinstance(node, Literal)
    assert node.value == pytest.approx(5 / 60)
    assert node.unit == "K/min"
    assert node.dimension == Dimension(temperature=1, time=-1)  # type: ignore[arg-type]
    assert (node.start, node.end) == (0, 9)
    assert not node.absolute


@pytest.mark.parametrize(
    ("text", "value", "absolute"),
    [
        ("20[degC]", 293.15, True),
        ("68[degF]", 293.15, True),
        ("20[K]", 20.0, False),
        ("20[delta_degC]", 20.0, False),
        ("5[degC/min]", 5 / 60, False),
    ],
)
def test_temperature_literals(text: str, value: float, absolute: bool) -> None:
    node = parse(text)
    assert isinstance(node, Literal)
    assert node.value == pytest.approx(value)
    assert node.absolute is absolute


def test_positions() -> None:
    node = parse("20[degC] + 5[K/min]*t")
    assert isinstance(node, Binary)
    assert (node.start, node.end, node.at) == (0, 21, 9)
    assert isinstance(node.right, Binary)
    assert node.right.at == 19
    assert isinstance(node.right.right, Variable)
    assert (node.right.right.start, node.right.right.end) == (20, 21)


def test_whitespace_and_line_breaks_are_ignored() -> None:
    assert shape(parse("  1 +\n\t2 ")) == ("+", 1.0, 2.0)


def test_tokens() -> None:
    kinds = [(t.kind, t.text, t.unit) for t in tokenize("a<=2[m]^b")]
    assert kinds == [
        ("name", "a", None),
        ("operator", "<=", None),
        ("number", "2", "m"),
        ("operator", "^", None),
        ("name", "b", None),
        ("end", "", None),
    ]


# ----------------------------------------------------------------- malformed input


@pytest.mark.parametrize(
    ("text", "column", "message"),
    [
        ("", None, "empty"),
        ("   ", None, "empty"),
        ("1 +", 4, "expected a value, got the end of the expression"),
        ("(1 + 2", 7, "expected ')'"),
        ("1 + 2)", 6, "expected an operator, got ')'"),
        ("2x", 2, "implicit products are not allowed"),
        ("2 3", 3, "implicit products"),
        ("x y", 3, "expected an operator, got 'y'"),
        ("5[K", 2, "unit bracket is not closed"),
        ("5[K [m]", 2, "unit bracket is not closed"),
        ("5[]", 2, "empty unit brackets"),
        ("x[m]", 2, "a unit in brackets must follow a number"),
        ("5[blarg]", 1, "unknown unit 'blarg'"),
        ("2 ** 3", 3, "use ^ for powers"),
        ("x == 1", 3, "no equality tests"),
        ("x != 1", 3, "no equality tests"),
        ("x = 1", 3, "no equality tests"),
        ("1 $ 2", 3, "unexpected character '$'"),
        ("foo(1)", 1, "unknown function 'foo'"),
        ("__import__(1)", 1, "unknown function '__import__'"),
        ("__import__('os')", 12, "unexpected character"),
        ("x.y", 2, "unexpected character '.'"),
        ("sin", 1, "sin is a function; call it as sin(...)"),
        ("sin(1, 2)", 1, "sin takes 1 argument(s), got 2"),
        ("min(1)", 1, "min takes at least 2 argument(s), got 1"),
        ("if(1, 2)", 1, "if takes 3 argument(s), got 2"),
        ("exp()", 1, "exp takes 1 argument(s), got 0"),
        ("max(1 2)", 7, "expected ',' or ')'"),
        ("1 < 2 < 3", 7, "comparisons cannot be chained"),
        ("and", 1, "expected a value, got the operator 'and'"),
        ("1 + * 2", 5, "expected a value, got '*'"),
        ("1e999", 1, "must be finite"),
        ("1e999[m]", 1, "must be finite"),
    ],
)
def test_malformed(text: str, column: int | None, message: str) -> None:
    with pytest.raises(ExpressionError) as caught:
        parse(text)
    assert message in caught.value.message
    assert caught.value.column == column
    if column is not None:
        assert str(caught.value).startswith(f"column {column}: ")
        caret = caught.value.excerpt.splitlines()[1]
        assert caret.index("^") == column - 1


def test_length_limit() -> None:
    parse("1" + " " * (MAX_LENGTH - 1))
    with pytest.raises(ExpressionError, match=f"longer than {MAX_LENGTH} characters"):
        parse("1" + " " * MAX_LENGTH)


def test_nesting_limit_on_parentheses() -> None:
    parse("(" * (MAX_NESTING - 1) + "1" + ")" * (MAX_NESTING - 1))
    with pytest.raises(ExpressionError, match="nested too deeply") as caught:
        parse("(" * MAX_NESTING + "1" + ")" * MAX_NESTING)
    assert caught.value.column == MAX_NESTING + 1


def test_depth_limit_on_nested_chains() -> None:
    def nested(levels: int) -> str:
        text = "1"
        for _ in range(levels):  # each level: a chain of CHAIN_LIMIT, the inner one first
            text = "+".join([f"({text})"] + ["1"] * (CHAIN_LIMIT - 1))
        return text

    parse(nested(MAX_DEPTH // CHAIN_LIMIT - 1))
    with pytest.raises(ExpressionError, match=f"more than {MAX_DEPTH} levels"):
        parse(nested(MAX_DEPTH // CHAIN_LIMIT + 1))


def depth(node: object) -> int:
    """Depth of a tree (a leaf is 1)."""
    from omphys.domain.expressions.nodes import children

    return 1 + max((depth(c) for c in children(node)), default=0)  # type: ignore[arg-type]


def test_short_chains_are_built_left_to_right() -> None:
    text = "-".join(["x"] * CHAIN_LIMIT)
    tree = parse(text)
    assert depth(tree) == CHAIN_LIMIT
    assert shape(parse("a - b + c")) == ("+", ("-", "a", "b"), "c")


@pytest.mark.parametrize("operators", [("+", "-"), ("*", "/")])
def test_long_chains_are_balanced_with_the_same_value(operators: tuple[str, str]) -> None:
    count = 1000
    values = [1.0 + (k % 7) / 10 for k in range(count)]
    signs = [k % 3 == 1 for k in range(count)]  # every third operator is the inverse one
    pieces = [repr(values[0])]
    expected = values[0]
    for value, inverted in zip(values[1:], signs[1:], strict=True):
        pieces.append(operators[1] if inverted else operators[0])
        pieces.append(repr(value))
        if operators[0] == "+":
            expected = expected - value if inverted else expected + value
        else:
            expected = expected / value if inverted else expected * value
    tree = parse(" ".join(pieces))
    assert depth(tree) <= 2 + math.ceil(math.log2(count))
    folded = constant_value(Expression.parse(" ".join(pieces)))
    assert folded == pytest.approx(expected, rel=1e-12)


def test_long_logical_chains_are_balanced() -> None:
    text = " or ".join(f"t > {k}[s]" for k in range(500))
    assert depth(parse(text)) < 20
    check(Expression.parse(f"if({text}, 1, 0)"))


def test_a_long_pulse_train_parses_and_checks() -> None:
    def step(start: str) -> str:
        x = f"min(1, max(-1, (t - ({start}))/1[us]))"
        return f"(0.5 + {x}*(15/16 - {x}^2*(5/8 - 3/16*{x}^2)))"

    pulses = [
        f"{step(f'{k}[ms]')} - {step(f'{k}[ms] + 100[us]')}" for k in range(100)
    ]  # a hundred pulses of 100 us at 1 kHz
    text = " + ".join(pulses)
    assert 2000 < len(text) <= MAX_LENGTH
    expression = Expression.parse(text)
    assert depth(expression.root) <= MAX_DEPTH
    assert check(expression).dimension == DIMENSIONLESS


@pytest.mark.parametrize(
    "text",
    [
        "-" * (MAX_NESTING + 5) + "1",
        "not " * (MAX_NESTING + 5) + "x < 1",
        "exp(" * (MAX_NESTING + 5) + "1" + ")" * (MAX_NESTING + 5),
        "2^" * (MAX_NESTING + 5) + "2",
        "2^" * 999 + "2",
    ],
)
def test_nesting_limit_on_long_chains(text: str) -> None:
    with pytest.raises(ExpressionError, match="nested too deeply"):
        parse(text)


# ----------------------------------------------------------------- Expression


def test_expression_keeps_its_text() -> None:
    e = Expression.parse("20[degC] + 5[K/min]*t")
    assert e.text == "20[degC] + 5[K/min]*t"
    assert str(e) == e.text
    assert e.table is None
    assert e.variables == ("t",)


def test_excerpt_marks_the_span() -> None:
    assert excerpt("a + bcd", 4, 7) == "a + bcd\n    ^^^"
    assert excerpt("a\n+ b", 2) == "a + b\n  ^"


def test_excerpt_cuts_long_text_around_the_column() -> None:
    text = "x" * 100 + "+ y" + "z" * 100
    shown, carets = excerpt(text, 100).splitlines()
    assert shown.startswith("...") and shown.endswith("...")
    assert shown[carets.index("^")] == "+"


@pytest.mark.parametrize("name", ["_x", "a" * 80])
def test_a_name_that_no_field_can_have_is_refused_in_its_place(name: str) -> None:
    """It used to end the check of a material property with an exception."""
    with pytest.raises(ExpressionError, match="identifier") as info:
        Expression.parse(f"2*{name}")
    assert info.value.start == 2
