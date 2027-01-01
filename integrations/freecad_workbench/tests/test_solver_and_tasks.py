"""Solver object and machine tasks, without FreeCAD (the tasks use their stand-in base)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

import omphys_freecad
from omphys_freecad import catalog, gui_thread, tasks
from omphys_freecad import solver as solver_module
from omphys_freecad.progress import StatusBar
from omphys_freecad.results import read_point_values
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
    assert obj.ElementDegree == "2"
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


@pytest.mark.parametrize("degree", ["1", "2", "3"])
def test_a_saved_document_keeps_its_degree(degree: str) -> None:
    obj: Any = _FakeObject()
    proxy = solver_module.Proxy(obj)
    obj.ElementDegree = degree
    obj.getEnumerationsOfProperty = lambda name: []
    proxy.onDocumentRestored(obj)
    assert obj.ElementDegree == degree


def test_a_document_from_before_the_degree_has_the_1_that_it_had() -> None:
    obj: Any = _FakeObject()
    proxy = solver_module.Proxy(obj)
    obj.PropertiesList.remove("ElementDegree")
    proxy.onDocumentRestored(obj)
    assert obj.ElementDegree == "1"


def test_physics_and_coupling_properties_default_to_todays_behaviour() -> None:
    obj: Any = _FakeObject()
    solver_module.Proxy(obj)
    assert obj.Physics == "auto"
    assert obj.Coupling == "auto"
    assert obj.CouplingStrategy == "segregated"
    assert obj.EigenmodesCount == 6


def test_the_solid_options_start_at_the_modules_defaults() -> None:
    options = catalog.solver_options("solid_mechanics")
    assert [o.property for o in options] == [
        "MaterialModel",
        "Formulation",
        "StressField",
        "PressureDirection",
    ]
    obj: Any = _FakeObject()
    proxy = solver_module.Proxy(obj)
    for option in options:
        assert getattr(obj, option.property) == option.default
        obj.PropertiesList.remove(option.property)  # a document made before the option
    proxy.onDocumentRestored(obj)
    for option in options:
        assert obj.PropertiesList.count(option.property) == 1
        assert getattr(obj, option.property) == option.default


def test_restoring_an_older_document_updates_the_enumeration_choices() -> None:
    obj: Any = _FakeObject()
    solver_module.Proxy(obj)
    choices = {"AnalysisType": ["Stationary", "Transient"]}
    obj.getEnumerationsOfProperty = lambda name: choices.get(name, [])
    obj.AnalysisType = "Transient"
    solver_module.add_properties(obj)
    assert obj.AnalysisType == "Transient"  # kept, with the new choice list set before it
    # Enumerations already up to date are left alone.
    choices["Physics"] = list(solver_module.PHYSICS_CHOICES)
    obj.Physics = "solid"
    solver_module.add_properties(obj)
    assert obj.Physics == "solid"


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
    """A finished process: prints ``lines`` (and ``errors``) and exits with ``code``."""

    def __init__(self, lines: list[str], code: int, errors: list[str] | None = None) -> None:
        self.stdout = iter(lines)
        self.stderr = iter(errors or [])
        self.code = code

    def wait(self, timeout: float | None = None) -> int:
        return self.code

    def terminate(self) -> None:
        pass

    def kill(self) -> None:
        pass


@pytest.fixture
def popen(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Record the commands the tasks start; they print two lines and succeed.

    A ``gmsh`` command writes ``mesh.msh`` in its working folder, as Gmsh would.
    """
    calls: list[dict[str, Any]] = []

    def fake(command: list[str], **kwargs: Any) -> _Process:
        calls.append({"command": command, **kwargs})
        if command[0] == "gmsh":
            (Path(kwargs["cwd"]) / "mesh.msh").write_text("$MeshFormat\n", encoding="utf-8")
        return _Process(["line 1\n", "line 2\n"], 0)

    monkeypatch.setattr(subprocess, "Popen", fake)
    monkeypatch.setattr(tasks, "runner_config", lambda: RunnerConfig(mode="native"))
    return calls


def test_check_reports_warnings_and_passes(fc: Any, tmp_path: Path) -> None:
    rotation = fc.fem("Fem::ConstraintPlaneRotation", "ConstraintPlaneRotation")
    _, solver = _analysis(fc, rotation)
    task = _task(tasks.Check, solver, tmp_path)
    task.run()
    assert not task.failed
    assert any("Warning: ConstraintPlaneRotation" in line for line in task.status)
    assert any("Omphys physics: heat (heat_transfer)" in line for line in task.status)


def test_check_fails_on_errors(fc: Any, tmp_path: Path) -> None:
    _, solver = _analysis(fc)
    solver.AnalysisType = "Transient"  # no initial temperature, no time step
    task = _task(tasks.Check, solver, tmp_path)
    task.run()
    assert task.failed
    assert any(line.startswith("Error:") for line in task.status)


def _preferences(monkeypatch: pytest.MonkeyPatch, values: dict[str, str]) -> None:
    parameters = SimpleNamespace(GetString=lambda key, default: values.get(key, default))
    module = SimpleNamespace(
        GuiUp=False, ParamGet=lambda group: parameters, Version=lambda: ["26", "3", "0"]
    )
    monkeypatch.setitem(sys.modules, "FreeCAD", module)


def test_check_reads_the_engine_file_when_the_mode_is_empty(
    fc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "engine.json"
    path.write_text(
        '{"schema_version": 1, "mode": "wsl", "version": "0.1.0", "omphys": "omphys", '
        '"gmsh": "gmsh", "wsl_distribution": "Omphys"}',
        encoding="utf-8",
    )
    monkeypatch.setattr(tasks.engine_file, "default_path", lambda: path)
    _preferences(monkeypatch, {})
    config, engine = tasks.runner_settings()
    assert engine is not None
    assert (config.mode, config.wsl_distribution, config.micromamba) == ("wsl", "Omphys", "")
    _, solver = _analysis(fc)
    task = _task(tasks.Check, solver, tmp_path)
    task.run()
    assert not task.failed
    assert f"Omphys runs in wsl mode (engine file {path}).\n" in task.status
    _preferences(monkeypatch, {"Mode": "native"})  # a preference set: the file is not read
    path.write_text("broken", encoding="utf-8")
    assert tasks.runner_settings() == (RunnerConfig(mode="native"), None)


def test_check_fails_on_a_broken_engine_file(
    fc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "engine.json"
    path.write_text('{"schema_version": 9}', encoding="utf-8")
    monkeypatch.setattr(tasks.engine_file, "default_path", lambda: path)
    _preferences(monkeypatch, {})
    _, solver = _analysis(fc)
    task = _task(tasks.Check, solver, tmp_path)
    task.run()
    assert task.failed
    assert any("schema_version 9 is not 1" in line for line in task.status)


def test_prepare_writes_the_model_meshes_and_validates(
    fc: Any, tmp_path: Path, popen: list[dict[str, Any]]
) -> None:
    analysis, solver = _analysis(fc)
    analysis.Group[0].CharacteristicLengthMax = fc.Quantity(5.0, "mm")
    task = _task(tasks.Prepare, solver, tmp_path)
    task.run()
    assert not task.failed, task.status
    model = yaml.safe_load((tmp_path / "model.yaml").read_text(encoding="utf-8"))
    assert model["name"] == "Plate"
    assert model["geometry"]["source"]["mesh"] == "mesh.msh"
    assert model["output"] == {"formats": ["xdmf", "vtk"]}
    assert (tmp_path / "shape.brep").read_text(encoding="utf-8") == "fake BREP\n"
    geo = (tmp_path / "mesh.geo").read_text(encoding="utf-8")
    assert 'Physical Volume("MaterialSolid") = {1};' in geo
    assert 'Physical Surface("ConstraintTemperature") = {1};' in geo
    assert "Mesh.CharacteristicLengthMax = 5;" in geo
    # Gmsh first (in the engine's environment), then omphys validate.
    assert [call["command"] for call in popen] == [
        ["gmsh", "mesh.geo", "-parse_and_exit"],
        ["omphys", "validate", "model.yaml"],
    ]
    assert all(call["cwd"] == str(tmp_path) for call in popen)
    assert "PYTHONHOME" not in popen[0]["env"]


def test_prepare_fails_when_gmsh_writes_no_mesh(
    fc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(subprocess, "Popen", lambda command, **kw: _Process([], 0))
    monkeypatch.setattr(tasks, "runner_config", lambda: RunnerConfig(mode="native"))
    _, solver = _analysis(fc)
    task = _task(tasks.Prepare, solver, tmp_path)
    task.run()
    assert task.failed
    assert "wrote no mesh.msh" in task.status[-1]


def test_solve_streams_the_output_of_omphys_run(
    fc: Any, tmp_path: Path, popen: list[dict[str, Any]]
) -> None:
    _, solver = _analysis(fc)
    task = _task(tasks.Solve, solver, tmp_path)
    task.run()
    assert not task.failed
    (call,) = popen
    assert call["command"] == [
        *["omphys", "run", "model.yaml", "-o", "results"],
        *["--progress", "jsonl"],
    ]
    assert task.status[-2:] == ["line 1\n", "line 2\n"]


RECORDED = ADDON.parents[1] / "runner" / "tests" / "data" / "ramped_wall.jsonl"
"""What the engine wrote for a transient run, with only some of its 120 time steps."""


def _recorded_events() -> list[str]:
    """Return the recording with its 120 time steps."""
    events = [json.loads(line) for line in RECORDED.read_text(encoding="utf-8").splitlines()]
    first = next(place for place, e in enumerate(events) if e["event"] == "time_step")
    steps = [{**events[first], "index": i, "t": 5.0 * i} for i in range(1, 121)]
    rest = [e for e in events if e["event"] != "time_step"]
    return [json.dumps(e) + "\n" for e in (*rest[:first], *steps, *rest[first:])]


def test_solve_shows_how_far_it_has_gone(
    fc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines = [*_recorded_events(), "a message\n"]
    shown: list[tuple[str, float]] = []
    closed: list[bool] = []
    monkeypatch.setattr(subprocess, "Popen", lambda command, **kw: _Process(["out\n"], 0, lines))
    monkeypatch.setattr(tasks, "runner_config", lambda: RunnerConfig(mode="native"))
    monkeypatch.setattr(StatusBar, "show", lambda self, *state: shown.append(state))
    monkeypatch.setattr(StatusBar, "close", lambda self: closed.append(True))
    _, solver = _analysis(fc)
    task = _task(tasks.Solve, solver, tmp_path)
    task.run()
    assert not task.failed
    text = "".join(task.status)
    assert "out\n" in text and "a message\n" in text  # what is not an event stays a line
    assert "{" not in text  # and no event shows as it came
    steps = [line for line in task.status if "t = " in line]
    assert len(steps) == 10  # one line for each tenth of the run, not for each time step
    assert "[ 50%, " in "".join(steps)
    assert "meshing" in text
    assert shown[-1] == ("finished", 1.0) and len(shown) > 100
    assert closed == [True]


def test_an_engine_without_progress_solves_all_the_same(
    fc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands: list[list[str]] = []

    def old(command: list[str], **_: Any) -> _Process:
        commands.append(command)
        if "--progress" in command:
            return _Process([], 2, ["Usage: omphys run\n", "No such option: --progress\n"])
        return _Process(["solved\n"], 0)

    monkeypatch.setattr(subprocess, "Popen", old)
    monkeypatch.setattr(tasks, "runner_config", lambda: RunnerConfig(mode="native"))
    _, solver = _analysis(fc)
    task = _task(tasks.Solve, solver, tmp_path)
    task.run()
    assert not task.failed
    assert commands[1] == ["omphys", "run", "model.yaml", "-o", "results"]
    assert task.status[-1] == "solved\n"
    assert any("too old to report its progress" in line for line in task.status)


def test_a_failed_solve_is_not_run_twice(
    fc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands: list[list[str]] = []
    start = RECORDED.read_text(encoding="utf-8").splitlines(keepends=True)[:1]

    def fails(command: list[str], **_: Any) -> _Process:
        commands.append(command)
        return _Process([], 2, start)

    monkeypatch.setattr(subprocess, "Popen", fails)
    monkeypatch.setattr(tasks, "runner_config", lambda: RunnerConfig(mode="native"))
    _, solver = _analysis(fc)
    task = _task(tasks.Solve, solver, tmp_path)
    task.run()
    assert task.failed and len(commands) == 1


def test_solve_fails_when_omphys_fails(
    fc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(subprocess, "Popen", lambda command, **kw: _Process(["boom\n"], 1))
    monkeypatch.setattr(tasks, "runner_config", lambda: RunnerConfig(mode="native"))
    _, solver = _analysis(fc)
    task = _task(tasks.Solve, solver, tmp_path)
    task.run()
    assert task.failed
    assert "exit code 1" in task.status[-1]


def test_an_aborted_task_is_not_failed(
    fc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # FreeCAD marks the task aborted itself; the add-on must not also fail it.
    monkeypatch.setattr(subprocess, "Popen", lambda command, **kw: _Process([], -15))
    monkeypatch.setattr(tasks, "runner_config", lambda: RunnerConfig(mode="native"))
    _, solver = _analysis(fc)
    task = _task(tasks.Solve, solver, tmp_path)
    task.aborted = True
    task.run()
    assert not task.failed


def test_solve_reports_a_missing_program(fc: Any, tmp_path: Path) -> None:
    _, solver = _analysis(fc)
    task = _task(tasks.Solve, solver, tmp_path)
    outcome = tasks.stream(task, ["omphys-program-that-does-not-exist"], str(tmp_path))
    assert outcome.code == 127
    assert "cannot start" in task.status[-1]


def test_stream_registers_and_removes_the_abort_callback(
    fc: Any, tmp_path: Path, popen: Any
) -> None:
    seen: list[int] = []

    class _Signal(set[Any]):
        def add(self, item: Any) -> None:
            seen.append(len(self))
            super().add(item)

    task = SimpleNamespace(status=[], signalAbort=_Signal())
    task.pushStatus = task.status.append
    assert tasks.stream(task, ["omphys", "--version"], None).ok
    assert seen == [0]
    assert len(task.signalAbort) == 0


def test_abort_stops_a_docker_container_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    stopped: list[str] = []
    monkeypatch.setattr(tasks, "stop_container", lambda name: stopped.append(name) or [])

    class _Running:
        def __init__(self) -> None:
            self.ended = threading.Event()
            self.stdout = self._lines()

        def _lines(self) -> Any:
            yield "solving\n"
            self.ended.wait(10)

        def terminate(self) -> None:
            self.ended.set()

        def kill(self) -> None:
            self.ended.set()

        def wait(self, timeout: float | None = None) -> int:
            self.ended.wait(timeout)
            return -15

    monkeypatch.setattr(subprocess, "Popen", lambda command, **kw: _Running())
    signal: set[Any] = set()
    task = SimpleNamespace(status=[], signalAbort=signal)
    task.pushStatus = task.status.append
    command = ["docker", "run", "--rm", "--name", "omphys-0123456789ab", "omphys", "omphys"]
    threading.Timer(0.3, lambda: [abort() for abort in list(signal)]).start()
    outcome = tasks.stream(task, command, "/w")
    assert outcome.cancelled
    assert stopped == ["omphys-0123456789ab"]


def test_other_commands_have_no_container_to_stop(
    popen: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    stopped: list[str] = []
    monkeypatch.setattr(tasks, "stop_container", lambda name: stopped.append(name) or [])
    task = SimpleNamespace(status=[], signalAbort=set())
    task.pushStatus = task.status.append
    assert tasks.stream(task, ["omphys", "--version"], None).ok
    assert stopped == []


def _write_results(folder: Path) -> None:
    """A finished run: manifest, one collection, one frame, one piece (as Omphys writes)."""
    output = folder / "results"
    output.mkdir()
    (output / "main_heat.pvd").write_text(PVD, encoding="utf-8")
    (output / "main_heat000000.pvtu").write_text(PVTU, encoding="utf-8")
    (output / "main_heat_p0_000000.vtu").write_text(VTU, encoding="utf-8")
    manifest = {
        "omphys_version": "0.0.1",
        "model": {"name": "Plate", "file": "model.yaml"},
        "fields": [{"physics": "heat", "name": "temperature", "unit": "K", "min": 1, "max": 2}],
        "boundary_quantities": [
            {
                "study": "main",
                "step": 1,
                "physics": "heat",
                "name": "heat_flow",
                "boundary": "ConstraintTemperature",
                "unit": "W",
                "value": -3.5,
            }
        ],
        "files": ["results/main_heat.pvd", "results/main_heat000000.pvtu"],
    }
    (output / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_results_copies_the_fields_to_millimetres(fc: Any, tmp_path: Path) -> None:
    _write_results(tmp_path)
    _, solver = _analysis(fc)
    task = _task(tasks.Results, solver, tmp_path)
    task.run()
    assert not task.failed, task.status
    copy = tmp_path / "results" / "freecad"
    assert (copy / "main_heat.pvd").is_file()
    points, _ = read_point_values(copy / "main_heat_p0_000000.vtu", "temperature")
    assert points[1] == (100.0, 0.0, 0.0)  # 0.1 m in Omphys, 100 mm in FreeCAD
    text = "".join(task.status)
    assert "heat.heat_flow through ConstraintTemperature: -3.5 W" in text
    assert "FreeCAD is not running" in task.status[-1]


def test_results_fail_without_a_manifest(fc: Any, tmp_path: Path) -> None:
    _, solver = _analysis(fc)
    task = _task(tasks.Results, solver, tmp_path)
    task.run()
    assert task.failed
    assert "no run manifest" in task.status[-1]


class _DocObject(SimpleNamespace):
    def isDerivedFrom(self, type_id: str) -> bool:  # noqa: N802 - FreeCAD's name
        return bool(self.TypeId == type_id)


class _Document:
    def __init__(self) -> None:
        self.added: list[_DocObject] = []
        self.recomputed = 0

    def addObject(self, type_id: str, name: str) -> _DocObject:  # noqa: N802 - FreeCAD's name
        obj = _DocObject(TypeId=type_id, Name=name, read_files=[], Text="")
        obj.read = obj.read_files.append
        self.added.append(obj)
        return obj

    def recompute(self) -> None:
        self.recomputed += 1


def _fake_freecad(monkeypatch: pytest.MonkeyPatch, keep: bool = False) -> None:
    parameters = SimpleNamespace(GetBool=lambda name, default: keep)
    module = SimpleNamespace(GuiUp=False, ParamGet=lambda group: parameters)
    monkeypatch.setitem(sys.modules, "FreeCAD", module)


def _analysis_in_a_document(fc: Any) -> tuple[Any, Any, _Document]:
    analysis, solver = _analysis(fc)
    document = _Document()
    solver.Name = "SolverOmphys"
    solver.Document = document
    analysis.addObject = analysis.Group.append
    return analysis, solver, document


def test_results_go_into_a_pipeline_and_a_text_document(
    fc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_freecad(monkeypatch)
    _write_results(tmp_path)
    analysis, solver, document = _analysis_in_a_document(fc)
    task = _task(tasks.Results, solver, tmp_path)
    task.run()
    assert not task.failed, task.status
    pipeline, note = document.added
    assert (pipeline.TypeId, pipeline.Name) == ("Fem::FemPostPipeline", "SolverOmphys_main_heat")
    assert pipeline.read_files == [str(tmp_path / "results" / "freecad" / "main_heat.pvd")]
    assert note.TypeId == "App::TextDocument"
    assert "heat.temperature: 1 to 2 K" in note.Text
    assert "positive when heat LEAVES the body" in note.Text  # panel and document
    assert any("positive when heat LEAVES the body" in line for line in task.status)
    assert pipeline in analysis.Group
    assert note in analysis.Group
    # A second run reuses both objects.
    task.run()
    assert len(document.added) == 2
    assert len(pipeline.read_files) == 2


class _View:
    """Records the fields set, with the instant shown then (its colour scale)."""

    def __init__(self, pipeline: Any) -> None:
        object.__setattr__(self, "scaled_at", [])
        object.__setattr__(self, "pipeline", pipeline)
        self.__dict__["Field"] = "None"

    def getEnumerationsOfProperty(self, name: str) -> list[str]:  # noqa: N802
        return ["None", "temperature"]

    def __setattr__(self, name: str, value: Any) -> None:
        if name == "Field":
            self.scaled_at.append((value, self.pipeline.shown))
        self.__dict__[name] = value


class _Pipeline(_DocObject):
    """A pipeline with ``frames``: a new instant shows after ``recompute``, as in FreeCAD."""

    def __init__(self, frames: list[str]) -> None:
        super().__init__(TypeId="Fem::FemPostPipeline", Name="", Frame=0, shown=0)
        self.frames = frames
        self.ViewObject = _View(self)

    def read(self, path: str) -> None:
        pass

    def getEnumerationsOfProperty(self, name: str) -> list[str]:  # noqa: N802
        return self.frames

    def recompute(self) -> None:
        self.shown = self.Frame


@pytest.mark.parametrize(
    ("frames", "outcome", "shown"),
    [
        (["0.00", "0.00", "0.00"], {"engine": {"time_steps": 2}}, 2),  # equal texts: by index
        (["2.00"], {"engine": {"time_steps": 2}}, 0),
        (["0.00"], {"engine": {}}, 0),
        (["1.00", "2.00"], {"engine": {}, "modes": [{"mode": 1}]}, 0),
        (["1.00", "2.00"], {"engine": {"time_steps": 2}, "modes": [{"mode": 1}]}, 0),
    ],
    ids=["transient", "one instant", "stationary", "modes", "transient then modes"],
)
def test_a_transient_result_opens_at_its_last_instant(
    fc: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    frames: list[str],
    outcome: dict[str, Any],
    shown: int,
) -> None:
    _fake_freecad(monkeypatch)
    sys.modules["FreeCAD"].GuiUp = True  # type: ignore[attr-defined]
    monkeypatch.setattr(gui_thread, "call_in_gui_thread", lambda function: function())
    _write_results(tmp_path)
    path = tmp_path / "results" / "manifest.json"
    path.write_text(json.dumps(json.loads(path.read_text("utf-8")) | outcome), encoding="utf-8")
    _, solver, document = _analysis_in_a_document(fc)
    pipeline = _Pipeline(frames)
    note = _DocObject(TypeId="App::TextDocument", Name="", Text="")

    def add(type_id: str, name: str) -> Any:
        obj: Any = pipeline if type_id == pipeline.TypeId else note
        obj.Name = name
        return obj

    monkeypatch.setattr(document, "addObject", add)
    task = _task(tasks.Results, solver, tmp_path)
    task.run()
    assert not task.failed, task.status
    assert pipeline.shown == shown
    scaled = pipeline.ViewObject.scaled_at
    assert scaled == [("temperature", shown)]  # the colour scale is that of the instant shown
    # Another run shows its last instant again, whatever was chosen meanwhile.
    pipeline.Frame = pipeline.shown = 0
    task.run()
    assert pipeline.shown == shown
    assert len(scaled) == 1  # the field the user chose stays


def test_opening_a_document_shows_the_saved_frames() -> None:
    # FreeCAD 1.1.4 restores Frame but shows the first one until the pipeline is recomputed.
    calls: list[str] = []

    def pipeline(name: str, frames: list[str], type_id: str = "Fem::FemPostPipeline") -> Any:
        obj = _DocObject(TypeId=type_id, Name=name)
        obj.getEnumerationsOfProperty = lambda _: frames
        obj.recompute = lambda: calls.append(name)
        obj.purgeTouched = lambda: calls.append("purge")
        return obj

    solver: Any = _FakeObject()
    proxy = solver_module.Proxy(solver)
    solver.Name = "SolverOmphys"
    proxy.onDocumentRestored(solver)  # outside an analysis: nothing to show
    group = [
        solver,
        pipeline("SolverOmphys_main_heat", ["0.00", "1.00"]),
        pipeline("SolverOmphys_main_solid", ["0.00"]),
        pipeline("SolverOmphys_Output", [], "App::TextDocument"),
        pipeline("CalculiX_Results", ["0.00", "1.00"]),
    ]
    solver.isDerivedFrom = lambda _: False
    solver.getParentGroup = lambda: SimpleNamespace(Group=group)
    proxy.onDocumentRestored(solver)
    assert calls == ["SolverOmphys_main_heat", "purge"]


def test_without_the_gui_the_call_runs_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_freecad(monkeypatch)
    calls: list[int] = []
    assert gui_thread.call_in_gui_thread(lambda: calls.append(1)) is False
    assert calls == [1]


def test_results_make_the_objects_in_the_gui_thread(
    fc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # With the GUI, the worker thread must not make document objects: FEM's *Run solver*
    # blocks the GUI thread in machine.join(), and FreeCAD froze (10/12/2026).
    _fake_freecad(monkeypatch)
    _write_results(tmp_path)
    _, solver, document = _analysis_in_a_document(fc)
    posted: list[Any] = []

    def post(function: Any) -> bool:
        posted.append(function)
        return True

    monkeypatch.setattr(gui_thread, "call_in_gui_thread", post)
    task = _task(tasks.Results, solver, tmp_path)
    task.run()
    assert not task.failed, task.status
    assert document.added == []  # nothing made in the worker thread
    assert any(line.startswith("Loading ") for line in task.status)
    (load,) = posted
    load()  # what the GUI thread runs once it is free
    assert [obj.TypeId for obj in document.added] == ["Fem::FemPostPipeline", "App::TextDocument"]


def test_keep_results_on_rerun_makes_new_objects(
    fc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_freecad(monkeypatch, keep=True)
    _write_results(tmp_path)
    _, solver, document = _analysis_in_a_document(fc)
    task = _task(tasks.Results, solver, tmp_path)
    task.run()
    task.run()
    assert len(document.added) == 4


PVD = """<?xml version="1.0"?>
<VTKFile type="Collection" version="1.0">
  <Collection>
    <DataSet timestep="0" part="0" file="main_heat000000.pvtu" />
  </Collection>
</VTKFile>
"""

PVTU = """<?xml version="1.0"?>
<VTKFile type="PUnstructuredGrid" version="1.0">
  <PUnstructuredGrid GhostLevel="1">
    <PPointData>
      <PDataArray type="Int64" Name="vtkOriginalPointIds" IdType="1" />
      <PDataArray type="Float64" Name="temperature" NumberOfComponents="1" />
    </PPointData>
    <PPoints>
      <PDataArray type="Float64" NumberOfComponents="3" />
    </PPoints>
    <Piece Source="main_heat_p0_000000.vtu" />
  </PUnstructuredGrid>
</VTKFile>
"""

VTU = """<?xml version="1.0"?>
<VTKFile type="UnstructuredGrid" version="2.2">
  <UnstructuredGrid>
    <Piece NumberOfPoints="4" NumberOfCells="1">
      <Points>
        <DataArray type="Float64" NumberOfComponents="3" format="ascii">
          0 0 0  0.1 0 0  0 0.02 0  0 0 0.02
        </DataArray>
      </Points>
      <Cells>
        <DataArray type="Int32" Name="connectivity" format="ascii">0 1 2 3 </DataArray>
        <DataArray type="Int32" Name="offsets" format="ascii">4 </DataArray>
        <DataArray type="Int8" Name="types" format="ascii">10 </DataArray>
      </Cells>
      <PointData>
        <DataArray type="Float64" Name="temperature" format="ascii">300 400 300 300 </DataArray>
      </PointData>
    </Piece>
  </UnstructuredGrid>
</VTKFile>
"""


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
