"""Parametric sweeps (RF-22, ADR 0031): the points at which a model is solved.

A :class:`Sweep` gives each swept parameter a list of values (a
:class:`SweepAxis`) and combines the axes as a Cartesian ``product`` (every
combination) or a ``zip`` (the i-th value of every axis together). Each
combination is a :class:`SweepPoint`, solved as one run of the model.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from itertools import product

from omphys.domain.shared import InvariantViolationError, Quantity
from omphys.domain.sweep.parameters import check_parameter_name

MAX_POINTS = 10_000
"""Most points a sweep may have; more is almost always a mistake in a range."""

_ROUNDING = 1e-9
"""Relative slack for the last value of a stepped range (``stop`` reached up to round-off)."""


class Combination(StrEnum):
    """How the axes of a sweep are combined."""

    PRODUCT = "product"
    """Every combination of values (a full grid)."""
    ZIP = "zip"
    """The i-th value of every axis together; the axes must have the same length."""


@dataclass(frozen=True, slots=True)
class SweepAxis:
    """The values one parameter takes in a sweep.

    Parameters
    ----------
    parameter : str
        The parameter's name.
    values : tuple of Quantity
        At least one value, all of the same dimension.

    Raises
    ------
    InvariantViolationError
        If there are no values or their dimensions differ.
    """

    parameter: str
    values: tuple[Quantity, ...]

    def __post_init__(self) -> None:
        """Validate the invariants."""
        check_parameter_name(self.parameter)
        if not self.values:
            msg = f"sweep of {self.parameter}: give at least one value"
            raise InvariantViolationError(msg)
        units = {v.si_unit for v in self.values}
        if len(units) > 1:
            listed = ", ".join(sorted(str(v.dimension) for v in self.values))
            msg = f"sweep of {self.parameter}: the values have different dimensions ({listed})"
            raise InvariantViolationError(msg)

    @classmethod
    def linspace(
        cls, parameter: str, start: Quantity, stop: Quantity, num: int, *, log: bool = False
    ) -> SweepAxis:
        """``num`` values from ``start`` to ``stop``, both included.

        Parameters
        ----------
        parameter : str
            The parameter's name.
        start, stop : Quantity
            The ends, of the same dimension.
        num : int
            Number of values, at least 1 (1 gives ``start`` alone).
        log : bool, optional
            Space the values evenly in logarithm (a geometric series); both
            ends must then be positive.

        Raises
        ------
        InvariantViolationError
            On a ``num`` below 1, ends of different dimensions, or ends that
            are not positive with ``log``.
        """
        _same_dimension(parameter, start, stop)
        if isinstance(num, bool) or not isinstance(num, int) or num < 1:
            msg = f"sweep of {parameter}: num must be a whole number of at least 1, got {num!r}"
            raise InvariantViolationError(msg)
        if num > MAX_POINTS:
            msg = f"sweep of {parameter}: {_shown(num)} values, more than {MAX_POINTS}"
            raise InvariantViolationError(msg)
        a, b = start.si_value, stop.si_value
        if log and (a <= 0 or b <= 0):
            msg = f"sweep of {parameter}: a log scale needs positive start and stop"
            raise InvariantViolationError(msg)
        if num == 1:
            return cls(parameter, (start,))
        if log:
            la, lb = math.log(a), math.log(b)
            raw = [math.exp(la + (lb - la) * i / (num - 1)) for i in range(num)]
        else:
            raw = [a + (b - a) * i / (num - 1) for i in range(num)]
        raw[0], raw[-1] = a, b  # the ends exactly as given
        return cls(parameter, tuple(_like(start, v) for v in raw))

    @classmethod
    def stepped(cls, parameter: str, start: Quantity, stop: Quantity, step: Quantity) -> SweepAxis:
        """Values from ``start`` by ``step`` up to ``stop`` (included when on the grid).

        ``step`` is a difference: for temperatures write ``5 K`` or ``5 delta_degC``.

        Raises
        ------
        InvariantViolationError
            If the step is zero, points away from ``stop``, has another
            dimension, or makes more than :data:`MAX_POINTS` values.
        """
        _same_dimension(parameter, start, stop)
        _same_dimension(parameter, start, step)
        a, b, h = start.si_value, stop.si_value, step.si_value
        if h == 0 or (b - a) * h < 0:
            msg = f"sweep of {parameter}: the step must be non-zero and point from start to stop"
            raise InvariantViolationError(msg)
        steps = (b - a) / h * (1 + _ROUNDING) + _ROUNDING
        if not steps < MAX_POINTS:  # also when the division gives infinity
            msg = f"sweep of {parameter}: {_shown(steps + 1)} values, more than {MAX_POINTS}"
            raise InvariantViolationError(msg)
        count = math.floor(steps) + 1
        return cls(parameter, tuple(_like(start, a + i * h) for i in range(count)))


@dataclass(frozen=True, slots=True)
class SweepPoint:
    """One combination of parameter values, solved as one run.

    Parameters
    ----------
    index : int
        0-based position in the sweep.
    values : tuple of (str, Quantity)
        The swept parameters and their values, in the order of the axes.
    """

    index: int
    values: tuple[tuple[str, Quantity], ...]

    @property
    def overrides(self) -> dict[str, Quantity]:
        """The values by parameter name."""
        return dict(self.values)


@dataclass(frozen=True, slots=True)
class Sweep:
    """A parametric sweep: axes, how they combine, and the results to tabulate.

    Parameters
    ----------
    axes : tuple of SweepAxis
        One per swept parameter, each parameter once.
    combination : Combination, optional
        ``product`` (default) or ``zip``.
    results : tuple of str, optional
        Patterns (``fnmatch``: ``*``, ``?``) of the scalar results gathered in
        the summary table; every result when empty.

    Raises
    ------
    InvariantViolationError
        If there are no axes, a parameter repeats, ``zip`` axes differ in
        length, or the sweep has more than :data:`MAX_POINTS` points.
    """

    axes: tuple[SweepAxis, ...]
    combination: Combination = Combination.PRODUCT
    results: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if not self.axes:
            raise InvariantViolationError("a sweep needs at least one parameter")
        names = [a.parameter for a in self.axes]
        repeated = sorted({n for n in names if names.count(n) > 1})
        if repeated:
            msg = f"parameters swept twice: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        lengths = {a.parameter: len(a.values) for a in self.axes}
        if self.combination is Combination.ZIP and len(set(lengths.values())) > 1:
            listed = ", ".join(f"{n} {c}" for n, c in lengths.items())
            msg = f"zip needs the same number of values for every parameter, got {listed}"
            raise InvariantViolationError(msg)
        if self.size > MAX_POINTS:
            msg = f"the sweep has {self.size} points, more than {MAX_POINTS}"
            raise InvariantViolationError(msg)

    @property
    def size(self) -> int:
        """Number of points."""
        if self.combination is Combination.ZIP:
            return len(self.axes[0].values)
        return math.prod(len(a.values) for a in self.axes)

    @property
    def parameters(self) -> tuple[str, ...]:
        """The swept parameters, in order."""
        return tuple(a.parameter for a in self.axes)

    def points(self) -> tuple[SweepPoint, ...]:
        """Every point, in order; in a product the last axis varies fastest."""
        names = self.parameters
        columns = [a.values for a in self.axes]
        rows = (
            zip(*columns, strict=True)
            if self.combination is Combination.ZIP
            else product(*columns)
        )
        return tuple(
            SweepPoint(i, tuple(zip(names, row, strict=True))) for i, row in enumerate(rows)
        )

    def folder(self, point: SweepPoint) -> str:
        """Name of the point's results folder, e.g. ``point_007`` (zero-padded to the size)."""
        width = max(3, len(str(self.size - 1)))
        return f"point_{point.index:0{width}d}"

    def describe(self) -> str:
        """One line, e.g. ``12 points: k (3 values) x L (4 values), product``."""
        axes = " x ".join(f"{a.parameter} ({len(a.values)} values)" for a in self.axes)
        return f"{self.size} point(s): {axes}, {self.combination.value}"


def check_against(sweep: Sweep, declared: Mapping[str, Quantity]) -> None:
    """Check that every swept parameter is declared, with the dimension of its declaration.

    Raises
    ------
    InvariantViolationError
        Naming the first parameter that is not declared or has another dimension.
    """
    for axis in sweep.axes:
        base = declared.get(axis.parameter)
        if base is None:
            known = ", ".join(declared) or "none"
            msg = (
                f"sweep of {axis.parameter}: no such parameter; declare it under "
                f"parameters (declared: {known})"
            )
            raise InvariantViolationError(msg)
        if axis.values[0].si_unit != base.si_unit:
            msg = (
                f"sweep of {axis.parameter}: values in {axis.values[0].dimension}, but the "
                f"parameter is declared in {base.dimension}"
            )
            raise InvariantViolationError(msg)


def _same_dimension(parameter: str, first: Quantity, second: Quantity) -> None:
    if first.si_unit != second.si_unit:
        msg = f"sweep of {parameter}: {first} and {second} do not have the same dimension"
        raise InvariantViolationError(msg)


def _shown(count: float) -> str:
    """Return a number of values for a message, a very large one in short."""
    if count < 1e15:
        return str(math.floor(count))
    return f"{count:.3g}" if count < 1e300 else "too many"


def _like(reference: Quantity, si_value: float) -> Quantity:
    """Return a quantity of the unit of ``reference`` with another SI value.

    The value is rounded to 15 significant digits, so that a computed grid
    point reads as written (``0.15`` rather than ``0.15000000000000002``).
    """
    return Quantity(float(f"{si_value:.15g}"), reference.si_unit)
