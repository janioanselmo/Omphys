"""Translation of domain expressions and tables into UFL (ADR 0015).

The domain parses and checks an :class:`~omphys.domain.expressions.Expression`
(units, variables, dependences); here its tree becomes a UFL expression in SI
units: literals are numbers (already in SI), coordinates are components of
``ufl.SpatialCoordinate`` (in m, as the mesh is), ``t`` is the time constant of
the context and fields are the UFL objects the formulation gives (usually the
unknown function); ``diff(u, x)`` is the component of ``ufl.grad(u)`` along that
coordinate (on axisymmetric models ``r`` and ``z`` are mesh x and y). In a weak
contribution (ADR 0026, item 8) ``test(u)`` is the UFL test function the
formulation gives and ``grad``, ``dot`` and ``inner`` are UFL's. Because
time enters only through that constant, the θ scheme evaluates the result at
the instants it needs (``ufl.replace``), and UFL differentiates field-dependent
values for Newton's Jacobian. ufl is imported inside the functions.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import (
    TABLE_TIME,
    TIME,
    Binary,
    Call,
    Conditional,
    Derivative,
    Expression,
    ExternalDatum,
    Interpolation,
    Literal,
    Node,
    Table,
    TestFunction,
    Unary,
    Variable,
)
from omphys.domain.property_needs import open_table_refusal
from omphys.domain.shared import Quantity


class TableLike(Protocol):
    """Points and values of a table, as :class:`Table` and ``TabulatedModel`` have them."""

    @property
    def points(self) -> tuple[Quantity, ...]:
        """Values of the variable, strictly increasing."""
        ...

    @property
    def values(self) -> tuple[Quantity, ...]:
        """Values at the points."""
        ...


def interpolate_table(
    table: TableLike, x: Any, interpolation: Interpolation = Interpolation.LINEAR
) -> Any:
    """UFL expression of a table in ``x``, held constant outside its points.

    Parameters
    ----------
    table : TableLike
        The table (an expression :class:`Table` or a material ``TabulatedModel``);
        points and values are used in SI units.
    x : Any
        UFL expression of the variable, in SI units.
    interpolation : Interpolation, optional
        ``LINEAR`` (straight lines between points, the default) or ``PREVIOUS``
        (the value of the last point at or before ``x``).
    """
    xs = [point.si_value for point in table.points]
    ys = [value.si_value for value in table.values]
    pieces: list[Any] = [ys[0]]
    for i in range(len(xs) - 1):
        if interpolation is Interpolation.PREVIOUS:
            pieces.append(ys[i])
        else:
            slope = (ys[i + 1] - ys[i]) / (xs[i + 1] - xs[i])
            pieces.append(ys[i] + slope * (x - xs[i]))
    return _by_interval(x, xs, [*pieces, ys[-1]])


def _by_interval(x: Any, knots: Sequence[float], pieces: Sequence[Any]) -> Any:
    """UFL expression equal to ``pieces[i]`` for ``knots[i - 1] <= x < knots[i]``.

    There is one piece more than knots: the first is for ``x`` below them all, the last from
    the last knot on. The conditions form a balanced tree, whose depth grows as the logarithm
    of the number of pieces: UFL differentiates by recursion, and a chain of 200 conditions
    exceeds the recursion limit of Python. Each ``x`` gets the same piece as with a chain, so the
    value and the derivative are the same to the last bit.
    """
    import ufl

    def between(first: int, last: int) -> Any:
        if first == last:
            return pieces[first]
        middle = (first + last) // 2
        return ufl.conditional(
            ufl.lt(x, knots[middle]), between(first, middle), between(middle + 1, last)
        )

    return between(0, len(pieces) - 1)


TableFactor = float | TableLike
"""A factor of :func:`table_product_integral`: a constant (SI) or a table in the variable."""


def _table_value(points: Sequence[float], values: Sequence[float], x: float) -> float:
    """Linear interpolation of a table at ``x``, held constant outside its points."""
    if x <= points[0]:
        return values[0]
    if x >= points[-1]:
        return values[-1]
    for i in range(len(points) - 1):
        if x <= points[i + 1]:
            weight = (x - points[i]) / (points[i + 1] - points[i])
            return values[i] + weight * (values[i + 1] - values[i])
    return values[-1]  # pragma: no cover - the loop returns


def _multiply(p: Sequence[float], q: Sequence[float]) -> list[float]:
    """Coefficients (lowest degree first) of the product of two polynomials."""
    result = [0.0] * (len(p) + len(q) - 1)
    for i, a in enumerate(p):
        for j, b in enumerate(q):
            result[i + j] += a * b
    return result


def _horner(coefficients: Sequence[float], s: float) -> float:
    """Value of a polynomial (lowest degree first) at ``s``."""
    result = 0.0
    for c in reversed(coefficients):
        result = result * s + c
    return result


@dataclass(frozen=True, slots=True)
class PiecewisePolynomial:
    r"""A piecewise polynomial in one variable, as :func:`table_product_integral` builds it.

    With knots :math:`x_0 < \dots < x_n` there are :math:`n + 2` pieces: below
    :math:`x_0`, one per interval :math:`[x_{i-1}, x_i)` and from :math:`x_n` on.
    Piece ``k`` is :math:`\sum_j c_{kj} (x - o_k)^j` with the origin
    :math:`o_k` of :attr:`origins`. Without knots there is one piece.

    Parameters
    ----------
    knots : tuple of float
        Where the pieces change, strictly increasing (SI units).
    origins : tuple of float
        Origin of each piece's variable ``s = x - origin``.
    pieces : tuple of tuple of float
        Coefficients of each piece in ``s``, lowest degree first.
    """

    knots: tuple[float, ...]
    origins: tuple[float, ...]
    pieces: tuple[tuple[float, ...], ...]

    def piece(self, x: float) -> int:
        """Index of the piece that holds ``x`` (a knot belongs to the piece on its right)."""
        for i, knot in enumerate(self.knots):
            if x < knot:
                return i
        return len(self.knots)

    def __call__(self, x: float) -> float:
        """Value at ``x``."""
        k = self.piece(x)
        return _horner(self.pieces[k], x - self.origins[k])


def table_product_integral(
    factors: Sequence[TableFactor], reference: float
) -> PiecewisePolynomial:
    r"""Exact antiderivative of a product of tables, zero at ``reference`` (ADR 0024).

    Each factor is a constant or a table, linear between its points and held
    constant outside them (as :func:`interpolate_table` evaluates it). The
    product is a polynomial on each interval between the union of the points,
    so its antiderivative :math:`H(x) = \int_{x_{ref}}^{x} \prod_i f_i(s) \, ds`
    is a polynomial of one degree more there (cubic for two tables). Outside
    the points every factor is constant and :math:`H` is linear. :math:`H` is
    continuous with a continuous derivative, the product itself.

    Parameters
    ----------
    factors : sequence of float or TableLike
        The factors: constants and tables, all in the same variable, in SI units.
    reference : float
        Where :math:`H` vanishes, in SI units of the variable.

    Returns
    -------
    PiecewisePolynomial
        :math:`H`, with the union of the table points as knots.
    """
    tables = [
        ([p.si_value for p in f.points], [v.si_value for v in f.values])
        for f in factors
        if not isinstance(f, float | int)
    ]
    constant = 1.0
    for f in factors:
        if isinstance(f, float | int):
            constant *= float(f)
    knots = sorted({x for points, _ in tables for x in points})
    if not knots:
        return PiecewisePolynomial((), (reference,), ((0.0, constant),))

    def linear(start: float, end: float | None) -> list[float]:
        """Product on [start, end] (constant beyond the last knot) as a polynomial in s."""
        product = [constant]
        for points, values in tables:
            low = _table_value(points, values, start)
            slope = (
                0.0 if end is None else (_table_value(points, values, end) - low) / (end - start)
            )
            product = _multiply(product, [low, slope])
        return product

    def antiderivative(product: Sequence[float], at_origin: float) -> tuple[float, ...]:
        return (at_origin, *(c / (j + 1) for j, c in enumerate(product)))

    below = linear(knots[0], None)[:1]  # constant: every table is at its first value
    origins = [knots[0]]
    pieces = [antiderivative(below, 0.0)]
    value = 0.0  # H(knots[i]) with H(knots[0]) = 0 for now
    for start, end in itertools.pairwise(knots):
        piece = antiderivative(linear(start, end), value)
        origins.append(start)
        pieces.append(piece)
        value = _horner(piece, end - start)
    origins.append(knots[-1])
    pieces.append(antiderivative(linear(knots[-1], None)[:1], value))
    shifted = PiecewisePolynomial(tuple(knots), tuple(origins), tuple(pieces))
    offset = shifted(reference)
    return PiecewisePolynomial(
        shifted.knots,
        shifted.origins,
        tuple((p[0] - offset, *p[1:]) for p in shifted.pieces),
    )


def integrate_table_product(factors: Sequence[TableFactor], x: Any, reference: float) -> Any:
    """UFL expression of :func:`table_product_integral` in ``x`` (SI units).

    Conditions on the polynomial pieces, with the structure of
    :func:`interpolate_table`; UFL differentiates it branch by branch, so
    its derivative in ``x`` is the product of the interpolated tables.
    """
    h = table_product_integral(factors, reference)

    def piece(k: int) -> Any:
        s = x - h.origins[k]
        result: Any = h.pieces[k][-1]
        for c in reversed(h.pieces[k][:-1]):
            result = result * s + c
        return result

    return _by_interval(x, h.knots, [piece(k) for k in range(len(h.knots) + 1)])


def _functions() -> dict[str, Callable[..., Any]]:
    """UFL counterparts of the built-in functions (``if`` is a :class:`Conditional`)."""
    import ufl

    def fold(pick: Callable[[Any, Any], Any]) -> Callable[..., Any]:
        def apply(*args: Any) -> Any:
            result = args[0]
            for arg in args[1:]:
                result = pick(result, arg)
            return result

        return apply

    return {
        "min": fold(ufl.min_value),
        "max": fold(ufl.max_value),
        "abs": abs,
        "sqrt": ufl.sqrt,
        "exp": ufl.exp,
        "log": ufl.ln,
        "sin": ufl.sin,
        "cos": ufl.cos,
        "tan": ufl.tan,
        "tanh": tanh,
        "atan2": ufl.atan2,
        "grad": ufl.grad,
        "dot": ufl.dot,
        "inner": ufl.inner,
        "norm": _norm,
    }


TANH_ONE = 300.0
"""Argument beyond which :func:`tanh` is its limit; in double precision it is so from 20 on."""


def tanh(value: Any) -> Any:
    """Hyperbolic tangent of a UFL scalar, with a derivative at any argument.

    UFL differentiates it by a quotient of hyperbolic cosines, which overflow: beyond an argument
    of about 710 the derivative is ``inf/inf``, not a number, and Newton's method stops.
    """
    import ufl

    return ufl.conditional(ufl.lt(abs(value), TANH_ONE), ufl.tanh(value), ufl.sign(value))


def _norm(value: Any) -> Any:
    """Euclidean norm of a UFL vector, absolute value of a scalar (ADR 0041).

    ``sqrt(inner(v, v))`` where ``v`` is not zero, and 0 where it is (ADR 0045):
    the same value, but UFL's derivative is then the subgradient 0 at ``v = 0``
    instead of ``0/0``, so Newton's method can start from a uniform field
    (a conductivity that reads ``norm(grad(V))``). Near ``v = 0`` the derivative
    is still large; a model that needs a smooth one writes
    ``sqrt(dot(v, v) + e^2)``.
    """
    import ufl

    if ufl.shape(value):
        square = ufl.inner(value, value)
        return ufl.conditional(ufl.gt(square, 0), ufl.sqrt(square), 0)
    return abs(value)


@dataclass(frozen=True, slots=True)
class UflScope:
    """The UFL objects an expression's variables stand for.

    Parameters
    ----------
    coordinates : Mapping[str, Any]
        Coordinate names of the model's space (``x``, ``y``, ``z``, or ``r``,
        ``z`` on axisymmetric models) to components of the spatial coordinate, in m.
    time : Any
        The time, in s (a dolfinx constant).
    fields : Mapping[str, Any]
        Solved fields by name, in SI units.
    tests : Mapping[str, Any], optional
        Test functions by field name, for ``test(field)`` in a weak
        contribution (ADR 0026, item 8); none by default.
    """

    coordinates: Mapping[str, Any]
    time: Any
    fields: Mapping[str, Any]
    tests: Mapping[str, Any] = field(default_factory=dict)

    def variable(self, name: str) -> Any:
        """UFL object of a variable.

        Raises
        ------
        SimulationError
            If the name is not available (a field the caller did not give).
        """
        if name in (TIME, TABLE_TIME):
            return self.time
        if name in self.coordinates:
            return self.coordinates[name]
        if name in self.fields:
            return self.fields[name]
        known = ", ".join((*self.coordinates, TIME, *self.fields))
        msg = f"the value depends on {name}, which is not available here (available: {known})"
        raise SimulationError(msg)

    def test(self, name: str) -> Any:
        """UFL test function of a field, for ``test(name)``.

        Raises
        ------
        SimulationError
            If the formulation gave no test function for that field.
        """
        if name not in self.tests:
            known = ", ".join(self.tests) or "none"
            msg = f"test({name}) is not available here (test functions: {known})"
            raise SimulationError(msg)
        return self.tests[name]

    def derivative(self, name: str, coordinate: str) -> Any:
        """UFL partial derivative of a field along a coordinate of the space.

        Raises
        ------
        SimulationError
            If the field is not available, or the coordinate is not one of the space.
        """
        import ufl

        if name not in self.fields:
            known = ", ".join(self.fields) or "none"
            msg = f"diff({name}, {coordinate}): {name} is not available here (fields: {known})"
            raise SimulationError(msg)
        names = list(self.coordinates)
        if coordinate not in names:
            msg = f"diff({name}, {coordinate}): coordinates here are {', '.join(names)}"
            raise SimulationError(msg)
        return ufl.grad(self.fields[name])[names.index(coordinate)]


_COMPARISONS = ("<", "<=", ">", ">=")


def to_ufl(expression: Expression, scope: UflScope) -> Any:
    """Translate an expression (or a table) into a UFL expression in SI units.

    Raises
    ------
    SimulationError
        If it uses a field not in ``scope``, or is a table in space or a field
        that refuses extrapolation (only time tables may: the model validation
        checks that they cover every solved instant).
    """
    import ufl

    functions = _functions()
    comparisons: dict[str, Callable[[Any, Any], Any]] = {
        "<": ufl.lt,
        "<=": ufl.le,
        ">": ufl.gt,
        ">=": ufl.ge,
    }

    def visit(node: Node) -> Any:
        if isinstance(node, Literal):
            return node.value
        if isinstance(node, Variable | ExternalDatum):
            return scope.variable(node.name)
        if isinstance(node, Unary):
            operand = visit(node.operand)
            return ufl.Not(operand) if node.operator == "not" else -operand
        if isinstance(node, Binary):
            return binary(node)
        if isinstance(node, Call):
            arguments: Sequence[Any] = [visit(a) for a in node.arguments]
            return functions[node.function](*arguments)
        if isinstance(node, Derivative):
            return scope.derivative(node.field, node.coordinate)
        if isinstance(node, TestFunction):
            return scope.test(node.field)
        if isinstance(node, Conditional):
            return ufl.conditional(
                visit(node.condition), visit(node.if_true), visit(node.if_false)
            )
        return table(node)

    def binary(node: Binary) -> Any:
        left, right = visit(node.left), visit(node.right)
        op = node.operator
        if op == "+":
            return left + right
        if op == "-":
            return left - right
        if op == "*":
            return left * right
        if op == "/":
            return left / right
        if op == "^":
            return ufl.as_ufl(left) ** right
        if op in _COMPARISONS:
            return comparisons[op](left, right)
        if op == "and":
            return ufl.And(left, right)
        return ufl.Or(left, right)

    def table(node: Table) -> Any:
        if refusal := open_table_refusal(node):
            raise SimulationError(refusal)  # the validation says it too
        return interpolate_table(node, scope.variable(node.variable), node.interpolation)

    return ufl.as_ufl(visit(expression.root))
