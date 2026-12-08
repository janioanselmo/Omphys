import math

import pytest

from omphys.domain.shared import Identifier, InvariantViolationError, Quantity, UnitError
from omphys.domain.study import (
    CouplingStrategy,
    LinearSolver,
    SolverSettings,
    Stationary,
    Study,
    TimeScheme,
    TimeSpan,
    Transient,
)


def q(text: str) -> Quantity:
    return Quantity.parse(text)


def test_time_span_defaults_and_steps() -> None:
    span = TimeSpan(end=q("600 s"), step=q("1 s"))
    assert span.start == q("0 s")
    assert span.duration == pytest.approx(600)
    assert span.number_of_steps == 600


def test_time_span_with_units_and_last_short_step() -> None:
    span = TimeSpan(start=q("1 min"), end=q("2 min"), step=q("25 s"))
    assert span.duration == pytest.approx(60)
    assert span.number_of_steps == 3


def test_time_span_tolerates_rounding() -> None:
    assert TimeSpan(end=q("0.3 s"), step=q("0.1 s")).number_of_steps == 3
    assert TimeSpan(end=q("1 s"), step=q("1 s")).number_of_steps == 1


def test_time_span_instants_end_exactly_at_end() -> None:
    span = TimeSpan(start=q("1 min"), end=q("2 min"), step=q("25 s"))
    assert span.times == pytest.approx((60, 85, 110, 120))
    assert span.times[-1] == 120
    exact = TimeSpan(end=q("0.3 s"), step=q("0.1 s"))
    assert exact.times == pytest.approx((0, 0.1, 0.2, 0.3))
    assert len(exact.times) == exact.number_of_steps + 1


@pytest.mark.parametrize(
    ("kw", "error", "message"),
    [
        ({"end": q("1 m"), "step": q("1 s")}, UnitError, "time span end"),
        ({"end": q("0 s"), "step": q("1 s")}, InvariantViolationError, "must be after start"),
        ({"end": q("10 s"), "step": q("0 s")}, InvariantViolationError, "must be positive"),
        ({"end": q("10 s"), "step": q("11 s")}, InvariantViolationError, "exceeds the time span"),
        (
            {"start": q("5 s"), "end": q("1 s"), "step": q("1 s")},
            InvariantViolationError,
            "after start",
        ),
    ],
)
def test_time_span_invariants(kw: dict[str, Quantity], error: type, message: str) -> None:
    with pytest.raises(error, match=message):
        TimeSpan(**kw)


def test_solver_settings_defaults() -> None:
    settings = SolverSettings()
    assert settings.linear_solver is LinearSolver.DIRECT
    assert settings.max_iterations == 25


@pytest.mark.parametrize(
    ("kw", "message"),
    [
        ({"relative_tolerance": 0.0}, "relative_tolerance"),
        ({"relative_tolerance": 1.0}, "relative_tolerance"),
        ({"absolute_tolerance": 0.0}, "absolute_tolerance"),
        ({"absolute_tolerance": math.inf}, "absolute_tolerance"),
        ({"max_iterations": 0}, "max_iterations"),
        ({"max_iterations": 2.0}, "max_iterations"),
    ],
)
def test_solver_settings_invariants(kw: dict[str, object], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        SolverSettings(**kw)  # type: ignore[arg-type]


def test_steps() -> None:
    stationary = Stationary(physics=[Identifier("heat")])
    assert stationary.physics == (Identifier("heat"),)
    transient = Transient(TimeSpan(end=q("10 s"), step=q("1 s")))
    assert transient.scheme is TimeScheme.BACKWARD_EULER
    assert transient.output_every == 1
    assert transient.physics == ()


@pytest.mark.parametrize("value", [0, 1.5, True])
def test_transient_output_every(value: object) -> None:
    with pytest.raises(InvariantViolationError, match="output_every"):
        Transient(TimeSpan(end=q("10 s"), step=q("1 s")), output_every=value)  # type: ignore[arg-type]


def test_steps_reject_repeated_physics() -> None:
    heat = Identifier("heat")
    with pytest.raises(InvariantViolationError, match="stationary step lists physics more"):
        Stationary(physics=(heat, heat))
    with pytest.raises(InvariantViolationError, match="transient step lists physics more"):
        Transient(TimeSpan(end=q("10 s"), step=q("1 s")), physics=(heat, heat))


def test_study() -> None:
    study = Study(Identifier("main"), [Stationary()])
    assert study.coupling_strategy is CouplingStrategy.MONOLITHIC
    assert isinstance(study.steps, tuple)
    with pytest.raises(InvariantViolationError, match="at least one step"):
        Study(Identifier("empty"), ())


def test_enums_from_model_file_values() -> None:
    assert TimeScheme("crank_nicolson") is TimeScheme.CRANK_NICOLSON
    assert CouplingStrategy("segregated") is CouplingStrategy.SEGREGATED
    assert LinearSolver("iterative") is LinearSolver.ITERATIVE
