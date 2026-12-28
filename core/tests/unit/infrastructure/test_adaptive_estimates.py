"""What the rounds of ``mesh.adaptive`` keep of several study steps (ADR 0071); no engine."""

from __future__ import annotations

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx.adaptive import ErrorEstimate, Estimator, _round_entry, _worst


def _estimate(label: str, step: int, relative: float, unknowns: int = 10) -> ErrorEstimate:
    return ErrorEstimate(2.0, relative, None, unknowns, label, ("main", step))


def test_a_step_without_an_estimate_is_not_an_error_of_zero() -> None:
    estimator = Estimator()
    estimator.begin_step("main", 2, ["heat"])
    with pytest.raises(SimulationError, match="physics heat gave no error estimate in step 2"):
        estimator.take()


def test_one_step_is_recorded_as_before() -> None:
    entry = _round_entry([_estimate("heat", 1, 0.1)])
    assert entry == {
        "unknowns": 10,
        "estimated_energy_error": 2.0,
        "estimated_relative_energy_error": 0.1,
    }


def test_each_step_has_its_entry_and_the_worst_is_named() -> None:
    found = [_estimate("heat", 1, 0.1), _estimate("heat", 2, 0.3), _estimate("flow", 2, 0.2)]
    entry = _round_entry(found)
    assert entry["unknowns"] == 20
    assert entry["estimated_relative_energy_error"] == 0.3
    assert [e["step"] for e in entry["steps"]] == [1, 2]
    assert set(entry["steps"][1]["physics"]) == {"heat", "flow"}
    assert _worst(found) == " (physics heat, step 2 of study main)"
    assert _worst(found[:1]) == ""
    assert _worst(found[:2]) == " (step 2 of study main)"
