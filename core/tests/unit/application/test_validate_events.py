"""Global variables and events in the model file (ADR 0043)."""

from __future__ import annotations

from typing import Any

import pytest

from omphys.domain.physics import Aggregate, EventTimes, GlobalVariable
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity

from .test_validate_model import base, messages, run


def i(name: str) -> Identifier:
    return Identifier(name)


def with_event(globals_: dict[str, Any] | None = None, **event: Any) -> dict[str, Any]:
    data = base()
    data["studies"] = {
        "main": {"steps": [{"type": "transient", "span": {"end": "10 s", "step": "1 s"}}]}
    }
    data["materials"]["copper"]["properties"] = {"density": "8960 kg/m^3"}
    data["probes"] = {"at": {"point": ["0 m", "0 m", "0 m"]}}
    data["state_variables"] = {
        "memory": {"physics": "heat", "rate": "(temperature - peak)/1[K*s]", "initial": 0}
    }
    data["global_variables"] = (
        {"peak": {"unit": "K", "initial": "300 K"}} if globals_ is None else globals_
    )
    entry: dict[str, Any] = {
        "physics": "heat",
        "at": {"start": "1 s", "period": "2 s"},
        "set": "peak",
        "value": "temperature + memory*1[K]",
        "probe": "at",
    }
    entry.update(event)
    data["events"] = {"reset": {k: v for k, v in entry.items() if v is not None}}
    return data


def test_a_valid_model() -> None:
    report = run(with_event())
    assert report.ok, messages(report)
    model = report.model
    assert model is not None
    [peak] = model.global_variables
    assert peak.name == i("peak")
    assert peak.initial == Quantity.of(300, "K")
    [event] = model.events
    assert event.target == i("peak")
    assert event.probe == i("at")
    assert model.events_of("heat") == [event]
    assert i("peak") in model.own_fields(model.physics_setup("heat"))  # never a need


def test_an_event_over_a_region_at_listed_times() -> None:
    data = with_event(at={"times": ["1 s", "2.5 s"]}, probe=None, region="slab", aggregate="mean")
    report = run(data)
    assert report.ok, messages(report)
    assert report.model is not None
    [event] = report.model.events
    assert event.region == i("slab")
    assert event.aggregate is Aggregate.MEAN
    assert event.when.within(0.0, 10.0) == pytest.approx((1.0, 2.5))


def test_a_global_variable_in_a_region_integral() -> None:
    data = with_event()
    data["output"] = {"region_integrals": {"excess": {"expression": "temperature - peak"}}}
    report = run(data)
    assert report.ok, messages(report)


@pytest.mark.parametrize(
    ("event", "message"),
    [
        ({"set": "other"}, "other is not a global variable"),
        ({"probe": "nowhere"}, "nowhere is not a point probe"),
        ({"probe": None, "region": "core"}, "region core is not a region of physics heat"),
        ({"region": "slab"}, "give either probe or region"),
        ({"value": "memory"}, "not that of peak"),
        ({"value": "pressure"}, "unknown variable 'pressure'"),
        ({"value": "temperature +"}, "events.reset.value"),
        ({"physics": "flow"}, "unknown physics flow"),
        ({"at": {"start": "1 s"}}, "{start, period}"),
        ({"at": {"start": "1 s", "period": "-1 s"}}, "must be positive"),
        ({"at": {"times": ["2 s", "1 s"]}}, "strictly increasing"),
        ({"at": {"times": ["1 m"]}}, "event time"),
        ({"aggregate": "median"}, "events.reset.aggregate"),
    ],
)
def test_event_problems(event: dict[str, Any], message: str) -> None:
    assert message in messages(run(with_event(**event)))


@pytest.mark.parametrize(
    ("globals_", "message"),
    [
        ({"x": {"unit": "1", "initial": 0}}, "global variable x: the name is taken"),
        ({"memory": {"unit": "1", "initial": 0}}, "global variable memory: the name is taken"),
        ({"peak": {"unit": "K", "initial": "1 m"}}, "is not in K"),
    ],
)
def test_global_variable_problems(globals_: dict[str, Any], message: str) -> None:
    assert message in messages(run(with_event(globals_)))


def test_instants_of_a_periodic_event() -> None:
    def q(value: float) -> Quantity:
        return Quantity.of(value, "s")

    times = EventTimes(start=q(0.3), period=q(0.3))
    assert times.within(0.0, 1.0) == pytest.approx((0.3, 0.6, 0.9))
    assert times.within(0.3, 0.6) == pytest.approx((0.6,))  # (first, last]
    assert times.within(0.0, 0.2) == ()
    ending = EventTimes(start=q(0.3), period=q(0.3), end=q(0.6))
    assert ending.within(0.0, 1.0) == pytest.approx((0.3, 0.6))
    listed = EventTimes(times=(q(0.1), q(0.5)))
    assert listed.within(0.1, 1.0) == pytest.approx((0.5,))
    with pytest.raises(InvariantViolationError, match="times in one step"):
        EventTimes(start=q(0.0), period=q(1e-9)).within(0.0, 1.0)


def test_an_instant_on_a_step_boundary_belongs_to_one_step_only() -> None:
    # start + 2 period = 0.014998000000000001, one bit above the boundary 0.014998
    times = EventTimes(start=Quantity.of(0.004998, "s"), period=Quantity.of(0.005, "s"))
    boundary = 0.014998
    assert times.within(0.010006, boundary) == pytest.approx((boundary,))
    assert times.within(boundary, 0.0150007) == ()
    listed = EventTimes(times=(Quantity.of(boundary * (1 + 1e-15), "s"),))
    assert listed.within(0.010006, boundary) == pytest.approx((boundary,))
    assert listed.within(boundary, 0.02) == ()


def test_an_event_in_steps_shorter_than_a_picosecond() -> None:
    """The tolerance was at least 1e-12 s: one event was lost, the other came early."""
    listed = EventTimes(times=(Quantity.of(3e-16, "s"), Quantity.of(1.1e-15, "s")))
    assert listed.within(0.0, 5e-16) == pytest.approx((3e-16,))
    assert listed.within(5e-16, 1e-15) == ()
    assert listed.within(1e-15, 1.5e-15) == pytest.approx((1.1e-15,))


def test_a_global_variable_checks_its_unit() -> None:
    peak = GlobalVariable(i("peak"), "V", Quantity.of(1, "V"))
    assert peak.dimension == Quantity.of(1, "V").dimension
    with pytest.raises(InvariantViolationError, match="is not in"):
        GlobalVariable(i("peak"), "V", Quantity.of(1, "m"))
