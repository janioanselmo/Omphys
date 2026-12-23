"""Tables whose spacing follows from the interpolation error asked for (ADR 0059).

A property known as a function of one variable is turned into the points and
values of a :class:`~omphys.domain.materials.TabulatedModel`: intervals are
halved until the straight line between their ends is close enough to the
function. The error is measured on the rounded numbers, those a file holds.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise

from omphys.domain.shared import InvariantViolationError

INITIAL_INTERVALS = 4
"""Equal intervals the range starts with, so that a wide range is not judged by a few samples."""

CHECKS = 15
"""Equally spaced points inside each interval where the line is compared with the function."""

POINT_DECIMALS = 6
"""Decimals the points keep (in SI: 1e-6 K for a temperature)."""

VALUE_DIGITS = 8
"""Significant digits the values keep."""


@dataclass(frozen=True, slots=True)
class SampledTable:
    """Points and values of a table, with the interpolation error measured on them.

    Parameters
    ----------
    points, values : tuple of float
        The table, in SI.
    error : float
        Largest relative difference between the line and the function at the
        :data:`CHECKS` points inside each interval.
    """

    points: tuple[float, ...]
    values: tuple[float, ...]
    error: float


def _rounded(value: float) -> float:
    return float(f"{value:.{VALUE_DIGITS}g}")


def adaptive_table(
    function: Callable[[float], float],
    low: float,
    high: float,
    tolerance: float,
    *,
    max_points: int,
) -> SampledTable:
    """Tabulate ``function`` over ``[low, high]`` for linear interpolation.

    Parameters
    ----------
    function : callable
        Value of the property at a point, in SI; it may not be zero.
    low, high : float
        The range, in SI; both ends become points of the table.
    tolerance : float
        Largest relative interpolation error allowed.
    max_points : int
        Give up beyond this many points.

    Returns
    -------
    SampledTable
        The table; the same input always gives the same one.

    Raises
    ------
    InvariantViolationError
        If the range is empty, the function is zero or not finite somewhere, or
        the tolerance needs more than ``max_points`` points.
    """
    low, high = round(low, POINT_DECIMALS), round(high, POINT_DECIMALS)
    if not low < high:
        msg = f"cannot tabulate from {low:g} to {high:g}: the range is empty"
        raise InvariantViolationError(msg)

    def exact(x: float) -> float:
        value = function(x)
        if not math.isfinite(value) or value == 0.0:
            msg = f"cannot tabulate a value of {value} at {x:g}"
            raise InvariantViolationError(msg)
        return value

    def interval_error(a: float, b: float) -> float:
        fa, fb = table[a], table[b]
        worst = 0.0
        for k in range(1, CHECKS + 1):
            x = a + (b - a) * k / (CHECKS + 1)
            f = exact(x)
            worst = max(worst, abs(fa + (fb - fa) * (x - a) / (b - a) - f) / abs(f))
        return worst

    step = (high - low) / INITIAL_INTERVALS
    start = [low, *(round(low + step * k, POINT_DECIMALS) for k in range(1, INITIAL_INTERVALS))]
    ends = sorted({*start, high})
    table = {x: _rounded(exact(x)) for x in ends}
    pending = list(pairwise(ends))
    largest = 0.0
    while pending:
        a, b = pending.pop()
        error = interval_error(a, b)
        if error <= tolerance:
            largest = max(largest, error)
            continue
        middle = round((a + b) / 2, POINT_DECIMALS)
        if len(table) >= max_points or not a < middle < b:
            msg = (
                f"cannot reach a relative interpolation error of {tolerance:g} with "
                f"{max_points} points between {low:g} and {high:g}; the property is too steep "
                f"near {middle:g}: ask for a larger error or a shorter range"
            )
            raise InvariantViolationError(msg)
        table[middle] = _rounded(exact(middle))
        pending += [(a, middle), (middle, b)]
    points = tuple(sorted(table))
    return SampledTable(points, tuple(table[x] for x in points), largest)
