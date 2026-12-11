"""Hand-written parser of the expression language (ADR 0015).

No ``eval``, no Python ``ast``: the text is split into tokens and read by
recursive descent, so only the nodes of :mod:`omphys.domain.expressions.nodes`
can come out of it. Grammar, from the loosest binding to the tightest::

    expression := or
    or         := and ("or" and)*
    and        := not ("and" not)*
    not        := "not" not | comparison
    comparison := sum [("<" | "<=" | ">" | ">=") sum]
    sum        := product (("+" | "-") product)*
    product    := unary (("*" | "/") unary)*
    unary      := ("-" | "+") unary | power
    power      := atom ["^" unary]            (right-associative)
    atom       := NUMBER ["[" UNIT "]"] | NAME | NAME "(" arguments ")" | "(" expression ")"

``diff(<field>, <coordinate>)`` is read as a call but must take two bare names,
a field and a coordinate; it becomes a :class:`Derivative` node (ADR 0026).
``test(<field>)`` takes one bare field name and becomes a :class:`TestFunction`
node; ``grad``, ``dot`` and ``inner`` are calls. The checker allows these four
only in a weak form (ADR 0026, item 8).

So ``-2^2`` is ``-(2^2)``, ``2^3^2`` is ``2^(3^2)`` and ``t/30[s]`` is ``t/(30 s)``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from omphys.domain.expressions.errors import ExpressionError
from omphys.domain.expressions.nodes import (
    CONSTANTS,
    COORDINATES,
    DIFF,
    TABLE_TIME,
    TEST,
    TIME,
    Binary,
    Call,
    Conditional,
    Derivative,
    Literal,
    Node,
    TestFunction,
    Unary,
    Variable,
    children,
)
from omphys.domain.shared import DIMENSIONLESS, DomainError, Quantity

MAX_LENGTH = 2000
"""Longest expression accepted, in characters."""

MAX_DEPTH = 200
"""Deepest expression tree accepted; each operator or call is one level."""

MAX_NESTING = 50
"""Most parentheses, calls, prefix operators and powers open at once."""

FUNCTIONS: dict[str, tuple[int, int | None]] = {
    "if": (3, 3),
    "min": (2, None),
    "max": (2, None),
    "abs": (1, 1),
    "sqrt": (1, 1),
    "exp": (1, 1),
    "log": (1, 1),
    "sin": (1, 1),
    "cos": (1, 1),
    "tan": (1, 1),
    "tanh": (1, 1),
    "atan2": (2, 2),
    DIFF: (2, 2),
    TEST: (1, 1),
    "grad": (1, 1),
    "dot": (2, 2),
    "inner": (2, 2),
}
"""Built-in functions and their numbers of arguments (least, most; ``None``: no limit)."""

KEYWORDS = ("and", "or", "not")
"""Logical operators, written as words."""

COMPARISONS = ("<", "<=", ">", ">=")

_NUMBER = re.compile(r"(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_SPACE = " \t\r\n"


@dataclass(frozen=True, slots=True)
class Token:
    """A piece of the text.

    Parameters
    ----------
    kind : str
        ``number``, ``name``, ``operator`` or ``end``.
    text : str
        As written (for a number with a unit, the number only).
    start, end : int
        0-based span.
    unit : str or None, optional
        For numbers, the unit in brackets, if any.
    """

    kind: str
    text: str
    start: int
    end: int
    unit: str | None = None


def tokenize(text: str) -> list[Token]:
    """Split an expression into tokens, ending with an ``end`` token.

    Raises
    ------
    ExpressionError
        On a character the language does not use or an unclosed unit bracket.
    """
    tokens: list[Token] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch in _SPACE:
            i += 1
            continue
        if number := _NUMBER.match(text, i):
            tokens.append(_number(text, number.start(), number.end()))
            i = tokens[-1].end
            continue
        if name := _NAME.match(text, i):
            tokens.append(Token("name", name.group(), i, name.end()))
            i = name.end()
            continue
        two = text[i : i + 2]
        if two in ("<=", ">="):
            tokens.append(Token("operator", two, i, i + 2))
            i += 2
            continue
        if two == "**":
            raise ExpressionError("use ^ for powers, not **", text, i, i + 2)
        if ch in "=!":
            msg = f"unexpected {ch!r}; comparisons are <, <=, > and >= (no equality tests)"
            raise ExpressionError(msg, text, i)
        if ch == "[":
            msg = "a unit in brackets must follow a number, as in 5[K/min] or 1[m]*x"
            raise ExpressionError(msg, text, i)
        if ch in "+-*/^(),<>":
            tokens.append(Token("operator", ch, i, i + 1))
            i += 1
            continue
        raise ExpressionError(f"unexpected character {ch!r}", text, i)
    tokens.append(Token("end", "", len(text), len(text)))
    return tokens


def _number(text: str, start: int, end: int) -> Token:
    """Read a number and the unit in brackets that may follow it."""
    after = end
    while after < len(text) and text[after] in " \t":
        after += 1
    if after >= len(text) or text[after] != "[":
        return Token("number", text[start:end], start, end)
    close = text.find("]", after + 1)
    opened = text.find("[", after + 1)
    if close < 0 or (0 <= opened < close):
        raise ExpressionError("unit bracket is not closed", text, after)
    unit = text[after + 1 : close].strip()
    if not unit:
        raise ExpressionError("empty unit brackets; write the unit, as in 5[K]", text, after)
    return Token("number", text[start:end], start, close + 1, unit)


def parse(text: str) -> Node:
    """Parse an expression into a tree.

    Parameters
    ----------
    text : str
        The expression, at most :data:`MAX_LENGTH` characters.

    Returns
    -------
    Node
        The root of the tree.

    Raises
    ------
    ExpressionError
        With the column of the first problem.
    """
    if len(text) > MAX_LENGTH:
        msg = f"the expression is longer than {MAX_LENGTH} characters ({len(text)})"
        raise ExpressionError(msg)
    if not text.strip():
        raise ExpressionError("the expression is empty")
    return _Parser(text, tokenize(text)).parse()


class _Parser:
    """Recursive-descent parser over a token list."""

    def __init__(self, text: str, tokens: list[Token]) -> None:
        self.text = text
        self.tokens = tokens
        self.index = 0
        self.depths: dict[int, int] = {}
        self.nesting = 0

    # ------------------------------------------------------------ helpers

    @property
    def current(self) -> Token:
        return self.tokens[self.index]

    def advance(self) -> Token:
        token = self.tokens[self.index]
        self.index = min(self.index + 1, len(self.tokens) - 1)
        return token

    def at(self, *texts: str) -> bool:
        token = self.current
        return token.kind in ("operator", "name") and token.text in texts

    def fail(self, message: str, token: Token | None = None) -> ExpressionError:
        token = token or self.current
        return ExpressionError(message, self.text, token.start, max(token.end, token.start + 1))

    def describe(self, token: Token) -> str:
        return "the end of the expression" if token.kind == "end" else repr(token.text)

    def node(self, node: Node) -> Node:
        """Record the depth of a new node and refuse trees deeper than :data:`MAX_DEPTH`."""
        depth = 1 + max((self.depths.get(id(c), 1) for c in children(node)), default=0)
        if depth > MAX_DEPTH:
            msg = f"the expression is nested too deeply (more than {MAX_DEPTH} levels)"
            raise ExpressionError(msg, self.text, node.start, node.end)
        self.depths[id(node)] = depth
        return node

    # ------------------------------------------------------------ grammar

    def parse(self) -> Node:
        node = self.expression()
        if self.current.kind != "end":
            token = self.current
            hint = " (implicit products are not allowed: write 2*x)"
            msg = f"expected an operator, got {self.describe(token)}"
            raise self.fail(msg + (hint if token.kind in ("name", "number") else ""))
        return node

    @contextmanager
    def deeper(self, token: Token) -> Iterator[None]:
        """Open one nesting level; refuse more than :data:`MAX_NESTING`."""
        self.nesting += 1
        try:
            if self.nesting > MAX_NESTING:
                msg = f"the expression is nested too deeply (more than {MAX_NESTING} levels)"
                raise self.fail(msg, token)
            yield
        finally:
            self.nesting -= 1

    def expression(self) -> Node:
        with self.deeper(self.current):
            return self.logical("or", self.conjunction)

    def conjunction(self) -> Node:
        return self.logical("and", self.negation)

    def logical(self, word: str, operand: Callable[[], Node]) -> Node:
        left = operand()
        while self.at(word):
            token = self.advance()
            right = operand()
            left = self.node(Binary(word, left, right, left.start, right.end, token.start))
        return left

    def negation(self) -> Node:
        if self.at("not"):
            token = self.advance()
            with self.deeper(token):
                operand = self.negation()
            return self.node(Unary("not", operand, token.start, operand.end))
        return self.comparison()

    def comparison(self) -> Node:
        left = self.sum()
        if not self.at(*COMPARISONS):
            return left
        token = self.advance()
        right = self.sum()
        if self.at(*COMPARISONS):
            raise self.fail("comparisons cannot be chained; join them with 'and'")
        return self.node(Binary(token.text, left, right, left.start, right.end, token.start))

    def sum(self) -> Node:
        left = self.product()
        while self.at("+", "-"):
            token = self.advance()
            right = self.product()
            left = self.node(Binary(token.text, left, right, left.start, right.end, token.start))
        return left

    def product(self) -> Node:
        left = self.unary()
        while self.at("*", "/"):
            token = self.advance()
            right = self.unary()
            left = self.node(Binary(token.text, left, right, left.start, right.end, token.start))
        return left

    def unary(self) -> Node:
        if self.at("-", "+"):
            token = self.advance()
            with self.deeper(token):
                operand = self.unary()
            if token.text == "+":
                return operand
            return self.node(Unary("-", operand, token.start, operand.end))
        return self.power()

    def power(self) -> Node:
        base = self.atom()
        if not self.at("^"):
            return base
        token = self.advance()
        with self.deeper(token):
            exponent = self.unary()
        return self.node(Binary("^", base, exponent, base.start, exponent.end, token.start))

    def atom(self) -> Node:
        token = self.current
        if token.kind == "number":
            self.advance()
            return self.node(self.literal(token))
        if token.kind == "name":
            if token.text in KEYWORDS:
                raise self.fail(f"expected a value, got the operator {token.text!r}")
            self.advance()
            if self.at("("):
                return self.call(token)
            if token.text in FUNCTIONS:
                raise self.fail(f"{token.text} is a function; call it as {token.text}(...)", token)
            if token.text in CONSTANTS:
                value = CONSTANTS[token.text]
                return self.node(Literal(value, DIMENSIONLESS, token.start, token.end))
            return self.node(Variable(token.text, token.start, token.end))
        if self.at("("):
            self.advance()
            inner = self.expression()
            if not self.at(")"):
                raise self.fail(f"expected ')', got {self.describe(self.current)}")
            self.advance()
            return inner
        raise self.fail(f"expected a value, got {self.describe(token)}")

    def literal(self, token: Token) -> Literal:
        number = float(token.text)
        if token.unit is None:
            try:
                value = Quantity.dimensionless(number)
            except DomainError as error:
                raise self.fail(str(error), token) from error
            return Literal(value.si_value, DIMENSIONLESS, token.start, token.end)
        try:
            value = Quantity.of(number, token.unit)
            absolute = value != Quantity.of(number, token.unit, difference=True)
            dimension = value.dimension
        except DomainError as error:
            raise self.fail(str(error), token) from error
        return Literal(value.si_value, dimension, token.start, token.end, token.unit, absolute)

    def derivative(self, arguments: list[Node], start: int, end: int) -> Derivative:
        """Read ``diff(field, coordinate)``: two bare names, a field and a spatial coordinate."""
        field, coordinate = arguments
        if not isinstance(field, Variable) or field.name in (*COORDINATES, TIME, TABLE_TIME):
            msg = "the first argument of diff must be the name of a solved field, as in diff(u, x)"
            raise ExpressionError(msg, self.text, field.start, max(field.end, field.start + 1))
        if not isinstance(coordinate, Variable) or coordinate.name not in COORDINATES:
            listed = ", ".join(COORDINATES)
            msg = (
                f"the second argument of diff must be a coordinate ({listed}); "
                "time derivatives are not available in expressions"
            )
            raise ExpressionError(
                msg, self.text, coordinate.start, max(coordinate.end, coordinate.start + 1)
            )
        return Derivative(field.name, coordinate.name, start, end)

    def call(self, name: Token) -> Node:
        if name.text not in FUNCTIONS:
            known = ", ".join(FUNCTIONS)
            raise self.fail(f"unknown function {name.text!r}; functions: {known}", name)
        self.advance()  # "("
        arguments: list[Node] = []
        if not self.at(")"):
            arguments.append(self.expression())
            while self.at(","):
                self.advance()
                arguments.append(self.expression())
        if not self.at(")"):
            raise self.fail(f"expected ',' or ')', got {self.describe(self.current)}")
        close = self.advance()
        least, most = FUNCTIONS[name.text]
        count = len(arguments)
        if count < least or (most is not None and count > most):
            wanted = f"{least}" if least == most else f"at least {least}"
            msg = f"{name.text} takes {wanted} argument(s), got {count}"
            raise ExpressionError(msg, self.text, name.start, close.end)
        if name.text == DIFF:
            return self.node(self.derivative(arguments, name.start, close.end))
        if name.text == TEST:
            (field,) = arguments
            if not isinstance(field, Variable) or field.name in (*COORDINATES, TIME, TABLE_TIME):
                msg = "the argument of test must be the name of a solved field, as in test(u)"
                raise ExpressionError(msg, self.text, field.start, max(field.end, field.start + 1))
            return self.node(TestFunction(field.name, name.start, close.end))
        if name.text == "if":
            condition, if_true, if_false = arguments
            return self.node(Conditional(condition, if_true, if_false, name.start, close.end))
        return self.node(Call(name.text, tuple(arguments), name.start, close.end))
