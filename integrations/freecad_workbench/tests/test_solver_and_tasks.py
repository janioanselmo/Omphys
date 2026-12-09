"""Solver object and machine tasks, without FreeCAD (the tasks use their stand-in base)."""

from __future__ import annotations

import re
import subprocess
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

import omphys_freecad
from omphys_freecad import solver as solver_module
from omphys_freecad import tasks
from omphys_freecad.runner import RunnerConfig

ADDON = Path(__file__).resolve().parents[1]


class _FakeObject:
    """What ``Proxy`` uses of a ``Fem::FemSolverObjectPython``."""

    def __init__(self) -> None:
        self.PropertiesList: list[str] = []
        self.extensions: list[str] = []

    def addProperty(self, kind: str, name: str, group: str, doc: str) -> None:  # noqa: N802
        self.PropertiesList.append(name)

    def addExtension(self, name: str) -> None:  # noqa: N802
        self.extensions.append(name)


def test_proxy_adds_the_solver_properties_with_defaults() -> None:
    obj: Any = _FakeObject()
    proxy = solver_module.Proxy(obj)
    assert obj.Proxy is proxy
    assert proxy.Type == "Fem::SolverOmphys"
    assert obj.extensions == ["App::GroupExtensionPython"]
    assert obj.AnalysisType == "Stationary"
    assert obj.TimeScheme == "Backward Euler"
    assert obj.ElementDegree == "1"
    assert obj.EndTime == "60 s"
    assert obj.OutputEvery == 1


def test_restoring_a_document_adds_only_missing_properties() -> None:
    obj: Any = _FakeObject()
    proxy = solver_module.Proxy(obj)
    obj.AnalysisType = "Transient"
    obj.PropertiesList.remove("OutputEvery")
    proxy.onDocumentRestored(obj)
    assert obj.AnalysisType == "Transient"
    assert obj.PropertiesList.count("OutputEvery") == 1


def test_element_degree_from_an_enumeration_is_translated(fc: Any) -> None:
    # FreeCAD enumerations hold text: ElementDegree "2" must work like 2.
    from omphys_freecad.translator import translate

    box = fc.Part()
    result = translate([fc.mesh(box), fc.material()], fc.solver(ElementDegree="2"))
    assert result.ok, result.errors
    assert result.model["physics"]["heat"]["discretization"] == {"degree": 2}


# ---------------------------------------------------------------------------- tasks


def _analysis(fc: Any, *extra: Any) -> tuple[Any, Any]:
    box = fc.Part()
    solver = fc.solver()
    members = [
        fc.mesh(box),
        fc.material(),
        fc.temperature("ConstraintTemperature", [(box, ("Face1",))]),
        solver,
        *extra,
    ]
    analysis = SimpleNamespace(Label="Plate", Group=members)
    solver.getParentGroup = lambda: analysis
    return analysis, solver


def _task(cls: type, solver: Any, directory: Path) -> Any:
    task = cls()
    task.solver = solver
    task.directory = str(directory)
    return task


class _Process:
    def __init__(self, lines: list[str], code: int) -> None:
        self.stdout = iter(lines)
        self.code = code

    def wait(self) -> int:
        return self.code

    def terminate(self) -> None:
        pass


@pytest.fixture
def popen(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Record the commands the tasks start; they print two lines and succeed."""
    calls: list[dict[str, Any]] = []

    def fake(command: list[str], **kwargs: Any) -> _Process:
        calls.append({"command": command, **kwargs})
        return _Process(["line 1\n", "line 2\n"], 0)

    monkeypatch.setattr(subprocess, "Popen", fake)
    monkeypatch.setattr(tasks, "runner_config", lambda: RunnerConfig(mode="native"))
    return calls


def test_check_reports_warnings_and_passes(fc: Any, tmp_path: Path) -> None:
    fixed = fc.fem("Fem::ConstraintFixed", "ConstraintFixed")
    _, solver = _analysis(fc, fixed)
    task = _task(tasks.Check, solver, tmp_path)
    task.run()
    assert not task.failed
    assert any("Warning: ConstraintFixed" in line for line in task.status)


def test_check_fails_on_errors(fc: Any, tmp_path: Path) -> None:
    _, solver = _analysis(fc)
    solver.AnalysisType = "Transient"  # no initial temperature, no time step
    task = _task(tasks.Check, solver, tmp_path)
    task.run()
    assert task.failed
    assert any(line.startswith("Error:") for line in task.status)


def test_prepare_writes_the_model_and_waits_for_the_mesh(
    fc: Any, tmp_path: Path, popen: list[dict[str, Any]]
) -> None:
    _, solver = _analysis(fc)
    task = _task(tasks.Prepare, solver, tmp_path)
    task.run()
    model = yaml.safe_load((tmp_path / "model.yaml").read_text(encoding="utf-8"))
    assert model["name"] == "Plate"
    assert model["geometry"]["source"]["mesh"] == "mesh.msh"
    # The Gmsh export is the next PR: without a mesh file Prepare stops and lists the groups.
    assert task.failed
    assert "MaterialSolid, ConstraintTemperature" in task.status[-1]
    assert popen == []


def test_prepare_validates_the_model_when_a_mesh_is_there(
    fc: Any, tmp_path: Path, popen: list[dict[str, Any]]
) -> None:
    (tmp_path / "mesh.msh").write_text("", encoding="utf-8")
    _, solver = _analysis(fc)
    task = _task(tasks.Prepare, solver, tmp_path)
    task.run()
    assert not task.failed
    assert popen[0]["command"] == ["omphys", "validate", "model.yaml"]
    assert popen[0]["cwd"] == str(tmp_path)


def test_solve_streams_the_output_of_omphys_run(
    fc: Any, tmp_path: Path, popen: list[dict[str, Any]]
) -> None:
    _, solver = _analysis(fc)
    task = _task(tasks.Solve, solver, tmp_path)
    task.run()
    assert not task.failed
    assert popen[0]["command"] == ["omphys", "run", "model.yaml", "-o", "results"]
    assert task.status[-2:] == ["line 1\n", "line 2\n"]


def test_solve_fails_when_omphys_fails(
    fc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(subprocess, "Popen", lambda command, **kw: _Process(["boom\n"], 1))
    monkeypatch.setattr(tasks, "runner_config", lambda: RunnerConfig(mode="native"))
    _, solver = _analysis(fc)
    task = _task(tasks.Solve, solver, tmp_path)
    task.run()
    assert task.failed


def test_solve_reports_a_missing_program(fc: Any, tmp_path: Path) -> None:
    _, solver = _analysis(fc)
    task = _task(tasks.Solve, solver, tmp_path)
    code = tasks.stream(task, ["omphys-program-that-does-not-exist"], str(tmp_path))
    assert code == 127
    assert "cannot start" in task.status[-1]


def test_stream_registers_the_abort_signal(fc: Any, tmp_path: Path, popen: Any) -> None:
    signal = SimpleNamespace(added=[], removed=[])
    signal.add = signal.added.append
    signal.remove = signal.removed.append
    task = SimpleNamespace(status=[], signalAbort=signal)
    task.pushStatus = task.status.append
    assert tasks.stream(task, ["omphys", "--version"], None) == 0
    assert len(signal.added) == len(signal.removed) == 1


def test_results_points_at_the_results_folder(fc: Any, tmp_path: Path) -> None:
    _, solver = _analysis(fc)
    task = _task(tasks.Results, solver, tmp_path)
    task.run()
    assert str(tmp_path / "results") in task.status[-1]


# ---------------------------------------------------------------------------- package


def test_versions_agree_and_freecad_26_3_is_the_minimum() -> None:
    # The Addon Manager reads package.xml at the repository root (Jânio, 08/12/2026).
    xml = (ADDON.parents[1] / "package.xml").read_text(encoding="utf-8")
    project = tomllib.loads((ADDON / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert re.search(r"<version>(.*?)</version>", xml)[1] == omphys_freecad.__version__  # type: ignore[index]
    assert project["version"] == omphys_freecad.__version__
    assert "<freecadmin>26.3.0</freecadmin>" in xml
    assert "BSD-3-Clause" in xml
    assert "<subdirectory>integrations/freecad_workbench</subdirectory>" in xml
    assert (ADDON / "LICENSE").read_text(encoding="utf-8").startswith("BSD 3-Clause License")
