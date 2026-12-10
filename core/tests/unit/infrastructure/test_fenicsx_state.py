"""State variables (ADR 0038): keys in the solved states and the optional formulation part."""

from __future__ import annotations

from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx.state import (
    StateVariableOutput,
    is_state_key,
    refuse_state_variables,
    state_key,
    state_variables_of,
)


class _Variable:
    name = "damage"
    unit = "1"
    function: Any = None

    def start(self, time: float, u: Any) -> None:
        """Nothing to record."""

    def advance(self, time: float, u: Any) -> None:
        """Nothing to integrate."""


class _With:
    def state_variables(self, context: Any, setup: Any, u: Any) -> list[_Variable]:
        return [_Variable()]


class _Without:
    pass


def test_state_keys_cannot_be_physics_labels() -> None:
    key = state_key("tissue", "thermal_damage")
    assert key == "tissue:thermal_damage"
    assert is_state_key(key)
    assert not is_state_key("tissue")
    assert not is_state_key("tissue.velocity")  # the velocity of ADR 0028 is not one


def test_a_formulation_without_the_part_has_no_state_variables() -> None:
    assert state_variables_of(_Without(), None, None, None) == []  # type: ignore[arg-type]
    refuse_state_variables(_Without(), None, None, None, "with inertia")  # type: ignore[arg-type]


def test_state_variables_are_refused_where_not_available() -> None:
    [variable] = state_variables_of(_With(), None, None, None)  # type: ignore[arg-type]
    assert variable.name == "damage"
    with pytest.raises(SimulationError, match=r"\(damage\) are not available with inertia"):
        refuse_state_variables(_With(), None, None, None, "with inertia")  # type: ignore[arg-type]


def test_an_empty_output_does_nothing() -> None:
    states: dict[str, Any] = {}
    with StateVariableOutput([], "tissue", None, "main_tissue", (), states) as tracked:  # type: ignore[arg-type]
        assert not tracked
        tracked.start(0.0, None)
        tracked.advance(1.0, None)
        tracked.write(1.0)
    assert states == {}
