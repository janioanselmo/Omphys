"""The parts of the eliminated state variables that need no FEM engine (ADR 0042)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx.state_elimination import _solve_symbolic
from omphys.infrastructure.fenicsx.user_state import UserStateVariable


@pytest.mark.parametrize("size", [1, 2, 4])
def test_the_small_system_is_solved_with_its_structural_zeros(size: int) -> None:
    generator = np.random.default_rng(size)
    matrix = np.eye(size) * 4 + generator.random((size, size))
    matrix[size - 1, : size - 1] *= generator.random(size - 1) > 0.5
    rows = generator.random(size)
    sparse = [[float(v) if v else None for v in row] for row in matrix]
    found = _solve_symbolic(sparse, [float(v) for v in rows])
    assert found == pytest.approx(np.linalg.solve(matrix, rows))


def test_a_triangular_system_reads_only_what_it_needs() -> None:
    assert _solve_symbolic([[2.0, None], [1.0, 1.0]], [4.0, 5.0]) == [2.0, 3.0]


def _function(*values: float) -> Any:
    vector = SimpleNamespace(array=np.array(values), scatter_forward=lambda: None)
    return SimpleNamespace(x=vector)


def _variable() -> UserStateVariable:
    spec: Any = SimpleNamespace(name="y")
    context: Any = None
    variable = UserStateVariable(
        spec,
        context,
        _function(1.0, 2.0),
        cells=None,
        dofs=np.array([0, 1]),
        name="y",
        eliminated=True,
        base=_function(0.0, 0.0),
        anchor=SimpleNamespace(value=0.0),
    )
    variable.start(0.0, None)
    return variable


def _solve(variable: UserStateVariable, start: float, end: float, *values: float) -> list[float]:
    """March the bookkeeping of one solve; return what it started from."""
    variable.rebase(start, end - start)
    variable.anchor.value = start
    began: list[float] = variable.base.x.array.tolist()
    variable.ended = (end, np.array(values), variable.base_defect + 0.1)
    return began


def test_a_step_doubled_and_rejected_starts_from_the_right_values() -> None:
    y = _variable()
    assert _solve(y, 0.0, 1.0, 9.0, 9.0) == [1.0, 2.0]  # the long step
    assert _solve(y, 0.0, 0.5, 3.0, 4.0) == [1.0, 2.0]  # its first half
    assert _solve(y, 0.5, 1.0, 5.0, 6.0) == [3.0, 4.0]  # the second, from the first's end
    assert _solve(y, 0.5, 1.0, 5.0, 6.0) == [3.0, 4.0]  # solved again
    assert _solve(y, 0.0, 0.4, 7.0, 8.0) == [1.0, 2.0]  # rejected: a shorter one
    y.advance(0.4, None)
    assert y.function.x.array.tolist() == [7.0, 8.0]
    assert y.base.x.array.tolist() == [1.0, 2.0]  # the forms still read the step just taken
    assert y.defect == pytest.approx(0.1)  # of the accepted step only
    assert _solve(y, 0.4, 0.8, 0.0, 0.0) == [7.0, 8.0]


def test_an_event_makes_the_forms_read_the_stored_values() -> None:
    y = _variable()
    _solve(y, 0.0, 1.0, 5.0, 6.0)
    y.advance(1.0, None)
    y.advance(1.0, None)
    assert y.base.x.array.tolist() == [5.0, 6.0]
    assert y.anchor.value == 1.0


def test_a_repeated_window_starts_again() -> None:
    y = _variable()
    y.last_time = SimpleNamespace(value=0.0)
    saved = y.snapshot()
    for _ in range(2):
        assert _solve(y, 0.0, 1.0, 5.0, 6.0) == [1.0, 2.0]
        y.advance(1.0, None)
        assert _solve(y, 1.0, 2.0, 7.0, 7.0) == [5.0, 6.0]
        y.advance(2.0, None)
        y.restore(saved)
    assert y.function.x.array.tolist() == [1.0, 2.0]


def test_a_value_that_is_not_known_is_an_error() -> None:
    y = _variable()
    with pytest.raises(SimulationError, match=r"at t = 0.3 s is not known"):
        y.rebase(0.3, 0.1)
    with pytest.raises(SimulationError, match=r"no solve ended at t = 2 s"):
        y.advance(2.0, None)
