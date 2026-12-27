"""Arithmetic of ``ComplexPair`` against Python's complex numbers."""

from __future__ import annotations

import operator
from typing import Any

import pytest

from omphys.infrastructure.fenicsx.complex_forms import ComplexPair

Z, W = 2.0 - 3.0j, -0.5 + 4.0j


def _value(pair: ComplexPair) -> complex:
    return complex(pair.real or 0.0, pair.imag or 0.0)


@pytest.mark.parametrize("name", ["add", "sub", "mul"])
@pytest.mark.parametrize("other", [W, W.real, 1j * W.imag])
def test_the_operations_with_a_pair_and_a_number(name: str, other: Any) -> None:
    operation = getattr(operator, name)
    z = ComplexPair(Z.real, Z.imag)
    w = ComplexPair(complex(other).real or None, complex(other).imag or None)
    assert _value(operation(z, w)) == operation(Z, other)
    assert _value(operation(z, other)) == operation(Z, other)
    assert _value(operation(other, z)) == operation(other, Z)


def test_the_other_operations() -> None:
    z = ComplexPair(Z.real, Z.imag)
    assert _value(-z) == -Z
    assert _value(z.map(lambda part: 2 * part)) == 2 * Z
    for value in (Z, Z.real, 1j * Z.imag):
        pair = ComplexPair(complex(value).real or None, complex(value).imag or None)
        assert _value(pair.reciprocal()) == pytest.approx(1 / value, rel=1e-15)


def test_a_zero_part_stays_empty() -> None:
    lossless = ComplexPair(2.0) * ComplexPair(3.0)
    assert (lossless.real, lossless.imag) == (6.0, None)
    turned = ComplexPair(None, 2.0) * ComplexPair(3.0)
    assert (turned.real, turned.imag) == (None, 6.0)
