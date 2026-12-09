"""Exact antiderivative of a product of material tables (ADR 0024), without dolfinx."""

from __future__ import annotations

import itertools
from dataclasses import dataclass

import pytest

from omphys.domain.shared import Quantity
from omphys.infrastructure.fenicsx.expressions import (
    PiecewisePolynomial,
    TableFactor,
    table_product_integral,
)


@dataclass(frozen=True)
class _Table:
    points: tuple[Quantity, ...]
    values: tuple[Quantity, ...]


def _table(points: list[float], values: list[float], unit: str) -> _Table:
    return _Table(
        tuple(Quantity.of(p, "K") for p in points), tuple(Quantity.of(v, unit) for v in values)
    )


def _interpolate(points: list[float], values: list[float], x: float) -> float:
    if x <= points[0]:
        return values[0]
    if x >= points[-1]:
        return values[-1]
    for i in range(len(points) - 1):
        if x <= points[i + 1]:
            return values[i] + (values[i + 1] - values[i]) * (x - points[i]) / (
                points[i + 1] - points[i]
            )
    raise AssertionError


RHO = ([300.0, 450.0, 600.0], [8000.0, 7850.0, 7600.0])  # kg/m^3, knots 300, 450, 600 K
C_P = ([250.0, 399.5, 400.0, 400.5, 500.0], [500.0, 520.0, 90000.0, 520.0, 560.0])  # J/(kg K)
REFERENCE = 298.15


def _product(x: float) -> float:
    return _interpolate(*RHO, x) * _interpolate(*C_P, x)


def _quadrature(a: float, b: float) -> float:
    """Integral of the product from a to b; Simpson is exact on each quadratic piece."""
    knots = sorted({a, b, *(k for k in RHO[0] + C_P[0] if min(a, b) < k < max(a, b))})
    sign = 1.0 if b >= a else -1.0
    total = 0.0
    for lo, hi in itertools.pairwise(knots):
        total += (hi - lo) / 6 * (_product(lo) + 4 * _product((lo + hi) / 2) + _product(hi))
    return sign * total


def _h() -> PiecewisePolynomial:
    factors: list[TableFactor] = [_table(*RHO, "kg/m^3"), _table(*C_P, "J/(kg*K)")]
    return table_product_integral(factors, REFERENCE)


@pytest.mark.parametrize("x", [100.0, 250.0, 298.15, 310.0, 399.7, 400.0, 400.2, 455.0, 650.0])
def test_integral_of_two_tables_with_different_points_matches_quadrature(x: float) -> None:
    expected = _quadrature(REFERENCE, x)
    assert _h()(x) == pytest.approx(expected, rel=1e-11, abs=1e-6)


def test_knots_are_the_union_of_the_table_points() -> None:
    h = _h()
    assert h.knots == (250.0, 300.0, 399.5, 400.0, 400.5, 450.0, 500.0, 600.0)
    assert len(h.pieces) == len(h.knots) + 1
    assert all(len(p) == 4 for p in h.pieces[1:-1])  # cubic between the points


def test_integral_and_its_derivative_are_continuous_at_the_knots() -> None:
    h = _h()
    eps = 1e-7
    for k, knot in enumerate(h.knots):  # the pieces on both sides agree at the knot
        s = knot - h.origins[k]
        left_value = sum(c * s**j for j, c in enumerate(h.pieces[k]))
        assert left_value == pytest.approx(h(knot), rel=1e-12)
        left = (h(knot) - h(knot - eps)) / eps
        right = (h(knot + eps) - h(knot)) / eps
        assert left == pytest.approx(_product(knot), rel=1e-4)
        assert right == pytest.approx(_product(knot), rel=1e-4)


def test_integral_is_linear_outside_the_tables_with_the_end_capacity() -> None:
    h = _h()
    assert h(200.0) - h(150.0) == pytest.approx(50 * 8000 * 500, rel=1e-12)
    assert h(800.0) - h(700.0) == pytest.approx(100 * 7600 * 560, rel=1e-12)


def test_latent_peak_adds_its_area_whatever_the_interval() -> None:
    """The c_p peak of 1 K holds (90000 - 520) / 2 J/kg above the base, times rho there."""
    h = _h()
    jump = h(400.5) - h(399.5)
    assert jump == pytest.approx(_quadrature(399.5, 400.5), rel=1e-12)
    assert jump > 0.5 * 7900 * 89000 * 0.99


def test_constant_factors_give_a_linear_integral_through_the_reference() -> None:
    h = table_product_integral([1000.0, 4.0], 300.0)
    assert h.knots == ()
    assert h(300.0) == 0.0
    assert h(310.0) == pytest.approx(40000.0)
    assert h(290.0) == pytest.approx(-40000.0)


def test_a_constant_times_a_table() -> None:
    h = table_product_integral([2.0, _table([300.0, 400.0], [1.0, 3.0], "J/(kg*K)")], 300.0)
    # integral of 2 (1 + 0.02 s) from 0 to s = 2 s + 0.02 s^2
    assert h(350.0) == pytest.approx(2 * 50 + 0.02 * 50**2, rel=1e-13)
    assert h(250.0) == pytest.approx(-2 * 50, rel=1e-13)
    assert h(300.0) == 0.0
