"""Tables whose spacing follows from the interpolation error (ADR 0059)."""

from __future__ import annotations

import math
from itertools import pairwise

import pytest

from omphys.domain.materials.tabulation import INITIAL_INTERVALS, adaptive_table
from omphys.domain.shared import InvariantViolationError


def _largest_error(points: tuple[float, ...], values: tuple[float, ...], samples: int) -> float:
    """Largest relative error of the line against ``exp(x)``, on a dense scan of its own."""
    worst = 0.0
    for (a, fa), (b, fb) in pairwise(zip(points, values, strict=True)):
        for k in range(samples + 1):
            x = a + (b - a) * k / samples
            line = fa + (fb - fa) * (x - a) / (b - a)
            worst = max(worst, abs(line / math.exp(x) - 1))
    return worst


@pytest.mark.parametrize("tolerance", [1e-2, 1e-3, 1e-4])
def test_the_error_is_below_the_tolerance_and_reported(tolerance: float) -> None:
    table = adaptive_table(math.exp, 0.0, 3.0, tolerance, max_points=1000)
    dense = _largest_error(table.points, table.values, 400)
    assert table.points[0] == 0.0 and table.points[-1] == 3.0
    assert table.error <= tolerance
    assert dense == pytest.approx(table.error, rel=0.01)
    # h^2 / 8 is the relative error of a line of width h on exp(x): the spacing is not wasteful.
    widest = max(b - a for a, b in pairwise(table.points))
    assert tolerance / 5 < widest**2 / 8 < 1.3 * tolerance


def test_a_straight_line_keeps_the_initial_points_only() -> None:
    table = adaptive_table(lambda x: 2.0 + x, 0.0, 1.0, 1e-6, max_points=10)
    assert len(table.points) == INITIAL_INTERVALS + 1
    assert table.error < 1e-7


def test_points_gather_where_the_function_bends() -> None:
    table = adaptive_table(
        lambda x: 1 + 1 / (1 + (20 * (x - 0.7)) ** 2), 0.0, 1.0, 1e-3, max_points=500
    )
    near = sum(0.6 < x < 0.8 for x in table.points)
    assert near > len(table.points) / 2


def test_a_jump_is_refused_not_interpolated() -> None:
    with pytest.raises(InvariantViolationError, match=r"with 50 points .* near 0\.(3|29999)"):
        adaptive_table(lambda x: 1.0 if x < 0.3 else 2.0, 0.0, 1.0, 1e-3, max_points=50)


@pytest.mark.parametrize(
    ("function", "low", "high", "message"),
    [
        (math.exp, 1.0, 1.0, "range is empty"),
        (lambda x: 0.0, 0.0, 1.0, "cannot tabulate a value of 0.0"),
        (lambda x: math.inf, 0.0, 1.0, "cannot tabulate a value of inf"),
    ],
)
def test_bad_input_is_refused(function, low, high, message) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(InvariantViolationError, match=message):
        adaptive_table(function, low, high, 1e-3, max_points=50)
