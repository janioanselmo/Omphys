"""Model parameters: named constant quantities, referred to across the model file (ADR 0031).

A model declares ``parameters: {k: 14.9 W/(m*K), L: 10 cm}``. A value of the
file refers to them as ``$k`` (the parameter alone) or ``$(L/10)`` (a constant
expression of parameters, in the language of ADR 0015); an expression
(``{expression: "..."}``) uses them by their bare names. A parameter may be
defined from earlier ones (``A: $(L^2)``).

This module holds the rules on the names and the text substitution; the walk
over the document lives in the application layer.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass

from omphys.domain.expressions import (
    CONSTANTS,
    COORDINATES,
    DIFF,
    FUNCTIONS,
    TABLE_TIME,
    TIME,
    Binary,
    Call,
    Conditional,
    Expression,
    ExpressionError,
    Literal,
    Node,
    Unary,
    Variable,
    check,
    constant_value,
)
from omphys.domain.expressions.parser import COMPARISONS, KEYWORDS, tokenize
from omphys.domain.shared import (
    Dimension,
    InvariantViolationError,
    Quantity,
    angle_power,
    si_symbol,
)

PARAMETER_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
"""A parameter name: a name of the expression language."""

MAX_PARAMETER_NAME_LENGTH = 64

RESERVED_NAMES = frozenset(
    (*COORDINATES, TIME, TABLE_TIME, *CONSTANTS, *FUNCTIONS, DIFF, *KEYWORDS)
)
"""Names an expression already gives a meaning to; no parameter may take them."""

REFERENCE = re.compile(r"^\s*\$(?:(?P<name>[A-Za-z_][A-Za-z0-9_]*)|\((?P<expression>.*)\))\s*$")
"""``$name`` or ``$(expression)``, the whole of a value."""


def check_parameter_name(name: str) -> str:
    """Return ``name`` if it can name a parameter; raise otherwise.

    Raises
    ------
    InvariantViolationError
        If the name is malformed, too long or taken by the expression
        language (coordinates, ``t``, ``pi``, function names, ``and``...).
    """
    if len(name) > MAX_PARAMETER_NAME_LENGTH:
        msg = f"parameter name {name!r} is longer than {MAX_PARAMETER_NAME_LENGTH} characters"
        raise InvariantViolationError(msg)
    if not PARAMETER_NAME.match(name):
        msg = (
            f"invalid parameter name {name!r}: start with a letter or '_' and use only "
            "letters, digits and '_'"
        )
        raise InvariantViolationError(msg)
    if name in RESERVED_NAMES:
        msg = (
            f"{name!r} cannot name a parameter: the expression language uses it "
            "(coordinates, t, time, pi, functions and and/or/not)"
        )
        raise InvariantViolationError(msg)
    return name


@dataclass(frozen=True, slots=True)
class ModelParameter:
    """A named constant of the model.

    Parameters
    ----------
    name : str
        See :func:`check_parameter_name`.
    value : Quantity
        Its value, in SI.

    Raises
    ------
    InvariantViolationError
        If the name is not valid.
    """

    name: str
    value: Quantity

    def __post_init__(self) -> None:
        """Validate the name."""
        check_parameter_name(self.name)


def literal(value: Quantity) -> str:
    """Return an expression literal for ``value``, e.g. ``(0.1[m])`` or ``(3.0)``.

    The value is written in SI with its full precision (``repr``), so the
    expression reads back the same number.
    """
    number = repr(value.si_value)
    if value.is_dimensionless:
        return f"({number})"
    return f"({number}[{si_symbol(value.si_unit)}])"


def quantity_text(value: Quantity) -> str | int | float:
    """Return how a parameter is written into a value of the model file.

    A dimensionless value becomes a number (an ``int`` when it is a whole
    number, for counts such as ``points`` or ``modes``); any other the text
    ``"<SI value> <SI unit>"``, which :meth:`Quantity.parse` reads back exactly.
    An angle keeps its unit (``"0.5 rad"``).
    """
    if value.is_dimensionless:
        v = value.si_value
        return int(v) if v.is_integer() and abs(v) < 2**53 else v
    return f"{value.si_value!r} {si_symbol(value.si_unit)}"


def substitute(text: str, values: Mapping[str, Quantity]) -> str:
    """Replace every parameter name in an expression by its value as a literal.

    Only bare names that are parameters change; units in brackets, functions,
    coordinates, ``t`` and field names stay. The result has the same tokens
    otherwise, so it parses to the same tree with the values folded in.

    Raises
    ------
    ExpressionError
        If the text cannot be split into tokens, or takes a parameter that is an angle for a
        number of degrees (``a + 30``, ``a*pi/180``).
    """
    pieces: list[str] = []
    position = 0
    tokens = tokenize(text)
    angles = {name: angle_power(value.si_unit) for name, value in values.items()}
    if any(token.kind == "name" and angles.get(token.text) for token in tokens):
        _check_angles(Expression.parse(text).root, text, values, angles)
    for token in tokens:
        if token.kind == "name" and token.text in values:
            pieces.append(text[position : token.start])
            pieces.append(literal(values[token.text]))
            position = token.end
    pieces.append(text[position:])
    return "".join(pieces)


def evaluate(text: str, values: Mapping[str, Quantity]) -> Quantity:
    """Value of a constant expression of parameters, as in ``$(L/10)``.

    Parameters
    ----------
    text : str
        The expression between the parentheses.
    values : mapping of str to Quantity
        The parameters it may use.

    Returns
    -------
    Quantity
        The value, in SI; in rad when it is an angle, as ``$(a/2)`` with ``a`` in degrees.

    Raises
    ------
    ExpressionError
        If it uses a name that is not a parameter (coordinates, ``t`` and
        fields included: the value must be a constant), is malformed, its
        units do not agree, or it takes an angle for a number of degrees.
    """
    for token in tokenize(text):
        if token.kind != "name" or token.text in values or token.text in RESERVED_NAMES:
            if token.kind == "name" and token.text in (*COORDINATES, TIME, TABLE_TIME):
                msg = (
                    f"{token.text!r} cannot be used here: a $(...) value is a constant, "
                    "made of parameters, numbers and units"
                )
                raise ExpressionError(msg, text, token.start, token.end)
            continue
        known = ", ".join(values) or "none"
        msg = f"unknown parameter {token.text!r}; parameters: {known}"
        raise ExpressionError(msg, text, token.start, token.end)
    expression = Expression.parse(substitute(text, values))
    dimension = check(expression).dimension
    value = constant_value(expression)
    if value is None or not math.isfinite(value):
        msg = "the value is not a finite constant"
        raise ExpressionError(msg, text)
    root = Expression.parse(text).root
    angles = {name: angle_power(known.si_unit) for name, known in values.items()}
    _check_angles(root, text, values, angles)
    if dimension.is_dimensionless and _is_angle(root, values, angles):
        return Quantity.of(value, "rad")
    return _quantity(value, dimension)


def _quantity(value: float, dimension: Dimension) -> Quantity:
    """Return a quantity of SI ``value`` and ``dimension``."""
    if dimension.is_dimensionless:
        return Quantity.dimensionless(value)
    return Quantity.of(value, dimension.base_units())


def angle_of(text: str, values: Mapping[str, Quantity], angles: Mapping[str, float]) -> float:
    """Return the power of the angle in a constant expression: 1 for ``2*w``, ``w`` in rad/s.

    The value itself has none: an angle has no dimension, so ``w*r`` is a speed, and ``2*w``
    passes for a frequency in Hz, 2 pi too high. Zero for a product with 2 pi or pi, as
    ``w/(2*pi)`` and ``w/6.2832``: it converts the angle.

    Parameters
    ----------
    text : str
        The expression between the parentheses, one that :func:`evaluate` takes.
    values : mapping of str to Quantity
        The parameters.
    angles : mapping of str to float
        The power of the angle in each of them.
    """
    return _angle(Expression.parse(text).root, values, angles)


def radians_of(text: str, values: Mapping[str, Quantity], radians: Mapping[str, float]) -> float:
    """Return the power of the radian in a number: 1 for ``pi/4``, 0 for ``180/pi*atan2(1, 2)``.

    For the places that read a bare number in degrees. As :func:`angle_of`, but pi and the
    result of ``atan2`` count as radians, and ``180/pi`` takes them away.

    Parameters
    ----------
    text : str
        The expression between the parentheses, one that :func:`evaluate` takes.
    values : mapping of str to Quantity
        The parameters.
    radians : mapping of str to float
        The power of the radian in each of them.
    """
    return _angle(Expression.parse(text).root, values, radians, count_pi=True)


def _pi_power(value: float) -> int:
    """Return 1 for pi, 2 pi and pi/180, as anybody would round them, -1 for one over them."""
    for known in (math.pi, 2 * math.pi, math.pi / 180):
        if math.isclose(abs(value), known, rel_tol=5e-3):
            return 1
        if math.isclose(abs(value), 1 / known, rel_tol=5e-3):
            return -1
    return 0


def _parts(node: Node) -> tuple[Node, ...]:
    if isinstance(node, Unary):
        return (node.operand,)
    if isinstance(node, Binary):
        return node.left, node.right
    if isinstance(node, Call):
        return node.arguments
    if isinstance(node, Conditional):
        return node.condition, node.if_true, node.if_false
    return ()


def _factors(node: Node) -> Iterator[Node]:
    """Give the factors of a product, those of its powers included."""
    if isinstance(node, Unary):
        yield from _factors(node.operand)
    elif isinstance(node, Binary) and node.operator in ("*", "/"):
        yield from _factors(node.left)
        yield from _factors(node.right)
    elif isinstance(node, Binary) and node.operator == "^":
        yield from _factors(node.left)
    else:
        yield node


def _plain(node: Node, values: Mapping[str, Quantity]) -> float | None:
    """Return the value of a leaf that is a number without a unit."""
    if isinstance(node, Literal) and not node.unit:
        return node.value
    if isinstance(node, Variable) and node.name in values and values[node.name].is_dimensionless:
        return values[node.name].si_value
    return None


def _is_pi(value: float) -> bool:
    """Whether a number is pi or 2 pi, or one over them, and not ``180/pi``."""
    return _pi_power(value) != 0 and not _converts_degrees(value)


def _converts_degrees(value: float) -> bool:
    return any(
        math.isclose(abs(value), known, rel_tol=5e-3) for known in (math.pi / 180, 180 / math.pi)
    )


def _has_pi(node: Node, values: Mapping[str, Quantity]) -> bool:
    """Whether a factor of a product is pi or 2 pi, or one over them."""
    numbers = (_plain(factor, values) for factor in _factors(node))
    return any(number is not None and _is_pi(number) for number in numbers)


def _angle(
    node: Node,
    values: Mapping[str, Quantity],
    angles: Mapping[str, float],
    *,
    count_pi: bool = False,
) -> float:
    """Return the power of the angle; pi in a product cancels it, or counts as one."""

    def of(part: Node) -> float:
        return _angle(part, values, angles, count_pi=count_pi)

    if isinstance(node, Literal | Variable):
        number = _plain(node, values) if count_pi else None
        if number is not None and _pi_power(number):
            return _pi_power(number)
        if isinstance(node, Variable):
            return angles.get(node.name, 0.0)
        return angle_power(node.unit) if node.unit else 0.0
    if isinstance(node, Unary):
        return of(node.operand)
    if isinstance(node, Conditional):
        return _either(of(part) for part in (node.if_true, node.if_false))
    if isinstance(node, Binary):
        if node.operator in ("*", "/"):
            if not count_pi and _has_pi(node, values):
                return 0.0
            left, right = of(node.left), of(node.right)
            return left + right if node.operator == "*" else left - right
        if node.operator == "^":
            power = _number(node.right, values)
            return of(node.left) * power if power is not None else 0.0
        return _either((of(node.left), of(node.right)))
    if isinstance(node, Call):
        if node.function == "sqrt":
            return of(node.arguments[0]) / 2
        if node.function in ("abs", "min", "max"):
            return _either(of(part) for part in node.arguments)
        return 1.0 if count_pi and node.function == "atan2" else 0.0
    return 0.0


def _is_angle(node: Node, values: Mapping[str, Quantity], angles: Mapping[str, float]) -> bool:
    """Whether a part is an angle made of angles: ``2*a``, but not ``w*L/v`` with w in rad/s.

    The second has the angle too, but it is a number to whoever writes it (Strouhal, Womersley).
    """
    return _angle(node, values, angles) == 1 and _holds_angle(node, values)


def _holds_angle(node: Node, values: Mapping[str, Quantity]) -> bool:
    if isinstance(node, Literal):
        return bool(node.unit) and node.dimension.is_dimensionless and angle_power(node.unit) != 0
    if isinstance(node, Variable):
        value = values.get(node.name)
        return (
            value is not None
            and value.dimension.is_dimensionless
            and angle_power(value.si_unit) != 0
        )
    return any(_holds_angle(part, values) for part in _parts(node))


def _converts(factors: Iterable[Node], values: Mapping[str, Quantity]) -> bool:
    """Whether factors turn degrees into radians, or back: ``pi/180``, ``2*pi/360``, ``57.3``."""
    numbers = [abs(n) for factor in factors if (n := _plain(factor, values)) is not None]
    if any(_converts_degrees(n) for n in numbers):
        return True
    return any(n in (180, 360) for n in numbers) and any(_is_pi(n) for n in numbers)


def _is_bare(node: Node, values: Mapping[str, Quantity]) -> bool:
    """Whether a part is a plain number other than zero, without pi: ``30`` or ``2*n``."""
    if isinstance(node, Unary | Binary):
        return not _has_pi(node, values) and all(_is_bare(p, values) for p in _parts(node))
    number = _plain(node, values)
    return bool(number) and not _is_pi(number or 0.0)


def _check_angles(
    node: Node, text: str, values: Mapping[str, Quantity], angles: Mapping[str, float]
) -> None:
    """Refuse what only makes sense with an angle in degrees: here every angle is in rad.

    That is an angle added to, or compared with, a plain number (``a + 30``), and one
    converted by hand (``a*pi/180``).
    """
    if isinstance(node, Binary) and node.operator in ("*", "/"):
        factors = list(_factors(node))
        if sum(_is_angle(f, values, angles) for f in factors) == 1 and _converts(factors, values):
            msg = (
                "an angle needs no conversion, its unit is known: write it alone, "
                "or divide it by 1[deg] for its number of degrees"
            )
            raise ExpressionError(msg, text, node.start, node.end)
    parts: tuple[Node, ...] = ()
    if isinstance(node, Binary) and node.operator in ("+", "-", *COMPARISONS):
        parts = _parts(node)
    elif isinstance(node, Call) and node.function in ("min", "max"):
        parts = node.arguments
    elif isinstance(node, Conditional):
        parts = node.if_true, node.if_false
    bare = next((part for part in parts if _is_bare(part, values)), None)
    if bare is not None and any(_is_angle(part, values, angles) for part in parts):
        msg = "an angle and a number without a unit: write the unit of the number, as in 30[deg]"
        raise ExpressionError(msg, text, bare.start, bare.end)
    for part in _parts(node):
        _check_angles(part, text, values, angles)


def _number(node: Node, values: Mapping[str, Quantity]) -> float | None:
    """Return the value of an exponent that is a number or a parameter, with its sign."""
    if isinstance(node, Unary):
        value = _number(node.operand, values)
        return -value if value is not None else None
    if isinstance(node, Variable):
        return values[node.name].si_value if node.name in values else None
    return node.value if isinstance(node, Literal) else None


def _either(powers: Iterable[float]) -> float:
    """Return the power of the terms of a sum: that of the first that has an angle."""
    return next((power for power in powers if power), 0.0)
