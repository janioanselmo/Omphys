"""Dimension checking and dependence analysis of expressions (ADR 0015).

Rules:

- ``+``, ``-``, ``min``, ``max``, ``atan2``, comparisons and the two branches
  of ``if`` need operands of the same dimension; ``*`` and ``/`` combine them;
- ``exp``, ``log``, ``sin``, ``cos``, ``tan``, ``tanh`` take and give
  dimensionless values;
- ``a^b``: ``b`` is dimensionless; if ``a`` has a dimension, ``b`` must be a
  constant number and multiplies the exponents of ``a``; ``sqrt`` halves them;
- conditions (comparisons, ``and``, ``or``, ``not``) only appear as the first
  argument of ``if`` or inside other conditions;
- ``diff(u, x)``, the partial derivative of a field (ADR 0026), has the
  dimension of ``u`` per metre and is allowed only for the fields the scope
  lists in ``derivatives``.

The checker also warns when an absolute temperature literal (a lone
``[degC]`` or ``[degF]``) is added to another absolute temperature, or
subtracted from a temperature difference: ``temperature + 5[degC]`` adds
278.15 K, which is rarely what was meant (answer 4 of ADR 0015).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from fractions import Fraction

from omphys.domain.expressions.errors import ExpressionError, ExpressionWarning
from omphys.domain.expressions.nodes import (
    COORDINATES,
    TABLE_TIME,
    TIME,
    Binary,
    Call,
    Conditional,
    Dependence,
    Derivative,
    Expression,
    Literal,
    Node,
    Table,
    Unary,
    Variable,
)
from omphys.domain.shared import DIMENSIONLESS, Dimension, Identifier

LENGTH = Dimension(length=Fraction(1))
TIME_DIMENSION = Dimension(time=Fraction(1))
TEMPERATURE = Dimension(temperature=Fraction(1))

_DIMENSIONLESS_FUNCTIONS = ("exp", "log", "sin", "cos", "tan", "tanh")
_MATH: dict[str, Callable[..., float]] = {
    "exp": math.exp,
    "log": math.log,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "tanh": math.tanh,
    "sqrt": math.sqrt,
    "abs": abs,
    "min": min,
    "max": max,
    "atan2": math.atan2,
}


@dataclass(frozen=True, slots=True)
class Scope:
    """The variables an expression may use, with their dimensions.

    Parameters
    ----------
    coordinates : tuple of str, optional
        Coordinate names of the model's space (in m); all of ``x, y, z, r``
        by default, when the space is not known yet.
    fields : tuple of (str, Dimension), optional
        Fields solved by the physics, with their dimensions.
    derivatives : tuple of str, optional
        Fields whose spatial derivatives ``diff(field, coordinate)`` may be
        used (ADR 0026); none by default.
    """

    coordinates: tuple[str, ...] = COORDINATES
    fields: tuple[tuple[str, Dimension], ...] = ()
    derivatives: tuple[str, ...] = ()

    @classmethod
    def of(
        cls,
        fields: Mapping[str, Dimension] | Mapping[Identifier, Dimension],
        coordinates: Iterable[str] = COORDINATES,
        derivatives: Iterable[str] = (),
    ) -> Scope:
        """Build a scope from a mapping of field names to dimensions."""
        return cls(
            tuple(coordinates),
            tuple((str(k), v) for k, v in fields.items()),
            tuple(str(d) for d in derivatives),
        )

    def dimension_of(self, name: str) -> Dimension | None:
        """Dimension of a variable, or ``None`` if the scope has no such name."""
        if name in self.coordinates:
            return LENGTH
        if name == TIME:
            return TIME_DIMENSION
        return dict(self.fields).get(name)

    @property
    def names(self) -> tuple[str, ...]:
        """Every variable name available, for messages."""
        return (*self.coordinates, TIME, *(name for name, _ in self.fields))


@dataclass(frozen=True, slots=True)
class Checked:
    """What the checker learnt about an expression.

    Parameters
    ----------
    dimension : Dimension
        Dimension of the value.
    depends_on : frozenset of Dependence
        Space, time and/or field; empty for a constant expression.
    warnings : tuple of ExpressionWarning
        Legal but suspicious parts.
    """

    dimension: Dimension
    depends_on: frozenset[Dependence]
    warnings: tuple[ExpressionWarning, ...] = ()


@dataclass(frozen=True, slots=True)
class _Info:
    """What is known about a node while checking."""

    boolean: bool
    dimension: Dimension = DIMENSIONLESS
    constant: float | None = None
    absolute: bool = False
    """An absolute temperature: a field, a ``[degC]`` literal, or one plus a difference."""


@dataclass(slots=True)
class _Checker:
    text: str
    scope: Scope
    warnings: list[ExpressionWarning] = field(default_factory=list)

    def fail(self, message: str, node: Node, at: int | None = None) -> ExpressionError:
        if at is not None:
            return ExpressionError(message, self.text, at, at + 1)
        return ExpressionError(message, self.text, node.start, node.end)

    def number(self, node: Node) -> _Info:
        info = self.visit(node)
        if info.boolean:
            msg = "a condition (true or false) cannot be used as a number"
            raise self.fail(msg, node)
        return info

    def condition(self, node: Node) -> _Info:
        info = self.visit(node)
        if not info.boolean:
            msg = "expected a condition, such as t < 10[s], got a number"
            raise self.fail(msg, node)
        return info

    def visit(self, node: Node) -> _Info:
        if isinstance(node, Literal):
            return _Info(False, node.dimension, node.value, node.absolute)
        if isinstance(node, Variable):
            return self.variable(node)
        if isinstance(node, Unary):
            if node.operator == "not":
                self.condition(node.operand)
                return _Info(True)
            operand = self.number(node.operand)
            constant = None if operand.constant is None else -operand.constant
            return _Info(False, operand.dimension, constant)
        if isinstance(node, Binary):
            return self.binary(node)
        if isinstance(node, Call):
            return self.call(node)
        if isinstance(node, Derivative):
            return self.derivative(node)
        if isinstance(node, Conditional):
            self.condition(node.condition)
            first = self.number(node.if_true)
            second = self.number(node.if_false)
            if first.dimension != second.dimension:
                msg = (
                    f"the two values of if must have the same dimension, got "
                    f"{first.dimension} and {second.dimension}"
                )
                raise self.fail(msg, node.if_false)
            return _Info(False, first.dimension, None, first.absolute and second.absolute)
        return self.table(node)

    def variable(self, node: Variable) -> _Info:
        dimension = self.scope.dimension_of(node.name)
        if dimension is not None:
            is_field = node.name not in self.scope.coordinates and node.name != TIME
            return _Info(False, dimension, None, is_field and dimension == TEMPERATURE)
        if node.name in COORDINATES:
            listed = ", ".join(self.scope.coordinates)
            msg = f"coordinate {node.name} does not exist in this model; coordinates: {listed}"
        elif node.name == TABLE_TIME:
            msg = "time is written t in expressions"
        else:
            msg = f"unknown variable {node.name!r}; variables: {', '.join(self.scope.names)}"
        raise self.fail(msg, node)

    def derivative(self, node: Derivative) -> _Info:
        """``diff(field, coordinate)``: dimension of the field per metre."""
        field_dimension = dict(self.scope.fields).get(node.field)
        if field_dimension is None:
            known = ", ".join(name for name, _ in self.scope.fields) or "none"
            msg = f"diff of {node.field!r}: no such field here; fields: {known}"
            raise self.fail(msg, node)
        if node.field not in self.scope.derivatives:
            if self.scope.derivatives:
                allowed = ", ".join(self.scope.derivatives)
                msg = f"diff of {node.field!r} is not allowed here; only of: {allowed}"
            else:
                msg = (
                    "derivatives (diff) are not allowed here; they are available in the "
                    "coefficients of a pde physics, of its own field"
                )
            raise self.fail(msg, node)
        if node.coordinate not in self.scope.coordinates:
            listed = ", ".join(self.scope.coordinates)
            msg = (
                f"coordinate {node.coordinate} does not exist in this model; coordinates: {listed}"
            )
            raise self.fail(msg, node)
        return _Info(False, field_dimension / LENGTH)

    def binary(self, node: Binary) -> _Info:
        op = node.operator
        if op in ("and", "or"):
            self.condition(node.left)
            self.condition(node.right)
            return _Info(True)
        left = self.number(node.left)
        right = self.number(node.right)
        if op in ("+", "-", "<", "<=", ">", ">="):
            if left.dimension != right.dimension:
                if op == "+":
                    msg = f"cannot add {left.dimension} and {right.dimension}"
                elif op == "-":
                    msg = f"cannot subtract {right.dimension} from {left.dimension}"
                else:
                    msg = f"cannot compare {left.dimension} with {right.dimension}"
                raise self.fail(msg, node, node.at)
            if op not in ("+", "-"):
                return _Info(True)
            self.warn_absolute(node, left, right)
            absolute = (
                (left.absolute != right.absolute)
                if op == "-"
                else (left.absolute or right.absolute)
            )
            return _Info(False, left.dimension, _fold(op, left, right), absolute)
        if op in ("*", "/"):
            if op == "/" and right.constant == 0:
                raise self.fail("division by zero", node, node.at)
            dimension = (
                left.dimension * right.dimension if op == "*" else left.dimension / right.dimension
            )
            return _Info(False, dimension, _fold(op, left, right))
        return self.power(node, left, right)

    def power(self, node: Binary, base: _Info, exponent: _Info) -> _Info:
        if not exponent.dimension.is_dimensionless:
            msg = f"an exponent must be dimensionless, got {exponent.dimension}"
            raise self.fail(msg, node.right)
        if base.dimension.is_dimensionless:
            return _Info(False, DIMENSIONLESS, _fold("^", base, exponent))
        if exponent.constant is None:
            msg = (
                f"the base has the dimension {base.dimension}, so the exponent must be a "
                "constant number"
            )
            raise self.fail(msg, node.right)
        return _Info(False, base.dimension**exponent.constant, _fold("^", base, exponent))

    def call(self, node: Call) -> _Info:
        name = node.function
        args = [self.number(a) for a in node.arguments]
        constants = [a.constant for a in args]
        folded = _apply(name, constants)
        if name in _DIMENSIONLESS_FUNCTIONS:
            (arg,) = args
            if not arg.dimension.is_dimensionless:
                msg = (
                    f"the argument of {name} must be dimensionless, got {arg.dimension} "
                    "(divide by a reference value, as in exp(-t/30[s]))"
                )
                raise self.fail(msg, node.arguments[0])
            return _Info(False, DIMENSIONLESS, folded)
        if name == "sqrt":
            return _Info(False, args[0].dimension ** 0.5, folded)
        if name == "abs":
            return _Info(False, args[0].dimension, folded)
        first = args[0].dimension
        for arg, sub in zip(args[1:], node.arguments[1:], strict=True):
            if arg.dimension != first:
                msg = (
                    f"the arguments of {name} must have the same dimension, got "
                    f"{first} and {arg.dimension}"
                )
                raise self.fail(msg, sub)
        if name == "atan2":
            return _Info(False, DIMENSIONLESS, folded)
        return _Info(False, first, folded, all(a.absolute for a in args))  # min, max

    def table(self, node: Table) -> _Info:
        variable = node.variable
        if variable == TABLE_TIME:
            expected: Dimension | None = TIME_DIMENSION
        elif variable == TIME:
            msg = "the time variable of a table is written time, as in {time: [...], value: [...]}"
            raise ExpressionError(msg)
        else:
            expected = self.scope.dimension_of(variable)
        if expected is None:
            names = ", ".join((TABLE_TIME, *self.scope.coordinates, *dict(self.scope.fields)))
            msg = f"a table cannot be in {variable!r}; it may be in: {names}"
            raise ExpressionError(msg)
        got = node.points[0].dimension
        if got != expected:
            msg = (
                f"the points of a table in {variable} must have the dimension {expected}, "
                f"got {node.points[0]}"
            )
            raise ExpressionError(msg)
        return _Info(False, node.values[0].dimension)

    def warn_absolute(self, node: Binary, left: _Info, right: _Info) -> None:
        """Warn about ``T + 5[degC]`` and ``(difference) - 20[degC]`` (answer 4 of ADR 0015)."""
        if left.dimension != TEMPERATURE:
            return
        suspects: list[Node] = []
        if node.operator == "+" and left.absolute and right.absolute:
            suspects = [n for n in (node.right, node.left) if _absolute_literal(n)]
        elif node.operator == "-" and not left.absolute and _absolute_literal(node.right):
            suspects = [node.right]
        if not suspects:
            return
        literal = suspects[0]
        assert isinstance(literal, Literal)
        written = self.text[literal.start : literal.end]
        number = written.split("[", 1)[0].strip()
        verb = (
            "added to another absolute temperature"
            if node.operator == "+"
            else "subtracted from a temperature difference"
        )
        message = (
            f"{written} is an absolute temperature ({literal.value:g} K) {verb}; "
            f"for a difference write {number}[K] or {number}[delta_{literal.unit}]"
        )
        self.warnings.append(ExpressionWarning(message, self.text, literal.start, literal.end))


def _absolute_literal(node: Node) -> bool:
    return isinstance(node, Literal) and node.absolute


def _fold(op: str, left: _Info, right: _Info) -> float | None:
    """Value of ``left op right`` when both are constant and the result is finite."""
    a, b = left.constant, right.constant
    if a is None or b is None:
        return None
    try:
        value = {
            "+": lambda: a + b,
            "-": lambda: a - b,
            "*": lambda: a * b,
            "/": lambda: a / b,
            "^": lambda: math.pow(a, b),
        }[op]()
    except (ArithmeticError, ValueError):
        return None
    return value if isinstance(value, float | int) and math.isfinite(value) else None


def _apply(name: str, constants: list[float | None]) -> float | None:
    """Value of a function of constants, or ``None``."""
    if any(c is None for c in constants) or name not in _MATH:
        return None
    try:
        value = _MATH[name](*constants)
    except (ArithmeticError, ValueError):
        return None
    return float(value) if math.isfinite(value) else None


def check(expression: Expression, scope: Scope | None = None) -> Checked:
    """Check the dimensions and variables of an expression.

    Parameters
    ----------
    expression : Expression
        The value to check.
    scope : Scope, optional
        Variables it may use; every coordinate and no field by default.

    Returns
    -------
    Checked
        Its dimension, dependences and warnings.

    Raises
    ------
    ExpressionError
        With the column of the problem: unknown variable, coordinate outside
        the model's space, inconsistent dimensions, a condition used as a
        number or the other way round.
    """
    checker = _Checker(expression.text, scope or Scope())
    info = checker.number(expression.root)
    return Checked(info.dimension, expression.depends_on(), tuple(checker.warnings))


def constant_value(expression: Expression) -> float | None:
    """SI value of an expression without variables, or ``None`` if it has any.

    Raises
    ------
    ExpressionError
        As :func:`check`.
    """
    checker = _Checker(expression.text, Scope())
    if isinstance(expression.root, Table):
        return None
    return checker.number(expression.root).constant
