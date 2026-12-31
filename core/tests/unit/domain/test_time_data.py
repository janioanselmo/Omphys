"""What the data that change in time ask of the time steps (``omphys.domain.time_data``)."""

import math

import pytest

from omphys.domain.expressions import Expression, Interpolation, Table
from omphys.domain.shared import Quantity
from omphys.domain.study import AdaptiveStepping, StepController, TimeScheme, TimeSpan, Transient
from omphys.domain.time_data import (
    MOST_STOPS,
    Stretch,
    bends,
    curves,
    solved_instants,
    unseen_stretch,
)


def table(
    times: list[float], values: list[float], how: Interpolation = Interpolation.LINEAR
) -> Expression:
    return Expression.tabulated(
        Table(
            "time",
            tuple(Quantity.of(t, "s") for t in times),
            tuple(Quantity.of(v, "W") for v in values),
            how,
        )
    )


PULSE = table([0, 14, 14.1, 15, 15.1, 100], [0, 0, 1, 1, 0, 0])
STEPPED = Interpolation.PREVIOUS


def stops(value: Expression, end: float = 100.0) -> tuple[float, ...]:
    found = curves(value, 0.0, end)
    return tuple(sorted({t for _, curve in found for t in bends(curve).instants}))


def unseen(
    value: Expression,
    step: float,
    scheme: TimeScheme = TimeScheme.BACKWARD_EULER,
    end: float = 100,
) -> Stretch | None:
    marched = Transient(TimeSpan(Quantity.of(end, "s"), Quantity.of(step, "s")), scheme=scheme)
    ((node, curve),) = curves(value, 0.0, end)
    return unseen_stretch(node, curve, *solved_instants(marched))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("if(abs(t - 14.5[s]) < 0.5[s], 1[W], 0[W])", (14, 15)),
        ("if(t > 14[s] and not (t > 15[s]), 1[W], 0[W])", (14, 15)),
        ("if(t < 5[s], temperature, 2*temperature)", (5,)),  # the condition alone
        ("max(0, 1 - abs(t - 14.5[s])/0.5[s]) * temperature", (14, 14.5, 15)),
        ("min(20[degC] + 5[K/min]*t, 21[degC])", (12,)),
        ("2[W/s]*t + 3[W]", ()),  # a straight line
        ("exp(-((t - 14[s])/1[s])^2)", ()),  # smooth: not recognised
        ("sin(t/1[s]) + if(t < 3[s], 1, 0)", (3,)),
        ("log(if(t < 3[s], 0, 1))", (3,)),  # log(0) is no curve; its argument is
        ("if(x < 1[m], 1[W], 0[W])", ()),
    ],
)
def test_the_bends_of_expressions(text: str, expected: tuple[float, ...]) -> None:
    assert stops(Expression.parse(text)) == pytest.approx(expected)


def test_the_bends_of_tables() -> None:
    assert stops(PULSE) == (14, 14.1, 15, 15.1)
    assert stops(table([0, 14, 15], [0, 1, 0], STEPPED)) == (14, 15)
    assert stops(table([0, 10, 20, 30], [0, 1, 2, 3])) == (30,)  # held from there on
    assert stops(PULSE, end=14.5) == (14, 14.1)
    assert stops(table([200, 300], [0, 1])) == ()
    assert stops(table([0, 50], [2, 2])) == ()


def test_a_measured_table_keeps_the_bends_that_matter() -> None:
    n = 10_000
    times = [100 * i / n for i in range(n + 1)]
    smooth = stops(table(times, [math.sin(t / 10) for t in times]))
    assert len(smooth) < 100  # of 10 000 points
    pulse = [math.sin(t / 10) + (5 if 42.0 <= t < 42.05 else 0) for t in times]
    kept = stops(table(times, pulse))
    assert {41.99, 42.0, 42.04, 42.05} <= {round(t, 6) for t in kept}
    assert len(kept) < 100


def test_more_bends_than_the_limit_are_told() -> None:
    times = [0.1 * i for i in range(1001)]
    zigzag = curves(table(times, [i % 2 for i in range(1001)]), 0.0, 100.0)[0][1]
    found = bends(zigzag)
    assert len(found.instants) == MOST_STOPS
    assert found.left_out == pytest.approx(1.0, rel=0.05)
    few = bends(zigzag, most=2000)
    assert len(few.instants) == 999
    assert few.left_out == 0.0


def test_what_fixed_steps_miss() -> None:
    lost = unseen(PULSE, 10)
    assert lost is not None
    assert (lost.start, lost.end, lost.counted) == (14, 15.1, 0)
    # The start-up halves of Crank-Nicolson solve at 15 s: 5 s for a pulse of 1 s.
    several = unseen(PULSE, 10, TimeScheme.CRANK_NICOLSON)
    assert several is not None
    assert several.counted == pytest.approx(5)
    # Seen at two instants of backward Euler, although it lasts little more than a step.
    twice = unseen(table([0, 9.9, 10, 20, 20.1, 100], [0, 0, 1, 1, 0, 0]), 10)
    assert twice is not None
    assert twice.counted == pytest.approx(20 / 10.1)
    dip = unseen(table([0, 14, 15], [1, 0, 1], STEPPED), 10)
    assert dip is not None
    assert (dip.start, dip.end) == (14, 15)
    assert unseen(Expression.parse("if(abs(t - 14.5[s]) < 0.5[s], 1[W], 0[W])"), 10) is not None


@pytest.mark.parametrize(
    ("value", "step"),
    [
        (PULSE, 0.1),
        (table([0, 10, 20], [0, 1, 0], STEPPED), 10),  # a step long, on the instants
        (table([0, 10, 10.001, 100], [1, 1, 0, 0]), 1),  # a jump right after an instant
        (table([0, 14, 14.1, 100], [0, 0, 1, 1]), 10),  # a jump: the step is only late
        (table([0, 23, 57, 100], [0, 1, 1, 0]), 10),
        (table([5 * i for i in range(21)], [math.sin(0.1 * i) for i in range(21)]), 10),
        (table([0, 50, 50.5, 51, 100], [0, 1, 1.02, 1, 0]), 10),  # too small to tell
    ],
)
@pytest.mark.parametrize("scheme", [TimeScheme.BACKWARD_EULER, TimeScheme.CRANK_NICOLSON])
def test_what_fixed_steps_follow(value: Expression, step: float, scheme: TimeScheme) -> None:
    assert unseen(value, step, scheme) is None


def test_the_instants_of_crank_nicolson() -> None:
    step = Transient(
        TimeSpan(Quantity.of(4, "s"), Quantity.of(1, "s")), scheme=TimeScheme.CRANK_NICOLSON
    )
    times, weights = solved_instants(step)
    assert times == [0, 0.5, 1, 1.5, 2, 3, 4]
    assert weights == [1, 1, 1, 1, 0.5, 0.5]
    assert solved_instants(step, inertia=True) == ([0, 1, 2, 3, 4], [0.5] * 4)


def test_the_controller_passes_no_stop() -> None:
    settings = AdaptiveStepping(initial_step=Quantity.of(10, "s"), land_on=(14.0, 14.1, 30.0))
    controller = StepController(settings, 100, 100)
    assert controller.propose(0, 100) == 7
    assert controller.propose(7, 100) == 14
    assert controller.propose(14, 100) == 14.1
    assert controller.propose(14.1, 14.05) == 14.05  # the target comes first
    assert controller.propose(30, 100) == 40
    assert controller.propose(30 - 1e-9, 100) == pytest.approx(40)  # already there
    assert settings == AdaptiveStepping(initial_step=Quantity.of(10, "s"))
