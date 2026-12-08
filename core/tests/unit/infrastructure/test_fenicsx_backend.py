"""Parts of the FEniCSx backend that do not need dolfinx."""

from __future__ import annotations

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


def test_newton_statistics_add_up_and_name_the_strategy() -> None:
    from omphys.infrastructure.fenicsx.nonlinear import NewtonStatistics

    total = NewtonStatistics()
    total.add(NewtonStatistics(iterations=4, solves=1))
    assert total.strategy == "line_search"
    total.add(NewtonStatistics(iterations=30, solves=1, continued=1, pseudo_steps=7))
    assert total == NewtonStatistics(iterations=34, solves=2, continued=1, pseudo_steps=7)
    assert total.strategy == "line_search+pseudo_transient"


AXISYMMETRIC_MODEL = """schema_version: 1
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
