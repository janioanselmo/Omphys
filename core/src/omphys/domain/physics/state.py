r"""User-defined state variables: an ODE per point, written in the model file (ADR 0042).

A :class:`StateVariableSpec` declares a pointwise field ``y(x, t)`` in some
regions of a physics (its *carrier*), with

.. math::

    \frac{\partial y}{\partial t} = f(y, \text{fields}, \nabla \text{fields}, x, t),
    \qquad y(x, 0) = y_0(x),

``f`` an expression (ADR 0015) in the unit of ``y`` per second. The carrier's
transient steps integrate it after every accepted step (ADR 0038); every
expression of the model may read ``y`` by its name. The schemes are in
:class:`StateScheme`; whether ``f`` is affine in ``y`` (what the exponential
scheme needs) is decided on the expression tree by :func:`affine_in`.

A variable may keep the highest value of an expression instead of obeying an equation
(``maximum`` in place of ``rate``, ADR 0068):

.. math::

    y(x, t) = \max\Bigl(y_0(x), \max_{s \le t} g(\text{fields}, \nabla \text{fields}, x, s)
    \Bigr),

over the computed instants ``s`` of the carrier's transient steps.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from omphys.domain.expressions import (
    Binary,
    Call,
    Conditional,
    Derivative,
    Expression,
    Node,
    Table,
    TestFunction,
    Unary,
    Variable,
)
from omphys.domain.expressions.nodes import walk
from omphys.domain.physics.parameters import ParameterValue
from omphys.domain.shared import Dimension, Identifier, InvariantViolationError, Quantity

if TYPE_CHECKING:
    from omphys.domain.physics.conditions import Source


class StateScheme(Enum):
    """How a state variable is advanced from one accepted step to the next (ADR 0042).

    Attributes
    ----------
    EXPONENTIAL
        For a rate affine in the state, ``f = a - b y``: the exact solution with
        ``a`` and ``b`` frozen at the mean of their values at both ends of the
        step. Exact for constant coefficients, second order otherwise, and
        unconditionally stable for ``b >= 0`` however stiff.
    EXPLICIT
        Heun's method (explicit trapezoid), second order; any rate.
    IMPLICIT
        The trapezoidal rule, solved at every point by Newton's method with the
        derivative of the rate in the state; second order, any rate.
    """

    EXPONENTIAL = "exponential"
    EXPLICIT = "explicit"
    IMPLICIT = "implicit"


class StateCoupling(Enum):
    """How the forms of the carrier see a state variable within a time step (ADR 0042).

    Attributes
    ----------
    EXPLICIT
        The forms read an explicit predictor built from the start of the step;
        one solve per step (the default).
    IMPLICIT
        The field and the state are solved together in the step. On a physics
        with a time derivative the state takes the step's time scheme and is
        eliminated at every point inside the field's equations, so an exchange
        between them is conserved (decision of 23/12/2026 in ADR 0042). On a
        quasi-static one the field is solved again with the state its own
        solution gives until the two agree to ``coupling_tolerance`` (fixed
        point with Aitken relaxation; addendum of 12/12/2026).
    """

    EXPLICIT = "explicit"
    IMPLICIT = "implicit"


DEFAULT_COUPLING_TOLERANCE = 1e-8
"""Relative change of the state at the end of the step at which the implicit coupling stops."""


def _reads(node: Node, name: str) -> bool:
    """Whether a sub-tree reads the variable ``name``."""
    for item in walk(node):
        if isinstance(item, Variable) and item.name == name:
            return True
        if isinstance(item, Derivative | TestFunction) and item.field == name:
            return True
        if isinstance(item, Table) and item.variable == name:
            return True
    return False


def affine_in(expression: Expression, name: str) -> bool:
    """Whether an expression is affine in the variable ``name``: ``a + b * name``.

    Decided on the tree, without evaluating: the variable may appear only in
    sums and differences, multiplied by factors and divided by denominators that
    do not read it, and in both branches of an ``if`` whose condition does not
    read it. ``a`` and ``b`` may read anything else. An expression that does not
    read the variable is affine (``b = 0``).

    Parameters
    ----------
    expression : Expression
        The expression, e.g. a rate.
    name : str
        The variable, e.g. the state itself.
    """

    def affine(node: Node) -> bool:
        if not _reads(node, name):
            return True
        if isinstance(node, Variable):
            return True
        if isinstance(node, Unary):
            return node.operator == "-" and affine(node.operand)
        if isinstance(node, Binary):
            if node.operator in ("+", "-"):
                return affine(node.left) and affine(node.right)
            if node.operator == "*":
                if not _reads(node.left, name):
                    return affine(node.right)
                return not _reads(node.right, name) and affine(node.left)
            if node.operator == "/":
                return not _reads(node.right, name) and affine(node.left)
            return False
        if isinstance(node, Conditional):
            return (
                not _reads(node.condition, name) and affine(node.if_true) and affine(node.if_false)
            )
        if isinstance(node, Call):
            return False
        return False

    return affine(expression.root)


@dataclass(frozen=True, slots=True)
class StateVariableSpec:
    """A state variable the user declares, ``dy/dt = f`` at every point (ADR 0042).

    Or the highest value an expression has had there (:attr:`maximum`, ADR 0068): one of
    ``rate`` and ``maximum`` is given.

    Parameters
    ----------
    name : Identifier
        Name of the variable: in expressions, outputs and the run manifest. It
        must not be a field, a coordinate or ``t`` (the model checks).
    physics : Identifier
        Label of the carrier: the physics whose transient steps integrate it,
        on whose mesh it lives and whose fields its rate sees.
    unit : str
        Unit of the variable, e.g. ``"1/m^2"``; ``"1"`` for a dimensionless one (an
        empty unit is kept as ``"1"``).
    rate : Expression or None
        ``f``, in the unit of the variable per second; may read the variable,
        the fields the carrier sees and their gradients (``norm(grad(V))``),
        the other state variables, coordinates and ``t``. ``None`` with ``maximum``.
    initial : Quantity or Expression
        ``y(x, 0)``, in the unit of the variable; an expression may read the
        coordinates.
    regions : tuple of Identifier, optional
        Regions where the variable lives; every region of the carrier when empty.
        Elsewhere it is zero.
    scheme : StateScheme or None, optional
        Time scheme; ``None`` (default) takes :attr:`StateScheme.EXPONENTIAL`
        when the rate is affine in the variable, else :attr:`StateScheme.IMPLICIT`.
        Not used with the implicit coupling on a physics with a time derivative.
    degree : int or None, optional
        Degree of the discontinuous Lagrange space the values live in (0: one
        value per cell); ``None`` (default) takes the carrier's element degree.
    coupling : StateCoupling, optional
        How the carrier's forms see the variable within a step: an explicit
        predictor (default) or the implicit coupling, iterated in the step.
    coupling_tolerance : float, optional
        Relative tolerance of the implicit coupling: the largest change of the
        variable at the end of the step, over its largest value (1e-8 by default); on a
        quasi-static physics only.
    steady : Expression or None, optional
        The value in a stationary step (ADR 0061), where ``f = 0``: an expression of
        the fields the carrier sees, and of the variable itself for the value it had.
        ``None`` (default): a stationary step leaves the variable as it is.
    origin : tuple of (str or int), optional
        Where in the model file the source that brings the variable is
        (:class:`SourceState`, ADR 0061), e.g. ``("physics", "m", "sources", 0)``; empty
        for a variable the user declares.
    maximum : Expression or None, optional
        The expression whose highest value the variable keeps, in its unit; reads what a
        rate may, except state variables. ``scheme`` and ``coupling`` do not apply: the
        forms read ``max(y, maximum)`` of the field being solved.

    Raises
    ------
    UnitError
        If ``unit`` is unknown, or a constant ``initial`` has another dimension.
    InvariantViolationError
        If ``degree`` is negative, ``scheme`` is exponential and the rate is
        not affine in the variable, ``coupling_tolerance`` is not in (0, 1), not exactly
        one of ``rate`` and ``maximum`` is given, or ``maximum`` comes with a scheme, the
        implicit coupling or a steady value.
    """

    name: Identifier
    physics: Identifier
    unit: str
    rate: Expression | None
    initial: ParameterValue
    regions: tuple[Identifier, ...] = ()
    scheme: StateScheme | None = None
    degree: int | None = None
    coupling: StateCoupling = StateCoupling.EXPLICIT
    coupling_tolerance: float = DEFAULT_COUPLING_TOLERANCE
    steady: Expression | None = None
    origin: tuple[str | int, ...] = ()
    maximum: Expression | None = None

    def __post_init__(self) -> None:
        """Validate what does not need the rest of the model."""
        object.__setattr__(self, "regions", tuple(self.regions))
        object.__setattr__(self, "origin", tuple(self.origin))
        object.__setattr__(self, "unit", self.unit.strip() or "1")  # "()/s" is not a unit
        dimension = self.dimension
        if isinstance(self.initial, Quantity) and self.initial.dimension != dimension:
            msg = (
                f"state variable {self.name}: the initial value {self.initial} is not in the "
                f"unit of the variable ({self.unit})"
            )
            raise InvariantViolationError(msg)
        if self.degree is not None and (type(self.degree) is not int or self.degree < 0):
            msg = f"state variable {self.name}: degree must be 0 or more, got {self.degree!r}"
            raise InvariantViolationError(msg)
        tolerance = self.coupling_tolerance
        if isinstance(tolerance, bool) or not 0.0 < float(tolerance) < 1.0:
            msg = (
                f"state variable {self.name}: coupling_tolerance must be between 0 and 1, "
                f"got {tolerance!r}"
            )
            raise InvariantViolationError(msg)
        if (self.rate is None) == (self.maximum is None):
            msg = f"state variable {self.name}: give either a rate or a maximum"
            raise InvariantViolationError(msg)
        if self.maximum is not None:
            given = {
                "scheme": self.scheme is not None,
                "coupling": self.coupling is not StateCoupling.EXPLICIT,
                "a steady value": self.steady is not None,
            }
            if refused := [name for name, present in given.items() if present]:
                msg = (
                    f"state variable {self.name}: {' and '.join(refused)} cannot be given with "
                    "maximum, which is not an equation in time (ADR 0068)"
                )
                raise InvariantViolationError(msg)
        if self.scheme is StateScheme.EXPONENTIAL and not self.affine:
            msg = (
                f"state variable {self.name}: the exponential scheme needs a rate affine in "
                f"{self.name} (a - b*{self.name}, with a and b free of it); use scheme: "
                "implicit or explicit"
            )
            raise InvariantViolationError(msg)

    @property
    def dimension(self) -> Dimension:
        """Dimension of the variable."""
        return Quantity.of(1, self.unit, difference=True).dimension

    @property
    def rate_dimension(self) -> Dimension:
        """Dimension the rate must have: the variable's per second."""
        return Quantity.of(1, f"({self.unit})/s", difference=True).dimension

    @property
    def definition(self) -> tuple[str, Expression]:
        """What defines the variable: ``"rate"`` or ``"maximum"``, and that expression."""
        if self.maximum is not None:
            return "maximum", self.maximum
        assert self.rate is not None  # one of the two is given
        return "rate", self.rate

    @property
    def affine(self) -> bool:
        """Whether it has a rate, affine in the variable (:func:`affine_in`)."""
        return self.rate is not None and affine_in(self.rate, str(self.name))

    @property
    def resolved_scheme(self) -> StateScheme:
        """The scheme of the rate: the one given, else exponential if affine, else implicit."""
        if self.scheme is not None:
            return self.scheme
        return StateScheme.EXPONENTIAL if self.affine else StateScheme.IMPLICIT


@dataclass(frozen=True, slots=True)
class StateLaw:
    """The equation of the state variable a source brings (:class:`SourceState`, ADR 0061).

    Parameters
    ----------
    rate : Expression
        ``dy/dt``, in the unit of the variable per second.
    initial : Quantity or Expression
        ``y(x, 0)``.
    steady : Expression or None, optional
        The value in a stationary step (:attr:`StateVariableSpec.steady`).
    """

    rate: Expression
    initial: ParameterValue
    steady: Expression | None = None


@dataclass(frozen=True, slots=True)
class SourceState:
    """The state variable every source of a type brings to its physics (ADR 0061).

    A source with memory (an amount held at every point) declares it, and the model
    adds to its own one :class:`StateVariableSpec` per source, carried by the source's
    physics in the source's regions with the implicit coupling: the variable is solved
    with the field, written, carried between steps and read by name like the user's.

    Parameters
    ----------
    parameter : Identifier
        The source's (optional) identifier parameter that names the variable.
    suffix : str
        Default name: the physics' first field, ``_`` and this.
    unit : str
        Unit of the variable.
    law : callable
        ``law(source, field, name)`` returns the :class:`StateLaw` for a source, the name
        of the physics' first field and that of the variable.
    """

    parameter: Identifier
    suffix: str
    unit: str
    law: Callable[[Source, str, str], StateLaw]

    def name(self, given: str | None, field: str) -> Identifier:
        """Name of the variable of a source: the one ``given``, or else the default."""
        return Identifier(given if given is not None else f"{field}_{self.suffix}")


def unknown_until_solved(name: Identifier | str, what: str) -> str:
    """Refuse a read, in a stationary step, of a variable that has a steady value (ADR 0061)."""
    return (
        f"state variable {name}: {what} in a stationary step, where such "
        "a value is known only after the solve; write the steady value there in terms of "
        "the field, or use a transient step (ADR 0061)"
    )
