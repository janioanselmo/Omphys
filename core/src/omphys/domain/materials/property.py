"""Material properties: how a value is given, where it comes from and where it holds."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from itertools import pairwise
from typing import TYPE_CHECKING

from omphys.domain.shared import Identifier, InvariantViolationError, Quantity, UnitError

if TYPE_CHECKING:  # the expressions package imports this one (Extrapolation)
    from omphys.domain.expressions import Expression
    from omphys.domain.materials.tensor import PropertyModel


SINGLE_TEMPERATURE_SLACK = 10.0
"""Slack, in K, around a value given at one temperature (``valid_for: [20 degC, 20 degC]``): such
a value is used near it, so a warning at any other temperature would come in almost every run. A
choice of use, not a bound on the error. A range with two different bounds has no such slack where
the temperature is solved; a model that does not calculate it has the same slack at both ends of a
table (ADR 0094)."""


@dataclass(frozen=True, slots=True)
class ValidityRange:
    """Range of a variable (e.g. temperature) in which a property value holds.

    Parameters
    ----------
    variable : Identifier
        Name of the variable (e.g. ``temperature``).
    minimum, maximum : Quantity
        Bounds, with the same dimension; ``minimum <= maximum``.

    Raises
    ------
    UnitError
        If the bounds have different dimensions.
    InvariantViolationError
        If ``minimum > maximum``.
    """

    variable: Identifier
    minimum: Quantity
    maximum: Quantity

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if self.minimum.si_unit != self.maximum.si_unit:
            msg = (
                f"validity range of {self.variable}: bounds {self.minimum} and "
                f"{self.maximum} have different dimensions"
            )
            raise UnitError(msg)
        if self.minimum.si_value > self.maximum.si_value:
            msg = (
                f"validity range of {self.variable}: minimum {self.minimum} "
                f"exceeds maximum {self.maximum}"
            )
            raise InvariantViolationError(msg)

    def contains(self, value: Quantity) -> bool:
        """Whether ``value`` lies within the range, bounds included.

        Raises
        ------
        UnitError
            If ``value`` has a different dimension from the bounds.
        """
        if value.si_unit != self.minimum.si_unit:
            msg = f"cannot compare {value} with the validity range of {self.variable}"
            raise UnitError(msg)
        return self.minimum.si_value <= value.si_value <= self.maximum.si_value


@dataclass(frozen=True, slots=True)
class ConstantModel:
    """A property with a single value.

    Parameters
    ----------
    value : Quantity
        The value, in SI.
    """

    value: Quantity

    @property
    def si_unit(self) -> str:
        """SI base unit of the property."""
        return self.value.si_unit

    @property
    def variables(self) -> tuple[Identifier, ...]:
        """Variables the property depends on: none."""
        return ()


class Extrapolation(Enum):
    """What a table does outside its first and last points.

    Attributes
    ----------
    CONSTANT
        Hold the value of the nearest end point.
    ERROR
        Refuse to evaluate.
    """

    CONSTANT = "constant"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class TabulatedModel:
    """A property given as a table of one variable, linearly interpolated.

    Parameters
    ----------
    variable : Identifier
        The variable the table depends on (e.g. ``temperature``).
    points : tuple of Quantity
        Values of the variable, strictly increasing, all with the same dimension.
    values : tuple of Quantity
        Property values at ``points``, all with the same dimension.
    extrapolation : Extrapolation, optional
        Behaviour outside the table; :attr:`Extrapolation.CONSTANT` by default.

    Raises
    ------
    InvariantViolationError
        If there are fewer than two points, the lengths differ or the points
        are not strictly increasing.
    UnitError
        If points or values mix dimensions.
    """

    variable: Identifier
    points: tuple[Quantity, ...]
    values: tuple[Quantity, ...]
    extrapolation: Extrapolation = Extrapolation.CONSTANT

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "points", tuple(self.points))
        object.__setattr__(self, "values", tuple(self.values))
        if len(self.points) < 2:
            msg = f"a table of {self.variable} needs at least two points"
            raise InvariantViolationError(msg)
        if len(self.points) != len(self.values):
            msg = (
                f"a table of {self.variable} has {len(self.points)} points "
                f"but {len(self.values)} values"
            )
            raise InvariantViolationError(msg)
        for what, items in (("points", self.points), ("values", self.values)):
            if len({item.si_unit for item in items}) > 1:
                msg = f"table {what} of {self.variable} mix different dimensions"
                raise UnitError(msg)
        xs = [point.si_value for point in self.points]
        if any(b <= a for a, b in pairwise(xs)):
            msg = f"table points of {self.variable} must be strictly increasing"
            raise InvariantViolationError(msg)

    @property
    def si_unit(self) -> str:
        """SI base unit of the property."""
        return self.values[0].si_unit

    @property
    def variables(self) -> tuple[Identifier, ...]:
        """Variables the property depends on."""
        return (self.variable,)

    def evaluate(self, at: Quantity) -> Quantity:
        """Interpolate the property at a value of the variable.

        Parameters
        ----------
        at : Quantity
            Value of :attr:`variable`, with the dimension of the points.

        Returns
        -------
        Quantity
            The interpolated property value.

        Raises
        ------
        UnitError
            If ``at`` has the wrong dimension.
        InvariantViolationError
            If ``at`` is outside the table and extrapolation is ``ERROR``.
        """
        if at.si_unit != self.points[0].si_unit:
            msg = f"cannot evaluate a table of {self.variable} at {at}"
            raise UnitError(msg)
        xs = [point.si_value for point in self.points]
        ys = [value.si_value for value in self.values]
        x = at.si_value
        if not xs[0] <= x <= xs[-1]:
            if self.extrapolation is Extrapolation.ERROR:
                msg = (
                    f"{at} is outside the table of {self.variable} "
                    f"({self.points[0]} to {self.points[-1]})"
                )
                raise InvariantViolationError(msg)
            return self.values[0] if x < xs[0] else self.values[-1]
        i = min(bisect_right(xs, x), len(xs) - 1)
        x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
        return Quantity(si_value=y0 + (y1 - y0) * (x - x0) / (x1 - x0), si_unit=self.si_unit)


@dataclass(frozen=True, slots=True)
class LawUse:
    """Where an expression comes from: the law and what it was given, for the manifest.

    Parameters
    ----------
    law : Identifier
        Name of the law.
    given : tuple of (str, str)
        Every parameter and input the model gave, as text, by name.
    """

    law: Identifier
    given: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class ExpressionModel:
    """A property given as an expression (ADR 0045).

    The expression (ADR 0015) may read the coordinates, ``t``, the model's
    parameters (replaced by their values when the file is read), the global
    variables (ADR 0043), the user state variables (ADR 0042) and the fields of
    every physics, its own included, with their gradients (``norm(grad(V))``,
    ADR 0041). The model checks its dimension against the one the physics
    expects of the property; it has no unit of its own.

    Parameters
    ----------
    expression : Expression
        The value; a table (``Expression.tabulated``) is refused: a property
        tabulated in one variable is a :class:`TabulatedModel`.
    law : LawUse or None, optional
        The law the expression came from (``model:``, ADR 0068), for the run manifest.

    Raises
    ------
    InvariantViolationError
        If the expression is a table or uses a test function.
    """

    expression: Expression
    law: LawUse | None = None

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if self.expression.table is not None:
            msg = "a material property tabulated in one variable is a 'table', not an expression"
            raise InvariantViolationError(msg)
        if self.expression.tests:
            msg = f"a material property cannot use test(...): {self.expression}"
            raise InvariantViolationError(msg)

    @property
    def si_unit(self) -> None:
        """No unit of its own: the dimension is checked against the physics' (ADR 0045)."""
        return None

    @property
    def variables(self) -> tuple[Identifier, ...]:
        """Names the expression reads that are not coordinates or ``t``: fields and variables."""
        return tuple(Identifier(name) for name in self.expression.fields)


@dataclass(frozen=True, slots=True)
class Property:
    """One property of a material, with its source and validity (RNF-04).

    Parameters
    ----------
    name : Identifier
        Property name (e.g. ``thermal_conductivity``). Physics modules check
        its dimension when they use it.
    model : PropertyModel
        Constant, tabulated or expression value, or a tensor (full or by
        principal values, ADR 0048).
    reference : Identifier
        Key of the :class:`~omphys.domain.materials.Reference` that gives the value.
    valid_for : tuple of ValidityRange, optional
        Ranges in which the value holds, at most one per variable. The library
        requires them; a property overridden in a model may leave them out.

    Raises
    ------
    InvariantViolationError
        If a variable has more than one validity range.
    """

    name: Identifier
    model: PropertyModel
    reference: Identifier
    valid_for: tuple[ValidityRange, ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "valid_for", tuple(self.valid_for))
        variables = [r.variable for r in self.valid_for]
        if len(set(variables)) != len(variables):
            msg = f"property {self.name} has more than one validity range for a variable"
            raise InvariantViolationError(msg)

    @property
    def si_unit(self) -> str | None:
        """SI base unit of the property (of its components); ``None`` for an expression."""
        return self.model.si_unit

    @property
    def is_tensor(self) -> bool:
        """Whether the property is anisotropic: a tensor or principal values (ADR 0048)."""
        from omphys.domain.materials.tensor import TENSOR_MODELS

        return isinstance(self.model, TENSOR_MODELS)

    def out_of_range(self, conditions: Mapping[Identifier, Quantity]) -> tuple[ValidityRange, ...]:
        """Return the validity ranges that ``conditions`` violate.

        Variables absent from ``conditions`` are not checked.

        Parameters
        ----------
        conditions : Mapping of Identifier to Quantity
            Values of the variables, e.g. ``{Identifier("temperature"): Quantity.of(400, "K")}``.

        Returns
        -------
        tuple of ValidityRange
            The violated ranges; empty if the property holds.
        """
        return tuple(
            r
            for r in self.valid_for
            if r.variable in conditions and not r.contains(conditions[r.variable])
        )
