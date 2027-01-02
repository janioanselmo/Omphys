"""Row checks of a monolithic coupled group (``coupled._Block.solve``), without FEniCSx.

The block's Newton solver and row norms are replaced by stand-ins that play
back given residuals, so the scale of each row and the retries are checked on
their own.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx import progress
from omphys.infrastructure.fenicsx.coupled import (
    ROW_RETRIES,
    CouplingStatistics,
    RowBalance,
    _Block,
    _data_scales,
    _row_scales,
    reported_residuals,
)
from omphys.infrastructure.fenicsx.fields_block import _GroupTest


class _Newton:
    """Stand-in for ``NewtonSolver``: each call moves the block to the next row norms."""

    def __init__(self, block: _FakeBlock, states: Sequence[Sequence[float] | None]) -> None:
        self.block = block
        self.states = list(states)
        self.continuation = True
        self.calls: list[bool] = []  # the continuation flag of every call

    def solve(self) -> int:
        self.calls.append(self.continuation)
        state = self.states.pop(0)
        if state is None:  # a failed run, which leaves the fields as they were
            if self.continuation:
                msg = "the continuation did not converge either"
            else:
                msg = "Newton's method did not converge (PETSc reason -6)"
            raise SimulationError(msg)
        self.block.now = list(state)
        return 2


class _FakeBlock(_Block):
    """A two-row block whose norms are given."""

    def __init__(
        self,
        zero: Sequence[float],
        start: Sequence[float],
        states: Sequence[Any],
        data: Sequence[float] = (),
        noise: Sequence[float] = (0.0, 0.0),
        loads: Sequence[float] = (math.inf, math.inf),
        moves: Sequence[Sequence[float]] = (),
    ) -> None:
        self.members = [SimpleNamespace(label="electric"), SimpleNamespace(label="heat")]  # type: ignore[misc]
        self.zero = list(zero)
        self.now = list(start)
        self.data = list(data)
        self.noise = list(noise)
        self.loads = list(loads)
        self.moves = list(moves)
        self.newton = _Newton(self, states)  # type: ignore[assignment]

    def row_norms(self, at_zero: bool = False, linearised: bool = False) -> list[float]:
        if linearised:
            assert self.data, "not needed"
            return list(self.data)
        return list(self.zero if at_zero else self.now)

    def round_off(self) -> list[float]:
        return list(self.noise)

    def balances(self, rtol: float) -> list[RowBalance]:
        rows = zip(self.now, self.loads, self.noise, strict=True)
        return [RowBalance(residual, load, noise) for residual, load, noise in rows]

    def _owned_values(self) -> list[Any]:
        return []

    def _moved(self, before: Sequence[Any]) -> list[float]:
        return list(self.moves.pop(0)) if self.moves else [1.0, 1.0]


def test_row_scales_fall_back_to_the_current_residual() -> None:
    calls = []

    def current() -> list[float]:
        calls.append(1)
        return [7.0, 0.0, 3.0, 5.0]

    scales = _row_scales([2.0, 0.0, float("nan"), 0.0], current)
    assert scales == [2.0, 1.0, 3.0, 5.0]
    assert len(calls) == 1
    assert _row_scales([1.0, 4.0], lambda: pytest.fail("not needed")) == [1.0, 4.0]


def test_a_row_without_data_is_measured_against_its_start() -> None:
    """R_i(0) = 0: the row's scale is its starting residual, as in the segregated loop.

    The heat row has no data of its own (zero-field residual 0) and starts at
    100; Newton's method brings it to 1e-7, 1e-9 of its start. Measured
    absolutely (scale 1) it was "not converged" and the group failed. The other field
    drives it (its load is 100), so it is not set to zero.
    """
    states = [[1e-12, 1e-7]]
    block = _FakeBlock(zero=[5.0, 0.0], start=[5.0, 100.0], states=states, data=[5.0, 100.0])
    statistics = CouplingStatistics()
    block.solve(rtol=1e-8, atol=1e-10, statistics=statistics)
    assert statistics.residuals["heat"] == pytest.approx(1e-9)
    assert statistics.residuals["electric"] == pytest.approx(2e-13)
    assert block.newton.calls == [True]


def test_a_retry_that_cannot_improve_does_not_run_the_continuation() -> None:
    """Retries start from an accepted state: no continuation, and a failure ends them.

    The first run converges the heat row only; the retry's Newton's method
    fails (its line search cannot reduce a residual at round-off). The block
    must neither march the continuation from the accepted state nor report
    the retry's failure as the group's: it reports the rows instead.
    """
    block = _FakeBlock(zero=[1.0, 1.0], start=[1.0, 1.0], states=[[1e-6, 1e-12], None])
    with pytest.raises(SimulationError, match="not every physics' rows converged") as error:
        block.solve(rtol=1e-8, atol=1e-10, statistics=CouplingStatistics())
    assert "electric 1e-06" in str(error.value)
    assert block.newton.calls == [True, False]
    assert block.newton.continuation is True  # restored for the next solve


def test_a_row_at_the_round_off_of_its_terms_is_converged() -> None:
    """No solve lowers it; just above that, it is still an error."""
    states = [[3e-12, 1e-12], None]
    block = _FakeBlock([1e-6, 1.0], [1.0, 1.0], states, [1e-6, 1.0], noise=[4e-12, 0.0])
    block.solve(rtol=1e-8, atol=0.0, statistics=CouplingStatistics())
    assert block.newton.calls == [True]
    block = _FakeBlock([1e-6, 1.0], [1.0, 1.0], states, noise=[2e-12, 0.0])
    with pytest.raises(SimulationError, match="electric 3e-06"):
        block.solve(rtol=1e-8, atol=0.0, statistics=CouplingStatistics())


def test_a_row_accepted_at_round_off_is_reported_relative_to_its_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A product of a reaction: nearly no residual at zero fields, and 0.018 at the others.

    Its residual of 5e-14 was reported as 1.5e15, relative to 3.4e-29.
    """
    monkeypatch.setattr(_Block, "_refuse_unsolved", lambda *_: None)  # needs the matrix
    states = [[5.2e-14, 1e-12]]
    block = _FakeBlock([3.4e-29, 1.0], [5e-4, 1.0], states, [0.018, 7.0], noise=[9e-12, 0.0])
    statistics = CouplingStatistics()
    block.solve(rtol=1e-8, atol=0.0, statistics=statistics)
    assert block.newton.calls == [True]
    assert statistics.residuals["electric"] == pytest.approx(5.2e-14 / 0.018)
    assert statistics.residuals["heat"] == pytest.approx(1e-12)  # below the tolerance: as it was


def test_only_the_accepted_rows_above_the_tolerance_are_reported_anew() -> None:
    kept = reported_residuals([1e-9], [1e-9], [1.0], 1e-8, lambda: pytest.fail("not needed"))
    assert kept == [1e-9]
    relative, norms, scales = [1e3, 1e3, 1e3], [1e-9] * 3, [1e-12] * 3
    shown = reported_residuals(relative, norms, scales, 1e-8, lambda: [1e-3, 1e-15, NAN])
    assert shown == [pytest.approx(1e-6), 1e3, 1e3]  # smaller data, or none: as it was


def test_a_group_with_a_flow_reports_its_rows_in_the_same_way() -> None:
    """Its test of each iteration is another one (``fields_block._GroupTest``)."""

    class Member:
        levels = (0,)

        def __init__(self, label: str, data: float) -> None:
            self.label, self.data = label, data

        def judged(self, scale: float, floor: float) -> tuple[float, float]:
            return scale, floor

        def residual_norm(self, linearised: bool = False) -> float:
            assert linearised
            return self.data

    members: Any = [Member("product", 0.018), Member("heat", 7.0)]
    unknowns = [SimpleNamespace(function_space=None)] * 2
    test = _GroupTest(members, unknowns, [1.0, 1.0])
    test._rtol, test._scales = 1e-8, [3.4e-29, 1.0]
    test._judge([5.2e-14, 1e-12], [9e-12, 0.0])
    assert test.solved
    assert test.reported() == pytest.approx({"product": 5.2e-14 / 0.018, "heat": 1e-12})


def test_a_small_row_is_solved_without_an_absolute_tolerance() -> None:
    """A row of 1e-12 that has not moved is not converged, however small it is."""
    block = _FakeBlock([1e-12, 1.0], [1e-12, 1.0], [[1e-12, 1e-9], [1e-22, 1e-9]])
    block.solve(rtol=1e-8, atol=0.0, statistics=CouplingStatistics())
    assert block.newton.calls == [True, False]


def test_a_retry_converges_the_remaining_row() -> None:
    block = _FakeBlock(zero=[1.0, 1.0], start=[1.0, 1.0], states=[[1e-6, 1e-12], [1e-9, 1e-12]])
    statistics = CouplingStatistics()
    block.solve(rtol=1e-8, atol=1e-10, statistics=statistics)
    assert block.newton.calls == [True, False]
    assert block.newton.continuation is True
    assert statistics.iterations == 4


def test_the_first_run_keeps_the_continuation_and_its_error() -> None:
    block = _FakeBlock(zero=[1.0, 1.0], start=[1.0, 1.0], states=[None])
    with pytest.raises(SimulationError, match=r"\(monolithic\): the continuation"):
        block.solve(rtol=1e-8, atol=1e-10, statistics=CouplingStatistics())


def test_rows_never_converging_name_the_rows() -> None:
    states = [[1e-6, 1e-12]] * (ROW_RETRIES + 1)
    block = _FakeBlock(zero=[1.0, 1.0], start=[1.0, 1.0], states=states)
    with pytest.raises(SimulationError, match="electric 1e-06, heat 1e-12"):
        block.solve(rtol=1e-8, atol=1e-10, statistics=CouplingStatistics())
    assert block.newton.calls == [True] + [False] * ROW_RETRIES


NAN = float("nan")


def test_data_scales_raise_only_the_rows_without_a_zero_field_residual() -> None:
    assert _data_scales([2.0, 1e-9, 1.0], [2.0, NAN, 0.0], lambda: [9.0, 5.0, 0.5]) == [2, 5, 1]
    assert _data_scales([1e-9], [math.inf], lambda: [NAN]) == [1e-9]
    assert _data_scales([2.0], [2.0], lambda: pytest.fail("not needed")) == [2.0]


def test_a_row_at_rest_is_measured_against_its_data() -> None:
    """The start of the step is its solution, at round-off: no solve can lower that residual."""
    block = _FakeBlock([NAN, 1.0], [1e-9, 1.0], states=[[1e-9, 1e-12]], data=[1e6, 7.0])
    statistics = CouplingStatistics()
    block.solve(rtol=1e-8, atol=1e-10, statistics=statistics)
    assert block.newton.calls == [True]
    assert statistics.residuals["electric"] == pytest.approx(1e-15)
    assert statistics.residuals["heat"] == pytest.approx(1e-12)


def test_a_row_that_does_not_meet_its_data_is_still_an_error() -> None:
    block = _FakeBlock([NAN, 1.0], [1e-3, 1.0], states=[[1e-3, 1e-12], None], data=[1e3, 7.0])
    with pytest.raises(SimulationError, match="electric 1e-06, heat 1e-12"):
        block.solve(rtol=1e-8, atol=1e-10, statistics=CouplingStatistics())


def test_the_data_are_not_asked_for_when_the_start_is_enough() -> None:
    block = _FakeBlock([NAN, 1.0], [100.0, 1.0], states=[[1e-7, 1e-12]])
    block.solve(rtol=1e-8, atol=1e-10, statistics=CouplingStatistics())
    assert block.newton.calls == [True]


def _said(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What the run warns of, from here on."""
    said: list[str] = []
    monkeypatch.setattr(progress, "warn_once", lambda message, about="": said.append(message))
    return said


def test_small_equations_are_judged_without_the_prescribed_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1 V prescribed, equations of 1e-8 A: 9e-9 A is below 1e-8 V, and not solved."""
    said = _said(monkeypatch)
    states = [[9e-9, 1e-12], [1e-11, 1e-12], [1e-17, 1e-12]]
    block = _FakeBlock([1.0, 1.0], [1e-8, 1.0], states, loads=[1e-8, 1.0])
    statistics = CouplingStatistics()
    block.solve(rtol=1e-8, atol=0.0, statistics=statistics)
    assert block.newton.calls == [True, False, False]
    assert block.newton.continuation is True
    assert block.newton.full_steps is False
    assert statistics.iterations == 6
    assert not said


@pytest.mark.parametrize(
    ("loads", "noise"),
    [([0.0, 1.0], [0.0, 0.0]), ([1e-20, 1.0], [2e-20, 0.0]), ([1e-8, 1.0], [1e-9, 0.0])],
    ids=["no load", "a load that is round-off", "a residual that is round-off"],
)
def test_nothing_to_judge_is_left_as_it_is(loads: list[float], noise: list[float]) -> None:
    block = _FakeBlock([1.0, 1.0], [1.0, 1.0], [[9e-10, 1e-12]], noise=noise, loads=loads)
    block.solve(rtol=1e-8, atol=0.0, statistics=CouplingStatistics())
    assert block.newton.calls == [True]


def test_fields_that_no_longer_move_are_solved(monkeypatch: pytest.MonkeyPatch) -> None:
    said = _said(monkeypatch)
    states = [[9e-9, 1e-12]] * 2
    block = _FakeBlock([1.0, 1.0], [1.0, 1.0], states, loads=[1e-8, 1.0], moves=[[1e-12, 0.0]])
    block.solve(rtol=1e-8, atol=0.0, statistics=CouplingStatistics())
    assert block.newton.calls == [True, False]
    assert not said


@pytest.mark.parametrize("runs", [[None], [[9e-9, 1e-12]] * ROW_RETRIES], ids=["fails", "stays"])
def test_small_equations_that_stay_unsolved_warn(
    runs: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run goes on, as it did, and names the physics and what to do."""
    said = _said(monkeypatch)
    block = _FakeBlock([1.0, 1.0], [1.0, 1.0], [[9e-9, 1e-12], *runs], loads=[1e-8, 1.0])
    block.solve(rtol=1e-8, atol=0.0, statistics=CouplingStatistics())
    assert block.newton.calls == [True] + [False] * len(runs)
    [message] = said
    assert "electric 0.9." in message
    assert "coupling_strategy: segregated" in message
