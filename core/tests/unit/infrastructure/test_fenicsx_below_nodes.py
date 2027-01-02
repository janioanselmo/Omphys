"""A state variable that is negative between its nodes (ADR 0042): what is noted, and when."""

from __future__ import annotations

import math
from functools import partial
from types import SimpleNamespace

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx.below_nodes import Dip, Seen, after, stopped, warning
from omphys.infrastructure.fenicsx.nonlinear import NewtonFailedError
from omphys.infrastructure.fenicsx.state_failure import (
    PhysicsFailedError,
    failed_physics,
    with_state_faults,
)

pure = partial(after, pure=True)
with_unit = partial(after, pure=False)


def test_the_first_instant_and_the_lowest_value_are_kept() -> None:
    seen = Seen()
    for time, between, high in [(0, 0.0, 0.0), (1, -0.1, 2.0), (2, -3.0, 40.0), (3, -1.0, 50.0)]:
        seen = pure(seen, time, 0.0, between, high)
    assert seen == Seen(dip=Dip(since=1, time=2, value=-3.0, largest=40.0))


def test_a_variable_negative_at_a_node_is_left_alone() -> None:
    seen = pure(Seen(), 1, 0.0, -1.0, 10.0)
    assert seen.dip is not None
    assert pure(seen, 2, -0.1, -1.0, 10.0) == Seen(signed=True)
    assert pure(Seen(), 1, -5.0, -6.0, -1.0) == Seen(signed=True)


def test_round_off_is_not_a_negative_value() -> None:
    assert pure(Seen(), 1, 0.0, -1e-16, 1.0) == Seen()
    assert pure(Seen(), 1, 0.0, -0.1, 1e12) == Seen()  # the values have 16 digits
    assert pure(Seen(), 1, -1e-13, -1.0, 10.0).dip is not None  # nor at a node
    assert pure(Seen(), 1, 0.0, math.nan, math.nan) == Seen()


def test_without_a_unit_a_hundredth_counts_however_large_the_variable_is_elsewhere() -> None:
    assert pure(Seen(), 1, 0.0, -20.0, 1e5).dip is not None
    assert pure(Seen(), 1, 0.0, -1e-3, 1e5) == Seen()
    assert with_unit(Seen(), 1, 0.0, -20.0, 1e5) == Seen()
    assert with_unit(Seen(), 1, 0.0, -200.0, 1e5).dip is not None


def test_the_note_says_which_how_much_when_and_what_to_do() -> None:
    dip = Dip(since=5.0, time=60.0, value=-12.345, largest=17.4)
    text = warning("dose", "heat", "1", dip)
    for part in (
        "WARNING: state variable dose (physics heat)",
        "down to -12.3 at t = 60 s",
        "largest value was 17.4 (first at t = 5 s)",
        "degree: 1",
        "exp(-dose)",
    ):
        assert part in text
    assert "-12.3 mol/m^3 at" in warning("c", "heat", "mol/m^3", dip)


def test_the_error_of_newton_says_the_same_and_no_more_than_that_it_may_be_the_cause() -> None:
    dip = Dip(since=5.0, time=60.0, value=-12.345, largest=17.4)
    text = stopped("dose", "heat", "1", dip)
    assert text.startswith("State variable dose (physics heat), which the equations read, is")
    assert "down to -12.3 at t = 60 s" in text and "degree: 1" in text
    assert "may be what stopped the method" in text and "WARNING" not in text


def test_only_a_failure_of_newton_looks_at_the_state_variables() -> None:
    """The contexts are not touched for another error, and the message stays."""
    other = SimulationError("the linear solver did not converge")
    assert with_state_faults(other, [None]) == str(other)  # type: ignore[list-item]
    context = SimpleNamespace(setup=SimpleNamespace(label="heat"), store={})
    try:
        raise SimulationError("at t = 1 s: no") from NewtonFailedError("no")
    except SimulationError as error:
        assert with_state_faults(error, [context]) == "at t = 1 s: no"  # type: ignore[list-item]


def test_the_physics_that_failed() -> None:
    """The ones of the solve itself, whatever group they are in; none if nothing says."""
    for cause in (NewtonFailedError("no", physics=["heat"]), PhysicsFailedError("no", ["heat"])):
        try:
            raise PhysicsFailedError("no", ["heat", "c"]) from cause
        except SimulationError as error:
            assert failed_physics(error) == ("heat",)
    assert failed_physics(NewtonFailedError("no")) == ()
    assert failed_physics(None) == ()
