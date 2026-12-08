"""Parts of the FEniCSx backend that do not need dolfinx."""

from __future__ import annotations

from importlib.metadata import EntryPoint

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
