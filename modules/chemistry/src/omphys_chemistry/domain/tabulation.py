r"""Tables of a rate constant whose points follow from the error asked for (ADR 0064, ADR 0059).

As in :mod:`omphys.domain.materials.tabulation`, intervals are halved until the line between their
ends is close enough to the function, and the error is measured on the rounded numbers, those a
file holds. Here the line is :math:`\ln k` against :math:`1/T`, on which Arrhenius' law without
a power of T is exact, so a table has points only where the rate law departs from that.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from itertools import pairwise

from omphys_chemistry.domain.mechanism import MechanismError, Tabulated

DEFAULT_ERROR = 1e-3
"""Relative interpolation error of a rate constant unless another is asked for."""

ERROR_LIMITS = (1e-6, 0.1)
"""Errors that may be asked for."""

MAX_POINTS = 200
"""Points of a table at most, as in ADR 0059: each one adds a condition to the compiled code."""

INITIAL_INTERVALS = 4
CHECKS = 15
"""Points inside each interval where the line is compared with the rate law."""

DECIMALS = 8
"""Decimals of the temperatures (K) and of the logarithms."""


def tabulate(
    rate_constant: Callable[[float], float], low: float, high: float, error: float
) -> Tabulated:
    """Tabulate a rate constant between two temperatures.

    Parameters
    ----------
    rate_constant : callable
        ``k`` at a temperature in kelvin, in SI.
    low, high : float
        The range, K; both ends become points.
    error : float
        Largest relative interpolation error of ``k`` allowed.

    Raises
    ------
    MechanismError
        If the range is empty, ``k`` is not positive and finite somewhere, or the error needs
        more than :data:`MAX_POINTS` points.
    """
    if not low < high:
        msg = f"the temperature range from {low:g} K to {high:g} K is empty"
        raise MechanismError(msg)

    def exact(temperature: float) -> float:
        value = rate_constant(temperature)
        if not (math.isfinite(value) and value > 0):
            msg = f"its rate constant is {value:g} at {temperature:g} K, which has no logarithm"
            raise MechanismError(msg)
        return math.log(value)

    def between(a: float, b: float, part: float) -> float:
        """Temperature at a fraction of the way from ``a`` to ``b``, in 1/T."""
        return 1 / (1 / a + (1 / b - 1 / a) * part)

    def worst(a: float, b: float) -> float:
        line = Tabulated((a, b), (table[a], table[b]), 0.0)
        places = (between(a, b, n / (CHECKS + 1)) for n in range(1, CHECKS + 1))
        return max(abs(math.expm1(line.logarithm(t) - exact(t))) for t in places)

    inner = (between(low, high, n / INITIAL_INTERVALS) for n in range(1, INITIAL_INTERVALS))
    ends = sorted({low, high, *(round(t, DECIMALS) for t in inner)})
    table = {t: round(exact(t), DECIMALS) for t in ends}
    pending, largest = list(pairwise(ends)), 0.0
    while pending:
        a, b = pending.pop()
        found = worst(a, b)
        if found <= error:
            largest = max(largest, found)
            continue
        middle = round(between(a, b, 0.5), DECIMALS)
        if len(table) >= MAX_POINTS or not a < middle < b:
            msg = (
                f"an interpolation error of {error:g} needs more than {MAX_POINTS} points from "
                f"{low:g} K to {high:g} K; ask for a larger error or a shorter range"
            )
            raise MechanismError(msg)
        table[middle] = round(exact(middle), DECIMALS)
        pending += [(a, middle), (middle, b)]
    points = tuple(sorted(table))
    return Tabulated(points, tuple(table[t] for t in points), largest)
