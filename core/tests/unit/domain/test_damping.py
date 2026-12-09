"""Rayleigh damping of second-order physics (ADR 0028)."""

from __future__ import annotations

import math

import pytest

from omphys.domain.physics import RayleighDamping
from omphys.domain.shared import InvariantViolationError, Quantity


def q(value: float, unit: str) -> Quantity:
    return Quantity.of(value, unit)


def test_coefficients_in_si() -> None:
    damping = RayleighDamping(q(1.2, "1/s"), q(20, "us"))
    assert damping.coefficients == pytest.approx((1.2, 2e-5))
    omega = 2 * math.pi * 50
    assert damping.ratio(50) == pytest.approx(1.2 / (2 * omega) + 2e-5 * omega / 2)


def test_two_ratios_give_the_coefficients_back() -> None:
    damping = RayleighDamping.from_ratios((q(10, "Hz"), 0.02), (q(100, "Hz"), 0.05))
    assert damping.ratio(10) == pytest.approx(0.02)
    assert damping.ratio(100) == pytest.approx(0.05)
    equal = RayleighDamping.from_ratios((q(10, "Hz"), 0.02), (q(100, "Hz"), 0.02))
    assert equal.ratio(10) == pytest.approx(0.02)
    assert equal.ratio(31.6227766) < 0.02  # below the two ratios between the frequencies


@pytest.mark.parametrize(
    ("mass", "stiffness", "message"),
    [
        (q(1, "s"), q(0, "s"), "mass coefficient must have the dimension of 1/s"),
        (q(0, "1/s"), q(1, "1/s"), "stiffness coefficient must have the dimension of s"),
        (q(-1, "1/s"), q(0, "s"), "must not be negative"),
    ],
)
def test_coefficients_are_checked(mass: Quantity, stiffness: Quantity, message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        RayleighDamping(mass, stiffness)


@pytest.mark.parametrize(
    ("first", "second", "message"),
    [
        ((q(10, "Hz"), 0.02), (q(10, "Hz"), 0.05), "two different frequencies"),
        ((q(0, "Hz"), 0.02), (q(10, "Hz"), 0.05), "positive frequency"),
        ((q(10, "m"), 0.02), (q(20, "Hz"), 0.05), "positive frequency"),
        ((q(10, "Hz"), 1.5), (q(20, "Hz"), 0.05), r"ratio must be in \[0, 1\)"),
        ((q(10, "Hz"), 0.5), (q(100, "Hz"), 0.01), "negative coefficient"),
    ],
)
def test_ratios_are_checked(
    first: tuple[Quantity, float], second: tuple[Quantity, float], message: str
) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        RayleighDamping.from_ratios(first, second)
