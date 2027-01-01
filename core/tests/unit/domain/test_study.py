import math

import pytest

from omphys.domain.shared import Identifier, InvariantViolationError, Quantity, UnitError
from omphys.domain.study import (
    Buckling,
    CouplingStrategy,
    Eigenfrequency,
    EigenSolverSettings,
    EigenStep,
    Eigenvalue,
    LinearSolver,
    LineSearch,
    Normalization,
    Prestress,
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
    assert settings.line_search is LineSearch.BACKTRACKING
    assert settings.absolute_tolerance is None  # Newton's absolute test is off (ADR 0029)
    assert settings.absolute_floor == 0.0  # nor has any other solver one
    assert SolverSettings(absolute_tolerance=1e-14).absolute_floor == 1e-14


@pytest.mark.parametrize(
    ("kw", "message"),
    [
        ({"relative_tolerance": 0.0}, "relative_tolerance"),
        ({"relative_tolerance": 1.0}, "relative_tolerance"),
        ({"absolute_tolerance": 0.0}, "absolute_tolerance"),
        ({"absolute_tolerance": math.inf}, "absolute_tolerance"),
        ({"max_iterations": 0}, "max_iterations"),
        ({"max_iterations": 2.0}, "max_iterations"),
        ({"picard_iterations": -1}, "picard_iterations"),
        ({"picard_iterations": 2.0}, "picard_iterations"),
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
    assert study.coupling_strategy is CouplingStrategy.SEGREGATED
    assert isinstance(study.steps, tuple)
    with pytest.raises(InvariantViolationError, match="at least one step"):
        Study(Identifier("empty"), ())


def test_enums_from_model_file_values() -> None:
    assert TimeScheme("crank_nicolson") is TimeScheme.CRANK_NICOLSON
    assert CouplingStrategy("segregated") is CouplingStrategy.SEGREGATED
    assert LinearSolver("iterative") is LinearSolver.ITERATIVE


def test_eigen_steps_defaults() -> None:
    modes = Eigenfrequency()
    assert (modes.modes, modes.normalization, modes.physics) == (6, Normalization.MASS, ())
    assert modes.around == q("0 Hz") and modes.target == 0.0 and modes.time_order == 2
    assert modes.coupling_strategy is None
    decay = Eigenvalue(modes=2, physics=[Identifier("heat")])
    assert decay.physics == (Identifier("heat"),) and decay.time_order == 1
    assert decay.around == q("0 1/s")
    assert isinstance(modes, EigenStep) and isinstance(decay, EigenStep)
    assert not isinstance(Stationary(), EigenStep)


def test_eigen_steps_targets() -> None:
    assert Eigenfrequency(around=q("1 kHz")).target == pytest.approx((2 * math.pi * 1e3) ** 2)
    assert Eigenvalue(around=q("2 1/min")).target == pytest.approx(2 / 60)
    assert Normalization("max") is Normalization.MAX


@pytest.mark.parametrize("kind", [Eigenfrequency, Eigenvalue])
@pytest.mark.parametrize("modes", [0, -1, 1.5, True])
def test_eigen_steps_need_a_positive_number_of_modes(
    kind: type[Eigenfrequency | Eigenvalue], modes: object
) -> None:
    with pytest.raises(InvariantViolationError, match="modes must be a positive integer"):
        kind(modes=modes)  # type: ignore[arg-type]


def test_eigen_steps_invariants() -> None:
    heat = Identifier("heat")
    with pytest.raises(InvariantViolationError, match="eigenvalue step lists physics more"):
        Eigenvalue(physics=(heat, heat))
    with pytest.raises(UnitError):
        Eigenfrequency(around=q("1 m"))
    with pytest.raises(UnitError):
        Eigenvalue(around=q("1 K"))
    with pytest.raises(InvariantViolationError, match="must not be negative"):
        Eigenfrequency(around=q("-1 Hz"))
    assert Eigenvalue(around=q("-1 1/s")).target == -1.0
    iterative = SolverSettings(linear_solver=LinearSolver.ITERATIVE)
    with pytest.raises(InvariantViolationError, match="direct solver"):
        Eigenfrequency(solver=iterative)


def test_eigensolver_settings_defaults_and_options() -> None:
    settings = Eigenfrequency().eigensolver
    assert settings == EigenSolverSettings()
    assert (settings.tolerance, settings.max_iterations, settings.options) == (1e-10, 1000, ())
    given = EigenSolverSettings(1e-8, 50, (("eps_ncv", "40"), ("st_type", "sinvert")))
    assert given.option_map == {"eps_ncv": "40", "st_type": "sinvert"}
    assert Eigenvalue(eigensolver=given).eigensolver is given


@pytest.mark.parametrize(
    ("given", "message"),
    [
        ({"tolerance": 0}, "tolerance must be in"),
        ({"tolerance": 1.0}, "tolerance must be in"),
        ({"tolerance": "1e-8"}, "tolerance must be in"),
        ({"max_iterations": 0}, "max_iterations must be a positive integer"),
        ({"max_iterations": 2.0}, "max_iterations must be a positive integer"),
        ({"options": (("-eps_ncv", "40"),)}, "without the leading dash"),
        ({"options": (("", "40"),)}, "without the leading dash"),
        ({"options": (("eps ncv", "40"),)}, "without spaces"),
        ({"options": (("eps_ncv", "40"), ("eps_ncv", "20"))}, "eps_ncv more than once"),
    ],
)
def test_eigensolver_settings_invariants(given: dict[str, object], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        EigenSolverSettings(**given)  # type: ignore[arg-type]


def test_buckling_step() -> None:
    step = Buckling()
    assert (step.modes, step.normalization, step.physics) == (4, Normalization.MAX, ())
    assert isinstance(step, EigenStep)
    assert Buckling(normalization=Normalization.STIFFNESS).normalization is Normalization.STIFFNESS
    with pytest.raises(InvariantViolationError, match="buckling normalization must be max"):
        Buckling(normalization=Normalization.MASS)
    with pytest.raises(InvariantViolationError, match="buckling modes must be a positive"):
        Buckling(modes=0)
    with pytest.raises(InvariantViolationError, match="direct solver"):
        Buckling(solver=SolverSettings(linear_solver=LinearSolver.ITERATIVE))


def test_stiffness_normalisation_and_prestress_of_the_other_eigen_steps() -> None:
    for kind in (Eigenfrequency, Eigenvalue):
        with pytest.raises(InvariantViolationError, match="stiffness is for buckling steps"):
            kind(normalization=Normalization.STIFFNESS)
    assert Eigenfrequency().prestress is Prestress.NONE
    assert Eigenfrequency(prestress=Prestress.PREVIOUS).prestress is Prestress.PREVIOUS
