"""When a property is below its least value (ADR 0090)."""

from __future__ import annotations

import pytest

from omphys.infrastructure.fenicsx.property_signs import MARGIN, RIPPLE, below


@pytest.mark.parametrize(
    ("lowest", "whole", "largest", "told"),
    [
        (0.0, 0.0, 0.0, False),  # zero everywhere
        (1.0, 1.0, 2.0, False),
        (-1e-16, -1e-16, 1.0, False),  # round-off
        (-0.9 * MARGIN, -0.9 * MARGIN, 1.0, False),
        (-1.1 * MARGIN, -1.1 * MARGIN, 1.0, True),
        (-0.2, 0.0, 1.0, False),  # the ripple of a front
        (-0.93, 0.0, 1.0, True),  # from node to node
        (-0.9 * RIPPLE, 0.1, 1.0, False),
        (-1e-12, -1e-12, 1e-12, True),  # negative everywhere, however small
    ],
)
def test_below(lowest: float, whole: float, largest: float, told: bool) -> None:
    assert below(lowest, whole, largest) is told
