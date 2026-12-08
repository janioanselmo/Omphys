"""Translation of domain expressions and tables into UFL (ADR 0015).

The domain parses and checks an :class:`~omphys.domain.expressions.Expression`
(units, variables, dependences); here its tree becomes a UFL expression in SI
units: literals are numbers (already in SI), coordinates are components of
``ufl.SpatialCoordinate`` (in m, as the mesh is), ``t`` is the time constant of
the context and fields are the UFL objects the formulation gives (usually the
unknown function). Because time enters only through that constant, the θ scheme
evaluates the result at the instants it needs (``ufl.replace``), and UFL
differentiates field-dependent values for Newton's Jacobian. ufl is imported
inside the functions.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import (
    TABLE_TIME,
    TIME,
    Binary,
    Call,
    Conditional,
    Expression,
    Interpolation,
    Literal,
    Node,
    Table,
    Unary,
    Variable,
)
from omphys.domain.materials import Extrapolation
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
    import ufl

    xs = [point.si_value for point in table.points]
    ys = [value.si_value for value in table.values]
    result: Any = ys[-1]
    for i in range(len(xs) - 2, -1, -1):
        if interpolation is Interpolation.PREVIOUS:
            piece: Any = ys[i]
        else:
            slope = (ys[i + 1] - ys[i]) / (xs[i + 1] - xs[i])
            piece = ys[i] + slope * (x - xs[i])
        result = ufl.conditional(ufl.lt(x, xs[i + 1]), piece, result)
    return ufl.conditional(ufl.lt(x, xs[0]), ys[0], result)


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
        "tanh": ufl.tanh,
        "atan2": ufl.atan2,
    }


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
    """

    coordinates: Mapping[str, Any]
    time: Any
    fields: Mapping[str, Any]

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
        if isinstance(node, Variable):
            return scope.variable(node.name)
        if isinstance(node, Unary):
            operand = visit(node.operand)
            return ufl.Not(operand) if node.operator == "not" else -operand
        if isinstance(node, Binary):
            return binary(node)
        if isinstance(node, Call):
            arguments: Sequence[Any] = [visit(a) for a in node.arguments]
            return functions[node.function](*arguments)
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
        if node.extrapolation is Extrapolation.ERROR and node.variable != TABLE_TIME:
            msg = (
                f"a table in {node.variable} with extrapolation: error cannot be checked "
                "before solving; the FEniCSx backend holds the end values (use "
                "extrapolation: constant)"
            )
            raise SimulationError(msg)
        return interpolate_table(node, scope.variable(node.variable), node.interpolation)

    return ufl.as_ufl(visit(expression.root))
