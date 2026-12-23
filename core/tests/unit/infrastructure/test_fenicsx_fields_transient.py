"""Weights of variable-step BDF2 (ADR 0033); the steps themselves need the engine."""

from __future__ import annotations

import pytest

from omphys.infrastructure.fenicsx.fields_transient import MAX_RATIO, bdf2_weights


@pytest.mark.parametrize("ratio", [0.25, 1.0, MAX_RATIO])
def test_bdf2_is_exact_for_parabolas(ratio: float) -> None:
    before = 0.5
    step = ratio * before
    new, last, older = bdf2_weights(ratio)
    for power, rate in ((0, 0.0), (1, 1.0), (2, 0.0)):  # of t^n at t = 0, the new instant
        values = [float(t**power) for t in (0.0, -step, -step - before)]
        found = (new * values[0] - last * values[1] + older * values[2]) / step
        assert found == pytest.approx(rate, abs=1e-12)


def test_bdf2_grows_steps_below_the_limit_of_its_stability() -> None:
    assert MAX_RATIO < 1 + 2**0.5
    assert bdf2_weights(1.0) == (1.5, 2.0, 0.5)
