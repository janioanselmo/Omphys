"""Parts of the FEniCSx backend that do not need dolfinx."""

from __future__ import annotations

import math
from importlib.metadata import EntryPoint
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.study import LinearSolver, SolverSettings
from omphys.infrastructure.fenicsx import backend
from omphys.infrastructure.fenicsx.backend import load_formulation, petsc_options

FORMULATION = object()


def test_direct_solver_uses_mumps() -> None:
    options = petsc_options(SolverSettings(linear_solver=LinearSolver.DIRECT))
    assert options == {
        "ksp_type": "preonly",
        "pc_type": "lu",
        "pc_factor_mat_solver_type": "mumps",
    }


def test_iterative_solver_uses_cg_with_the_tolerances() -> None:
    settings = SolverSettings(
        linear_solver=LinearSolver.ITERATIVE, relative_tolerance=1e-6, absolute_tolerance=1e-9
    )
    assert petsc_options(settings) == {
        "ksp_type": "cg",
        "pc_type": "gamg",
        "ksp_rtol": 1e-6,
        "ksp_atol": 1e-9,
    }


def test_load_formulation_by_physics_name(monkeypatch: pytest.MonkeyPatch) -> None:
    eps = [EntryPoint("thing", f"{__name__}:FORMULATION", "test.fenicsx")]
    monkeypatch.setattr(backend, "entry_points", lambda group: eps)
    assert load_formulation("thing", group="test.fenicsx") is FORMULATION


def test_missing_formulation_is_a_simulation_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(backend, "entry_points", lambda group: [])
    with pytest.raises(SimulationError, match="no FEniCSx formulation is installed for physics"):
        load_formulation("acoustics")


def test_newton_options_use_the_study_tolerances_and_linear_solver() -> None:
    from omphys.infrastructure.fenicsx.nonlinear import newton_options

    settings = SolverSettings(relative_tolerance=1e-7, absolute_tolerance=1e-9, max_iterations=12)
    options = newton_options(settings, petsc_options(settings))
    assert options["snes_type"] == "newtonls"
    assert options["snes_rtol"] == 1e-7
    assert options["snes_atol"] == 1e-9
    assert options["snes_max_it"] == 12
    assert options["pc_factor_mat_solver_type"] == "mumps"
    assert options["snes_linesearch_type"] == "bt"  # kept: the fallback is the continuation


def test_newton_options_line_search() -> None:
    from omphys.domain.study import LineSearch
    from omphys.infrastructure.fenicsx.nonlinear import newton_options

    default = newton_options(SolverSettings(), {})
    basic = newton_options(SolverSettings(line_search=LineSearch.BASIC), {})
    assert basic == {**default, "snes_linesearch_type": "basic"}
    assert default["snes_linesearch_type"] == "bt"


def test_newton_options_without_absolute_tolerance_use_the_scale_free_tests() -> None:
    from omphys.infrastructure.fenicsx.nonlinear import (
        NO_ABSOLUTE_TOLERANCE,
        STEP_TOLERANCE,
        newton_options,
    )

    settings = SolverSettings()
    assert settings.absolute_tolerance is None
    options = newton_options(settings, petsc_options(settings))
    assert options["snes_atol"] == NO_ABSOLUTE_TOLERANCE <= 1e-150
    assert options["snes_stol"] == STEP_TOLERANCE == 1e-8
    assert options["snes_rtol"] == 1e-8


def test_iterative_solver_has_no_absolute_floor_without_absolute_tolerance() -> None:
    """A floor of 1e-10, in the units of the field, left small fields unsolved."""
    options = petsc_options(SolverSettings(linear_solver=LinearSolver.ITERATIVE))
    assert options["ksp_atol"] == 0.0


@pytest.mark.parametrize(
    ("start", "reference", "expected"),
    [
        (1.0, 1e-3, 1e-11),  # a start worse than zero: relative to F(0)
        (1e-3, 1.0, 1e-8),  # a start better than zero keeps rtol
        (1.0, 0.0, 1e-8),  # homogeneous problem: F(0) is no reference
        (1.0, math.inf, 1e-8),
        (1.0, math.nan, 1e-8),
    ],
)
def test_scaled_rtol_is_relative_to_the_smaller_of_start_and_zero(
    start: float, reference: float, expected: float
) -> None:
    from omphys.infrastructure.fenicsx.nonlinear import scaled_rtol

    assert scaled_rtol(1e-8, start, reference) == pytest.approx(expected, rel=1e-12)


@pytest.mark.parametrize(
    ("reason", "iterations", "final", "atol", "poor"),
    [
        (2, 1, 3.65e-11, 1e-10, True),  # the species slab: 1.77e-9 -> 3.65e-11 by atol
        (2, 0, 1.77e-9, 1e-8, False),  # a start below atol: accepted, as asked
        (2, 3, 1e-14, 1e-10, False),  # residual down by 1e-5: atol is not loose
        (3, 1, 3.65e-11, 1e-10, False),  # stopped by rtol
        (4, 1, 3.65e-11, 1e-10, False),  # stopped by the step
        (2, 1, 3.65e-11, 1e-300, False),  # no absolute tolerance given
    ],
)
def test_poor_absolute_stop_flags_a_loose_explicit_absolute_tolerance(
    reason: int, iterations: int, final: float, atol: float, poor: bool
) -> None:
    from omphys.infrastructure.fenicsx.nonlinear import poor_absolute_stop

    assert poor_absolute_stop(reason, iterations, 1.77e-9, final, atol) is poor


def test_newton_statistics_add_up_and_name_the_strategy() -> None:
    from omphys.infrastructure.fenicsx.nonlinear import NewtonStatistics

    total = NewtonStatistics()
    total.add(NewtonStatistics(iterations=4, solves=1))
    assert total.strategy == "line_search"
    total.add(NewtonStatistics(iterations=30, solves=1, continued=1, pseudo_steps=7))
    assert total == NewtonStatistics(iterations=34, solves=2, continued=1, pseudo_steps=7)
    assert total.strategy == "line_search+pseudo_transient"
    total.add(NewtonStatistics(line_searches=frozenset({"basic"})))
    assert total.line_search == "basic"
    total.add(NewtonStatistics(line_searches=frozenset({"bt"})))
    assert total.line_search == "backtracking, basic"


AXISYMMETRIC_MODEL = """schema_version: 2
name: disc
geometry: {space: 2d_axisymmetric, regions: [disc], boundaries: [rim]}
materials:
  m: {regions: disc, properties: {thermal_conductivity: 1 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions: [{type: temperature, boundaries: rim, temperature: 300 K}]
studies:
  main: {steps: [{type: stationary}]}
"""


def _axisymmetric_model(tmp_path: Path) -> Any:
    from omphys.interfaces.api import validate

    path = tmp_path / "model.yaml"
    path.write_text(AXISYMMETRIC_MODEL, encoding="utf-8")
    report = validate(path)
    assert report.model is not None, report.problems
    return report.model


def test_axisymmetric_needs_a_formulation_that_supports_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from omphys.infrastructure.fenicsx.backend import FenicsxSolverBackend

    monkeypatch.setattr(backend, "load_formulation", lambda name: object())
    with pytest.raises(SimulationError, match="does not support 2d_axisymmetric"):
        FenicsxSolverBackend().solve(_axisymmetric_model(tmp_path), None, tmp_path)  # type: ignore[arg-type]


def test_heat_supports_axisymmetric_models() -> None:
    assert load_formulation("heat_transfer").supports_axisymmetric  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("space", "dimension", "unit"),
    [("2d_axisymmetric", 2, "m^2"), ("3d", 3, "m^2"), ("2d", 2, "m"), ("1d", 1, "1")],
)
def test_boundary_measure_unit(space: str, dimension: int, unit: str, tmp_path: Path) -> None:
    from types import SimpleNamespace

    from omphys.application.ports.simulation import MeshedGeometry
    from omphys.infrastructure.fenicsx.context import FenicsxContext
    from omphys.interfaces.api import validate

    path = tmp_path / "model.yaml"
    path.write_text(AXISYMMETRIC_MODEL.replace("2d_axisymmetric", space), encoding="utf-8")
    model = validate(path).model
    assert model is not None
    mesh = SimpleNamespace(topology=SimpleNamespace(dim=dimension))
    handle = SimpleNamespace(mesh=mesh, cell_tags=None, facet_tags=None)
    meshed = MeshedGeometry(handle, {"disc": 1}, {"rim": 1}, cells=1, vertices=3)
    context = FenicsxContext(model, meshed, model.physics[0], model.studies[0].steps[0])
    assert context.boundary_measure_unit == unit


@pytest.mark.parametrize(
    ("start", "final", "round_off", "early"),
    [
        (2.09e4, 1.97e2, 1e-2, True),  # a sink that switches within 1e-6 K
        (2.9e4, 1.4e4, 4.2e11, False),  # a steep sink: at round-off, though it hardly fell
        (2.09e4, 6.6e-4, 1e-6, False),  # it fell by enough, and above round-off
        (0.0, 0.0, 0.0, False),
        (float("nan"), 1.0, 0.0, False),
    ],
)
def test_early_step_stop_tells_round_off_from_a_residual_left(
    start: float, final: float, round_off: float, early: bool
) -> None:
    from omphys.infrastructure.fenicsx.nonlinear import early_step_stop

    assert early_step_stop(start, final, round_off) is early


@pytest.mark.parametrize(
    ("iterations", "step", "size", "expected"),
    [
        (0, 5.49e103, 976.0, True),  # the line search failed on a step that nothing could take
        (0, 0.654, 730.0, True),
        (0, 3e-9, 976.0, False),  # a start on the solution: no step to make
        (0, 0.0, 0.0, False),
        (0, 1e-3, 0.0, True),
        (0, float("nan"), 976.0, True),
        (2, 1.5e-6, 981.0, False),
        (2, 40.0, 981.0, False),  # it moved
    ],
)
def test_not_solved_is_a_solve_without_the_step_it_still_had_to_make(
    iterations: int, step: float, size: float, expected: bool
) -> None:
    from omphys.infrastructure.fenicsx.nonlinear import not_solved

    assert not_solved(iterations, step, size) is expected


@pytest.mark.parametrize(
    ("zero", "start", "final", "worse"),
    [
        (4.7e5, 1e25, 2.5e12, True),  # a field thrown to -2.5e9 K
        (4.7e5, 1e25, 5e-11, False),
        (4.7e5, 1.0, 4e5, False),  # a zero field is the measure, not the start
        (0.0, 1e-3, 1e-9, False),  # without one, the start is
        (float("nan"), 1e-3, 1.0, True),
        (float("inf"), 1e-3, 1e-3, False),
        (4.7e5, 1.0, float("nan"), True),
    ],
)
def test_a_residual_is_worse_than_that_of_the_zero_field(
    zero: float, start: float, final: float, worse: bool
) -> None:
    from omphys.infrastructure.fenicsx.nonlinear import data_of, worse_than_zero

    assert worse_than_zero(final, data_of(zero, start)) is worse


class _Unmeasured:
    """A member of a segregated group that tells how often its round-off was asked for."""

    label = "heat"

    def __init__(self, round_off: bool) -> None:
        self.round_off, self.asked = round_off, 0

    def judged(self, scale: float, floor: float) -> tuple[float, float]:
        return scale, floor

    def is_round_off(self, norm: float) -> bool:
        self.asked += 1
        return self.round_off


@pytest.mark.parametrize(
    ("left", "floor", "round_off", "asked", "refused"),
    [
        (1e-6, 0.0, False, 0, False),  # an ordinary solve costs nothing
        (2.5e12, 0.0, False, 1, True),
        (2.5e12, 0.0, True, 1, False),  # large terms that cancel
        (2.5e12, 1e13, False, 0, False),  # the absolute tolerance of the user
    ],
)
def test_a_segregated_group_refuses_what_is_worse_than_zero_and_no_round_off(
    left: float, floor: float, round_off: bool, asked: int, refused: bool
) -> None:
    from omphys.infrastructure.fenicsx.coupled import _refuse_unsolved
    from omphys.infrastructure.fenicsx.nonlinear import NewtonFailedError

    member: Any = _Unmeasured(round_off)
    if refused:
        with pytest.raises(NewtonFailedError, match=r"^physics heat: .* 2\.5e\+12 and 4\.7e\+05"):
            _refuse_unsolved([member], {"heat": left}, [4.7e5], floor)
    else:
        _refuse_unsolved([member], {"heat": left}, [4.7e5], floor)
    assert member.asked == asked


def test_warnings_of_two_kinds_are_both_given_once_in_a_step() -> None:
    from omphys.infrastructure.fenicsx import progress

    pytest.importorskip("mpi4py")
    with progress.reporting(None), pytest.warns(RuntimeWarning):
        progress.update(study="main", step=1)
        for _ in range(2):
            progress.warn_once("slow")
            progress.warn_once("early", "newton")
        assert progress.warned() == ("study main, step 1: slow", "study main, step 1: early")
