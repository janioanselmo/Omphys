"""Adaptive time stepping: settings, the step controller and its counts (ADR 0023).

The controller is driven here by synthetic error estimates; the integration
tests in ``modules/heat`` drive it with the FEniCSx backend.
"""

import math
from collections.abc import Callable

import pytest

from omphys.domain.shared import InvariantViolationError, Quantity, UnitError
from omphys.domain.study import (
    AdaptiveStepping,
    StepController,
    StepStatistics,
    TimeSpan,
    Transient,
)
from omphys.domain.study.adaptive import (
    FAILED,
    GROW,
    INITIAL_FRACTION,
    MIN_FRACTION,
    MIN_ROUNDED,
    REFUSED,
    SAFETY,
    SHRINK,
    WATCHED,
)


def q(text: str) -> Quantity:
    return Quantity.parse(text)


# ----------------------------------------------------------------- settings


def test_adaptive_defaults() -> None:
    settings = AdaptiveStepping()
    assert settings.tolerance == 1e-4
    assert settings.initial_step is None
    assert settings.min_step is None
    assert settings.max_step is None


def test_adaptive_with_steps() -> None:
    settings = AdaptiveStepping(1e-4, q("1 ms"), q("1 us"), q("1 min"))
    assert settings.initial_step is not None
    assert settings.initial_step.si_value == pytest.approx(1e-3)


@pytest.mark.parametrize(
    ("kw", "error", "message"),
    [
        ({"tolerance": 0.0}, InvariantViolationError, "tolerance must be in"),
        ({"tolerance": 1.0}, InvariantViolationError, "tolerance must be in"),
        ({"tolerance": math.nan}, InvariantViolationError, "tolerance must be in"),
        ({"tolerance": True}, InvariantViolationError, "tolerance must be a number"),
        ({"tolerance": "1e-3"}, InvariantViolationError, "tolerance must be a number"),
        ({"initial_step": q("1 m")}, UnitError, "initial_step"),
        ({"min_step": q("0 s")}, InvariantViolationError, "min_step must be positive"),
        ({"max_step": q("-1 s")}, InvariantViolationError, "max_step must be positive"),
        (
            {"absolute_tolerance": q("0 K")},
            InvariantViolationError,
            "absolute_tolerance must be positive",
        ),
        (
            {"min_step": q("2 s"), "max_step": q("1 s")},
            InvariantViolationError,
            "larger than max_step",
        ),
        (
            {"initial_step": q("1 ms"), "min_step": q("1 s")},
            InvariantViolationError,
            "smaller than min_step",
        ),
        (
            {"initial_step": q("2 s"), "max_step": q("1 s")},
            InvariantViolationError,
            "larger than max_step",
        ),
    ],
)
def test_adaptive_invariants(kw: dict[str, object], error: type[Exception], message: str) -> None:
    with pytest.raises(error, match=message):
        AdaptiveStepping(**kw)  # type: ignore[arg-type]


def test_transient_is_fixed_by_default() -> None:
    assert Transient(TimeSpan(end=q("10 s"), step=q("1 s"))).adaptive is None


@pytest.mark.parametrize("name", ["min_step", "initial_step"])
def test_transient_refuses_steps_beyond_the_output_interval(name: str) -> None:
    span = TimeSpan(end=q("10 s"), step=q("1 s"))
    settings = AdaptiveStepping(**{name: q("2 s")})  # type: ignore[arg-type]
    with pytest.raises(InvariantViolationError, match=f"adaptive {name}.*exceeds span.step"):
        Transient(span, adaptive=settings)


def test_transient_accepts_a_max_step_beyond_the_output_interval() -> None:
    span = TimeSpan(end=q("10 s"), step=q("1 s"))
    step = Transient(span, adaptive=AdaptiveStepping(max_step=q("5 s")))
    assert step.adaptive is not None


# ----------------------------------------------------------------- controller


def controller(
    tolerance: float = 1e-3, interval: float = 1.0, duration: float = 10.0, **steps: str
) -> StepController:
    given = {name: q(value) for name, value in steps.items()}
    return StepController(AdaptiveStepping(tolerance, **given), interval, duration)


def test_default_first_and_smallest_steps() -> None:
    c = controller(interval=2.0, duration=100.0)
    assert c.step == pytest.approx(INITIAL_FRACTION * 2.0)
    assert c.min_step == pytest.approx(MIN_FRACTION * 100.0)
    assert c.max_step == math.inf
    assert not c.exhausted


def test_first_step_is_clamped_to_max_step() -> None:
    c = controller(interval=10.0, duration=100.0, max_step="0.05 s")
    assert c.step == pytest.approx(0.05)


def test_propose_lands_exactly_on_the_output_instant() -> None:
    c = controller(initial_step="0.3 s")
    assert c.propose(0.0, 1.0) == pytest.approx(0.3)
    assert c.propose(0.0, 0.32) == 0.32  # exactly the target
    assert c.propose(0.7, 1.0) == 1.0
    assert c.propose(0.69, 1.0) == 1.0  # a sliver of 0.01 is absorbed
    assert c.propose(0.5, 1.0) == pytest.approx(0.75)  # 0.5 left: two halves of 0.25


def test_accept_grows_with_the_error_ratio_and_order() -> None:
    c = controller(initial_step="0.1 s")
    assert c.judge(0.1, 1e-3 / 8, order=2)  # ratio 1/8, order 2: ideal factor 0.9 * 2
    assert c.step == pytest.approx(0.1 * SAFETY * 2)
    c = controller(initial_step="0.1 s")
    assert c.judge(0.1, 1e-3 / 4, order=1)  # ratio 1/4, order 1: the same factor
    assert c.step == pytest.approx(0.1 * SAFETY * 2)


def test_accept_growth_is_bounded() -> None:
    c = controller(initial_step="0.1 s")
    assert c.judge(0.1, 1e-12, order=1)
    assert c.step == pytest.approx(0.1 * GROW)
    c = controller(initial_step="0.1 s")
    assert c.judge(0.1, 0.0, order=2)
    assert c.step == pytest.approx(0.1 * GROW)


def test_accept_with_a_small_growth_keeps_the_step() -> None:
    c = controller(initial_step="0.1 s")
    ratio = (1.1 / SAFETY) ** -3  # ideal factor 1.1 at order 2
    assert c.judge(0.1, 1e-3 * ratio, order=2)
    assert c.step == 0.1


def test_accept_close_to_the_tolerance_shrinks() -> None:
    c = controller(initial_step="0.1 s")
    assert c.judge(0.1, 1e-3, order=1)  # just at the tolerance: accepted
    assert c.step == pytest.approx(0.1 * SAFETY)


def test_reject_shrinks_and_counts() -> None:
    c = controller(initial_step="0.1 s")
    assert not c.judge(0.1, 8e-3, order=2)  # ratio 8: ideal factor 0.9 / 2
    assert c.step == pytest.approx(0.1 * SAFETY / 2)
    assert not c.judge(c.step, 1.0, order=1)  # huge: bounded shrinkage
    assert c.step == pytest.approx(0.1 * SAFETY / 2 * SHRINK)
    assert not c.judge(c.step, math.nan, order=1)
    assert c.statistics.rejected == 3
    assert c.statistics.accepted == 0


def test_shortened_step_only_teaches_shrinkage() -> None:
    c = controller(initial_step="0.4 s")
    assert c.judge(0.01, 1e-9, order=2)  # a short step before an output instant
    assert c.step == pytest.approx(0.4)
    c = controller(initial_step="0.4 s")
    assert c.judge(0.2, 1e-3, order=2)  # accepted, but a 0.4 s step would not be
    assert c.step == pytest.approx(0.2 * SAFETY)


def test_steps_stay_within_bounds() -> None:
    c = controller(initial_step="0.1 s", max_step="0.15 s", min_step="0.01 s")
    assert c.judge(0.1, 0.0, order=1)
    assert c.step == pytest.approx(0.15)
    c = controller(initial_step="0.1 s", min_step="0.05 s")
    assert c.judge(0.1, 1e-3, order=1)
    assert c.judge(c.step, 1e-3, order=1)
    assert c.step == pytest.approx(0.1 * SAFETY**2)
    assert not c.judge(c.step, 1.0, order=1)
    assert c.exhausted


def test_fail_shrinks_by_a_fixed_factor_until_exhausted() -> None:
    c = controller(initial_step="0.1 s", min_step="0.001 s")
    c.fail(0.1)
    assert c.step == pytest.approx(0.1 * FAILED)
    c.fail(0.02)  # a shortened step failed: shrink from it
    assert c.step == pytest.approx(0.02 * FAILED)
    assert not c.exhausted
    c.fail(c.step)  # 1.25 ms
    assert not c.exhausted
    c.fail(c.step)
    assert c.exhausted
    assert c.statistics.failed == 4


def test_a_whole_march_hits_every_output_instant() -> None:
    """March a synthetic problem whose error grows like dt^2; the instants are hit exactly."""
    span = TimeSpan(end=q("1 s"), step=q("0.25 s"))
    c = StepController(AdaptiveStepping(1e-3), span.step.si_value, span.duration)
    now, reached = span.times[0], []
    for target in span.times[1:]:
        while now < target:
            new = c.propose(now, target)
            assert now < new <= target
            if c.judge(new - now, 0.5 * (new - now) ** 2, order=1):
                now = new
        reached.append(now)
    assert reached == list(span.times[1:])
    stats = c.statistics
    assert stats.accepted > 4
    assert stats.smallest <= stats.largest <= 0.25


def march(c: StepController, span: TimeSpan, rate: float, most: int = 2000) -> int:
    """March with the error ``(rate dt)^2`` of a step; return the steps taken, at most ``most``."""
    now, taken = span.times[0], 0
    for target in span.times[1:]:
        while now < target and taken < most:
            new = c.propose(now, target)
            taken += 1
            if c.judge(new - now, (rate * (new - now)) ** 2, order=1):
                now = new
    return taken


@pytest.mark.parametrize("small", [1e-6, 1e-7])
@pytest.mark.parametrize("start", [0.0, 100.0])
def test_a_small_step_late_in_the_span_grows_again(start: float, small: float) -> None:
    """The end of the step is rounded: a step shorter by that only is not a shortened one."""
    span = TimeSpan(start=Quantity.of(start, "s"), end=Quantity.of(start + 10, "s"), step=q("5 s"))
    c = StepController.over(AdaptiveStepping(1e-3), span)
    c.step = small  # as after a failed solve
    steps = march(c, span, rate=0.01)
    assert steps < 30
    assert c.statistics.largest > 1.0


@pytest.mark.parametrize("start", [10.0, 1000.0, 12345.678])
def test_every_step_that_is_not_shortened_may_grow(start: float) -> None:
    c = StepController(AdaptiveStepping(1e-3), 1.0, 1.0, start)
    for k in range(200):
        c.step = before = 1e-7 * (1 + k / 200)
        now = start + k * 1e-4
        assert c.judge(c.propose(now, start + 1) - now, 0.0, order=1)
        assert c.step > 2.9 * before


def test_a_shortened_step_of_the_length_of_an_earlier_whole_one_does_not_grow() -> None:
    c = controller(initial_step="0.25 s")
    assert c.judge(c.propose(0.0, 1.0), 0.0, order=1)  # whole
    c.step = 0.4
    assert c.judge(c.propose(0.5, 0.75) - 0.5, 0.0, order=1)  # cut to 0.25 s
    assert c.step == 0.4


def test_the_smallest_step_moves_the_time_and_so_do_its_halves() -> None:
    span = TimeSpan(start=q("1e6 s"), end=q("1000001 s"), step=q("0.1 s"))
    c = StepController.over(AdaptiveStepping(min_step=q("1e-14 s")), span)
    assert c.min_step == MIN_ROUNDED * math.ulp(1e6)
    c.step = c.min_step
    now = span.times[0]
    new = c.propose(now, span.times[1])
    assert now < now + (new - now) / 2 < new
    c.fail(new - now)
    assert c.exhausted
    assert "the rounding of the time" in c.why_stopped(now, failure="why")


def test_the_digits_count_where_the_time_is() -> None:
    """A long span does not raise the smallest step at its start (Robertson's problem)."""
    span = TimeSpan(start=q("0 s"), end=q("1e11 s"), step=q("1e10 s"))
    c = StepController.over(
        AdaptiveStepping(min_step=q("1e-12 s"), initial_step=q("1e-6 s")), span
    )
    assert c.min_step == 1e-12
    assert c.propose(0.0, 1e10) == 1e-6
    assert c.propose(1e9, 1e10) - 1e9 == c.min_step == MIN_ROUNDED * math.ulp(1e9)


def test_it_says_where_the_limit_comes_from() -> None:
    assert "min_step (1e-09 s, 1e-10 of the span) at t = 2 s after a failed solve: why" in (
        controller().why_stopped(2.0, failure="why")
    )
    said = controller(min_step="1 ms").why_stopped(2.0, error=0.5)
    assert "min_step (0.001 s) at t = 2 s: the error estimate 0.5 stays above" in said
    assert "absolute_tolerance" in said


# ----------------------------------------------------------------- statistics


def _march(
    limit: Callable[[float], float],
    duration: float = 100.0,
    attempts: int = 1000,
    first: str = "1 us",
    failure: bool = True,
) -> tuple[list[str], StepController]:
    """March where a step longer than ``limit(now)`` is refused, and return what is said of it."""
    c = controller(interval=duration, duration=duration, initial_step=first, min_step="1e-30 s")
    now, said = 0.0, []
    for _ in range(attempts):
        if now >= duration:
            break
        new = c.propose(now, duration)
        message = c.dragging()
        if message is not None:
            said.append(message)
        taken = new - now
        if taken <= limit(now):
            assert c.judge(taken, 1e-9, order=1)
            now = new
        elif failure:
            c.fail(taken)
        else:
            c.judge(taken, 1.0, order=1)
    return said, c


@pytest.mark.parametrize("failure", [True, False], ids=["failed", "rejected"])
def test_a_run_that_hardly_moves_says_so(failure: bool) -> None:
    said, _ = _march(lambda now: 1e-6, failure=failure)
    assert len(said) == 1000 - WATCHED
    assert said[0].startswith("the adaptive time step hardly moves at t = ")
    counted = "0 were rejected" not in said[0], " and 0 failed" not in said[0]
    assert counted == (not failure, failure)
    assert "more attempts. The run goes on. " in said[0]


def test_a_small_step_alone_says_nothing() -> None:
    """Steps of 1e-7 s in a span of 1e11 s, as in Robertson's problem, that are accepted."""
    c = controller(duration=1e11, interval=1e11, initial_step="1e-7 s", min_step="1e-30 s")
    now = 0.0
    for _ in range(3 * WATCHED):
        new = c.propose(now, 1e11)
        assert c.dragging() is None
        assert c.judge(new - now, 0.7e-3, order=1)
        now = new
    assert now < 1.0


def test_jumps_say_nothing() -> None:
    """Only a step of 1e-9 s crosses each whole second; the steps after it grow again."""
    said, c = _march(lambda now: max(1.0 - now % 1, 1e-9), attempts=10**5, failure=False)
    assert c.statistics.rejected > 100
    assert said == []


def test_refused_steps_that_move_say_nothing() -> None:
    said, c = _march(lambda now: 0.1, attempts=10**5)
    assert c.statistics.failed > REFUSED * (c.statistics.failed + c.statistics.accepted)
    assert said == []


def test_statistics_add() -> None:
    first, second = StepStatistics(), StepStatistics()
    assert first.smallest == math.inf
    first.accept(0.1)
    first.accept(0.3)
    first.rejected = 2
    second.accept(0.05)
    second.failed = 1
    first.add(second)
    assert (first.accepted, first.rejected, first.failed) == (3, 2, 1)
    assert (first.smallest, first.largest) == (0.05, 0.3)


def test_absolute_tolerance_bounds_the_error_with_the_relative_one() -> None:
    """ADR 0023, answer 2: a step passes when its error <= atol + rtol * max|u|."""
    settings = AdaptiveStepping(1e-4, absolute_tolerance=q("0.01 K"))
    c = StepController(settings, 1.0, 10.0)
    allowed = 0.01 + 1e-4 * 300.0  # K, for a field of 300 K
    assert c.relative_error(allowed, 300.0) == pytest.approx(1e-4)
    assert c.judge(0.1, c.relative_error(allowed * 0.999, 300.0), order=1)
    assert not c.judge(0.1, c.relative_error(allowed * 1.001, 300.0), order=1)


def test_relative_error_without_absolute_tolerance_is_relative_to_the_field() -> None:
    c = StepController(AdaptiveStepping(1e-4), 1.0, 10.0)
    assert c.relative_error(0.03, 300.0) == pytest.approx(1e-4)
    assert c.relative_error(0.0, 0.0) == 0.0
    assert c.relative_error(1e-9, 0.0) == math.inf
    with_absolute = StepController(AdaptiveStepping(absolute_tolerance=q("1 K")), 1.0, 10.0)
    assert with_absolute.relative_error(1e-9, 0.0) < math.inf  # a field at zero is fine


def test_an_absolute_tolerance_bounds_only_the_fields_of_its_unit() -> None:
    settings = AdaptiveStepping(1e-4, absolute_tolerance=q("1 nm"))
    assert settings.for_unit("m") is settings
    assert settings.for_unit("mm") is settings
    temperature = settings.for_unit("K")
    assert temperature.absolute_tolerance is None
    assert temperature.tolerance == settings.tolerance
    assert AdaptiveStepping().for_unit("K") == AdaptiveStepping()
    c = StepController(settings, 1.0, 10.0)
    assert c.relative_error(1e-9, 0.0) == pytest.approx(1e-4)  # 1 nm / (1 nm / 1e-4)
    assert c.relative_error(1e-9, 0.0, 0.0) == math.inf  # the floor of a field in kelvin
    assert c.relative_error(0.03, 300.0, 0.0) == pytest.approx(1e-4)
