r"""Fixture ``damage_reference``: closed forms of the Arrhenius damage integral.

Shared by the unit and integration tests.

With :math:`c = E_a / R`:

- constant temperature :math:`T`: :math:`\Omega = A e^{-c/T} t`;
- linear ramp :math:`T = T_0 + b t`: :math:`\Omega = (A / b) (F(T_1) - F(T_0))`, where
  :math:`F(T) = \int e^{-c/T} dT = T e^{-c/T} - c E_1(c/T)` and, for :math:`x = c/T`
  large (a few hundred for tissue damage), the asymptotic series of the exponential
  integral gives :math:`F(T) = T e^{-x} \sum_{n \ge 1} (-1)^{n+1} n! / x^n`,
  truncated far below double precision.
"""

from __future__ import annotations

import math
from types import SimpleNamespace

import pytest

GAS_CONSTANT = 8.314462618  # J/(mol*K)


def constant(a: float, e_a: float, temperature: float, time: float) -> float:
    """Omega after ``time`` s at ``temperature`` K."""
    return time * math.exp(math.log(a) - e_a / (GAS_CONSTANT * temperature))


def _antiderivative(log_a: float, c: float, temperature: float, terms: int = 30) -> float:
    """``A F(T)``: A times the antiderivative of exp(-c/T) in T (asymptotic series)."""
    x = c / temperature
    series, term = 0.0, 1.0
    for n in range(1, terms + 1):
        term *= n / x
        series += term if n % 2 else -term
    return temperature * math.exp(log_a - x) * series


def ramp(a: float, e_a: float, start: float, rate: float, time: float) -> float:
    """Omega after ``time`` s of ``T = start + rate * t`` (K, K/s)."""
    c = e_a / GAS_CONSTANT
    log_a = math.log(a)
    end = start + rate * time
    return (_antiderivative(log_a, c, end) - _antiderivative(log_a, c, start)) / rate


@pytest.fixture
def damage_reference() -> SimpleNamespace:
    """The closed forms ``constant(a, e_a, T, t)`` and ``ramp(a, e_a, T_0, b, t)``."""
    return SimpleNamespace(constant=constant, ramp=ramp, gas_constant=GAS_CONSTANT)
