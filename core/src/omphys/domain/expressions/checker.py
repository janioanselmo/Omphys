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

**Weak forms** (ADR 0026, item 8). A scope that lists fields in ``tests`` is
the scope of a weak contribution: there ``test(u)`` (the test function of
``u``, with the dimension of ``u``), ``grad(a)`` (a vector with one entry per
coordinate of the scope, dimension of ``a`` per metre), ``dot(a, b)`` and
``inner(a, b)`` are allowed, and the checker tracks two more things per node:

- its **shape**, scalar or vector: ``+`` and ``-`` need equal shapes, ``*``
  takes at most one vector, ``/`` divides by scalars, ``dot`` takes two
  vectors, ``inner`` two operands of one shape, every other function and
  ``if`` scalars only; the whole expression is a scalar;
- its **degree in the test function**, which proves that the expression is
  linear in it: ``test(u)`` has degree 1, ``*`` and ``dot``/``inner`` add
  degrees (at most 1), the two sides of ``+`` and ``-`` must have the same
  degree (so every additive term holds the test function exactly once), and a
  test function may not appear in a denominator, a power, a function or
  ``if``; the whole expression has degree 1.

``grad`` of a value that reads a field needs that field in ``derivatives``,
as ``diff`` does. ``test`` is refused outside a weak scope.

**Gradients outside weak forms** (ADR 0041). ``grad``, ``dot`` and ``inner``
are also allowed in a scope that lists ``derivatives`` (the coefficients of a
``pde``, region integrals), with the same shape rules; ``norm(a)`` is the
Euclidean norm of a vector (``norm(grad(V))``, the dimension of ``a``) or the
absolute value of a scalar, allowed everywhere (it cannot hold the test
function). The whole expression must be a scalar.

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
    NORM,
    TABLE_TIME,
    TIME,
    VECTOR_FUNCTIONS,
    Binary,
    Call,
    Conditional,
    Dependence,
    Derivative,
    Expression,
    ExternalDatum,
    Literal,
    Node,
    Table,
    TestFunction,
    Unary,
    Variable,
    walk,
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
    "norm": abs,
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
    tests : tuple of str, optional
        Fields whose test function ``test(field)`` may be used: the scope of
        a weak contribution, which must be linear in it (ADR 0026, item 8);
        none by default.
    """

    coordinates: tuple[str, ...] = COORDINATES
    fields: tuple[tuple[str, Dimension], ...] = ()
    derivatives: tuple[str, ...] = ()
    tests: tuple[str, ...] = ()

    @classmethod
    def of(
        cls,
        fields: Mapping[str, Dimension] | Mapping[Identifier, Dimension],
        coordinates: Iterable[str] = COORDINATES,
        derivatives: Iterable[str] = (),
        tests: Iterable[str] = (),
    ) -> Scope:
        """Build a scope from a mapping of field names to dimensions."""
        return cls(
            tuple(coordinates),
            tuple((str(k), v) for k, v in fields.items()),
            tuple(str(d) for d in derivatives),
            tuple(str(t) for t in tests),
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
    shape: int = 0
    """0 for a scalar, else the number of entries of a vector (weak forms)."""
    tests: int = 0
    """Degree in the test function: 0 or 1 (weak forms)."""


@dataclass(slots=True)
class _Checker:
    text: str
    scope: Scope
    warnings: list[ExpressionWarning] = field(default_factory=list)
    known: dict[str, _Info] = field(default_factory=dict)
    """Variables already found in the scope: a long expression repeats a few names."""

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

    def plain(self, node: Node, where: str) -> _Info:
        """Check a scalar number without the test function (arguments, ``if``, ``^``)."""
        return self.require_plain(node, self.number(node), where)

    def require_plain(self, node: Node, info: _Info, where: str) -> _Info:
        """Refuse a vector or the test function where only plain scalars may go."""
        if info.tests:
            test = self.first_test(node)
            msg = (
                f"the test function cannot be inside {where}: a weak contribution must be "
                f"linear in it; write it as a factor, as in ...*test({test})"
            )
            raise self.fail(msg, node)
        if info.shape:
            msg = f"{where} takes scalars, got a vector (use dot or inner to make a scalar)"
            raise self.fail(msg, node)
        return info

    def first_test(self, node: Node) -> str:
        """Name of the field of the first ``test(...)`` under a node."""
        return next((n.field for n in walk(node) if isinstance(n, TestFunction)), "u")

    def weak_only(self, name: str, node: Node) -> None:
        """Refuse a weak-form operator outside the scope of a weak contribution."""
        if name in VECTOR_FUNCTIONS and (self.scope.tests or self.scope.derivatives):
            return  # gradients wherever derivatives are allowed (ADR 0041)
        if name in VECTOR_FUNCTIONS:
            msg = (
                f"{name} is not available here; gradients are available in the coefficients "
                "and weak form of a pde physics and in output.region_integrals and "
                "output.boundary_integrals (ADR 0026, ADR 0041)"
            )
            raise self.fail(msg, node)
        if not self.scope.tests:
            msg = (
                f"{name} is available only in the weak form of a pde physics "
                "(equation.weak or a weak_contribution condition, ADR 0026)"
            )
            raise self.fail(msg, node)

    def test_function(self, node: TestFunction) -> _Info:
        """``test(field)``: the test function, with the dimension of the field."""
        self.weak_only("test", node)
        if node.field not in self.scope.tests:
            allowed = ", ".join(f"test({t})" for t in self.scope.tests)
            msg = f"test({node.field}) is not available here; only {allowed}"
            raise self.fail(msg, node)
        dimension = self.scope.dimension_of(node.field)
        assert dimension is not None  # the scope's tests are among its fields
        return _Info(False, dimension, tests=1)

    def visit(self, node: Node) -> _Info:
        if isinstance(node, Literal):
            return _Info(False, node.dimension, node.value, node.absolute)
        if isinstance(node, Variable):
            return self.variable(node)
        if isinstance(node, ExternalDatum):  # ADR 0053
            return _Info(False, node.dimension, None, node.dimension == TEMPERATURE)
        if isinstance(node, Unary):
            if node.operator == "not":
                self.condition(node.operand)
                return _Info(True)
            operand = self.number(node.operand)
            constant = None if operand.constant is None else -operand.constant
            return _Info(False, operand.dimension, constant, False, operand.shape, operand.tests)
        if isinstance(node, Binary):
            return self.binary(node)
        if isinstance(node, Call):
            return self.call(node)
        if isinstance(node, Derivative):
            return self.derivative(node)
        if isinstance(node, TestFunction):
            return self.test_function(node)
        if isinstance(node, Conditional):
            self.condition(node.condition)
            first = self.plain(node.if_true, "if")
            second = self.plain(node.if_false, "if")
            if first.dimension != second.dimension:
                msg = (
                    f"the two values of if must have the same dimension, got "
                    f"{first.dimension} and {second.dimension}"
                )
                raise self.fail(msg, node.if_false)
            return _Info(False, first.dimension, None, first.absolute and second.absolute)
        return self.table(node)

    def variable(self, node: Variable) -> _Info:
        if (known := self.known.get(node.name)) is not None:
            return known
        dimension = self.scope.dimension_of(node.name)
        if dimension is not None:
            is_field = node.name not in self.scope.coordinates and node.name != TIME
            info = _Info(False, dimension, None, is_field and dimension == TEMPERATURE)
            self.known[node.name] = info
            return info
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
                    "coefficients of a pde physics (ADR 0026)"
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
        if op in ("<", "<=", ">", ">="):
            left = self.plain(node.left, "a comparison")
            right = self.plain(node.right, "a comparison")
        else:
            left = self.number(node.left)
            right = self.number(node.right)
        if op in ("+", "-") and left.shape != right.shape:
            verb = "add" if op == "+" else "subtract"
            msg = f"cannot {verb} a {_shape(left)} and a {_shape(right)}"
            raise self.fail(msg, node, node.at)
        if op in ("+", "-") and left.tests != right.tests:
            test = self.first_test(node)
            msg = (
                f"every term of a weak contribution must hold test({test}) once: one side "
                f"of this {op} has it and the other has not"
            )
            raise self.fail(msg, node, node.at)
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
            folded = _fold(op, left, right)
            return _Info(False, left.dimension, folded, absolute, left.shape, left.tests)
        if op in ("*", "/"):
            if op == "/" and right.constant == 0:
                raise self.fail("division by zero", node, node.at)
            if op == "/" and right.tests:
                msg = "the test function cannot be in a denominator"
                raise self.fail(msg, node.right)
            if op == "/" and right.shape:
                raise self.fail("cannot divide by a vector", node.right)
            if left.shape and right.shape:
                msg = "cannot multiply two vectors; use dot(a, b) or inner(a, b)"
                raise self.fail(msg, node, node.at)
            if left.tests + right.tests > 1:
                test = self.first_test(node)
                msg = (
                    f"a weak contribution must be linear in test({test}), but this product "
                    "multiplies it by itself"
                )
                raise self.fail(msg, node, node.at)
            dimension = (
                left.dimension * right.dimension if op == "*" else left.dimension / right.dimension
            )
            shape, tests = max(left.shape, right.shape), left.tests + right.tests
            return _Info(False, dimension, _fold(op, left, right), False, shape, tests)
        for side, info in ((node.left, left), (node.right, right)):
            self.require_plain(side, info, "a power")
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

    def vector_call(self, node: Call) -> _Info:
        """``grad(a)``, ``dot(a, b)`` and ``inner(a, b)`` in a weak contribution."""
        name = node.function
        self.weak_only(name, node)
        args = [self.number(a) for a in node.arguments]
        if name == "grad":
            (arg,) = args
            if arg.shape:
                raise self.fail("grad takes a scalar, got a vector", node.arguments[0])
            self.check_gradient(node.arguments[0])
            n = len(self.scope.coordinates)
            return _Info(False, arg.dimension / LENGTH, None, False, n, arg.tests)
        first, second = args
        if name == "dot" and not (first.shape and second.shape):
            sub = node.arguments[0] if not first.shape else node.arguments[1]
            raise self.fail("dot takes two vectors, such as grad(u); got a scalar", sub)
        if first.shape != second.shape:
            msg = f"{name} takes two operands of one shape, got a {_shape(first)} and a "
            raise self.fail(msg + _shape(second), node)
        if first.tests + second.tests > 1:
            test = self.first_test(node)
            msg = f"a weak contribution must be linear in test({test}); {name} has it twice"
            raise self.fail(msg, node)
        dimension = first.dimension * second.dimension
        return _Info(False, dimension, None, False, 0, first.tests + second.tests)

    def check_gradient(self, node: Node) -> None:
        """Refuse ``grad`` of a derivative, or of a field whose derivatives are not allowed."""
        for sub in walk(node):
            if isinstance(sub, Derivative) or (
                isinstance(sub, Call) and sub.function in VECTOR_FUNCTIONS
            ):
                msg = "grad of a derivative (a second derivative) is not available"
                raise self.fail(msg, sub)
            if (
                isinstance(sub, Variable)
                and sub.name not in self.scope.coordinates
                and sub.name != TIME
                and sub.name not in self.scope.derivatives
            ):
                allowed = ", ".join(self.scope.derivatives) or "none"
                msg = f"grad of {sub.name!r} is not allowed here; only of: {allowed}"
                raise self.fail(msg, sub)

    def call(self, node: Call) -> _Info:
        name = node.function
        if name in VECTOR_FUNCTIONS:
            return self.vector_call(node)
        if name == NORM:
            (argument,) = node.arguments
            info = self.number(argument)
            if info.tests:
                msg = (
                    "the test function cannot be inside norm: a weak contribution is linear in it"
                )
                raise self.fail(msg, argument)
            constant = None if info.shape or info.constant is None else abs(info.constant)
            return _Info(False, info.dimension, constant)
        args = [self.plain(a, name) for a in node.arguments]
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


def _shape(info: _Info) -> str:
    return f"vector of {info.shape}" if info.shape else "scalar"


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


def _relevant(expression: Expression, scope: Scope) -> Scope:
    """Return the part of a scope that decides the outcome of a check that passes.

    The names the expression mentions, so that scopes that differ only in others give
    one key. A vector function also depends on how many coordinates there are and on
    which derivatives are allowed: then it is the whole scope.
    """
    reading = expression.reading
    if reading.vectors:
        return scope
    names = {*reading.variables, *reading.tests}
    along = {coordinate for _, coordinate in reading.derivatives}
    of = {name for name, _ in reading.derivatives}
    fields = dict(scope.fields)
    return Scope(
        tuple(c for c in COORDINATES if c in scope.coordinates and (c in names or c in along)),
        tuple((name, fields[name]) for name in sorted(names) if name in fields),
        tuple(sorted(of.intersection(scope.derivatives))),
        scope.tests,
    )


def check(expression: Expression, scope: Scope | None = None) -> Checked:
    """Check the dimensions and variables of an expression.

    A check that passes is kept with the expression, which is immutable, and is not
    repeated for a scope that gives the names it mentions the same meaning. One that
    fails is repeated, since its message may list the whole scope.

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
    scope = scope or Scope()
    key = _relevant(expression, scope)
    passed: Checked | None = expression._checks.get(key)
    if passed is None:
        passed = expression._checks[key] = _check(expression, scope)
    return passed


def _check(expression: Expression, scope: Scope) -> Checked:
    """Visit the whole tree (:func:`check`)."""
    checker = _Checker(expression.text, scope)
    info = checker.number(expression.root)
    if scope.tests:  # a weak contribution (ADR 0026, item 8)
        if info.shape:
            msg = "a weak contribution is a scalar, got a vector; use dot(a, b) or inner(a, b)"
            raise ExpressionError(msg, expression.text, 0, len(expression.text))
        if not info.tests:
            listed = " or ".join(f"test({t})" for t in scope.tests)
            msg = (
                f"a weak contribution must hold the test function {listed} in every term, as "
                f"in -inner(grad({scope.tests[0]}), grad(test({scope.tests[0]})))"
            )
            raise ExpressionError(msg, expression.text, 0, len(expression.text))
    elif info.shape:
        msg = "the value is a vector; make a scalar with norm(a), dot(a, b) or inner(a, b)"
        raise ExpressionError(msg, expression.text, 0, len(expression.text))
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
