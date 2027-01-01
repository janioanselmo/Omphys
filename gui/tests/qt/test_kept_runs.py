"""A run that fails or is stopped leaves the results that were there; the one before is kept."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from pytestqt.qtbot import QtBot

from omphys_gui.model.run import EngineSettings
from omphys_gui.model.run_folders import RunFolders, read_record
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.run_folders import RunKeeper

DATA = Path(__file__).resolve().parents[1] / "data"

ENGINE = """\
import json, pathlib, shutil, sys, time
data, content, ends, *arguments = sys.argv[1:]
out = pathlib.Path(
    arguments[arguments.index("-o") + 1] if "-o" in arguments else "results/heated_plate"
)
out.mkdir(parents=True, exist_ok=True)
for file in pathlib.Path(data).iterdir():  # over what is there, as the engine does
    if file.name != "manifest.json":
        shutil.copyfile(file, out / file.name)
        with (out / file.name).open("a", encoding="utf-8") as stream:
            stream.write("<!-- " + ends + " -->")
def say(event, **more):
    print(json.dumps({"progress": 1, "event": event, "elapsed_s": 1.0, **more}), file=sys.stderr)
    sys.stderr.flush()
say("start", file="model.yaml")
say("mesh_start")
if ends == "hangs":
    time.sleep(60)
if ends == "fails":
    say("error", message="the solver did not converge")
    say("done", ok=False, output_dir=str(out), manifest=None)
    sys.exit(1)
manifest = json.loads(pathlib.Path(data, "manifest.json").read_text(encoding="utf-8"))
manifest["model"]["content"] = json.loads(pathlib.Path(content).read_text(encoding="utf-8"))
now = time.time_ns()
manifest["started"], manifest["finished"] = f"2026-12-31T{now}", f"2026-12-31T{now + 1}"
manifest["files"] = [f"{out.as_posix()}/" + name.rsplit("/", 1)[-1] for name in manifest["files"]]
(out / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
say("done", ok=True, output_dir=str(out), manifest=str(out / "manifest.json"), elapsed=1.0)
"""


def engine(window: MainWindow, folder: Path, ends: str = "well") -> list[list[str]]:
    """Have a window run an engine that writes the results of a heated plate as Omphys does."""
    script = folder / "engine.py"
    script.write_text(ENGINE, encoding="utf-8")
    seen: list[list[str]] = []

    def popen(command: list[str], **options: Any) -> Any:
        from omphys.application.use_cases.run_model import model_content
        from omphys.interfaces.api import validate_text

        seen.append(list(command))
        content = folder / "content.json"
        document = window.document
        data = validate_text(document.text, document.base_folder).data
        content.write_text(json.dumps(model_content(data)), encoding="utf-8")
        program = [sys.executable, str(script), str(DATA / "heated_plate"), str(content), ends]
        if os.name == "posix":
            options["start_new_session"] = True
        return subprocess.Popen([*program, *command[1:]], **options)

    window.run_popen = popen
    return seen


def quick(folder: Path) -> Any:
    """Return what makes the folders of a model, without the seconds a file in use is given."""
    return lambda base, model: RunFolders(base, model, folder / "runs", tries=2, pause=0.01)


def files(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def run(window: MainWindow, qtbot: QtBot) -> None:
    assert window.run_model()
    qtbot.waitUntil(lambda: not window.running, timeout=60_000)


def change(window: MainWindow, old: str, new: str) -> None:
    assert old in window.document.text
    window.yaml_editor.setPlainText(window.document.text.replace(old, new))


@pytest.fixture
def window(
    qtbot: QtBot, complete_schema: dict[str, Any], examples: Path, tmp_path: Path
) -> MainWindow:
    folder = tmp_path / "model"
    shutil.copytree(
        examples / "thermal" / "heated_plate", folder, ignore=shutil.ignore_patterns("results")
    )
    main = MainWindow(
        schema=complete_schema,
        engine_settings=EngineSettings(use_engine_file=False, mode="native", processes=1),
        render_3d=False,
    )
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.confirm_abort = lambda: True  # type: ignore[method-assign]
    assert main.open_file(folder / "model.yaml")
    return main


@pytest.fixture
def results(window: MainWindow) -> Path:
    return window.document.base_folder / "results"


@pytest.mark.parametrize("ends", ["fails", "hangs"])
def test_a_run_without_an_end_leaves_the_results_as_they_were(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, results: Path, ends: str
) -> None:
    engine(window, tmp_path)
    run(window, qtbot)
    before = files(results / "heated_plate")
    assert "manifest.json" in before
    change(window, "max_size: 2 mm", "max_size: 3 mm")
    engine(window, tmp_path, ends)
    assert window.run_model()
    if ends == "hangs":
        qtbot.waitUntil(lambda: window.run_progress.text.startswith("mesh"), timeout=60_000)
        window.abort_run()
    qtbot.waitUntil(lambda: not window.running, timeout=60_000)
    assert window.last_outcome is not None and not window.last_outcome.ok
    assert files(results / "heated_plate") == before
    qtbot.waitUntil(lambda: [f.name for f in results.iterdir()] == ["heated_plate"])


def test_a_run_that_ends_well_is_shown_in_its_place(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, results: Path
) -> None:
    seen = engine(window, tmp_path)
    run(window, qtbot)
    change(window, "max_size: 2 mm", "max_size: 3 mm")
    run(window, qtbot)
    assert "results/heated_plate_running" in seen[1]
    shown = window.results_view.results
    assert shown is not None and shown.folder == results / "heated_plate"
    assert window.last_outcome is not None
    assert window.last_outcome.manifest == str(results / "heated_plate" / "manifest.json")
    assert {f.name for f in results.iterdir()} == {"heated_plate", "heated_plate_previous"}
    before = json.loads(
        (results / "heated_plate_previous" / "manifest.json").read_text(encoding="utf-8")
    )
    assert before["model"]["content"]["mesh"]["max_size"] == "2 mm"
    record = read_record(results / "heated_plate_previous")
    assert record is not None and "max_size: 2 mm" in record.text


def test_another_program_with_the_results_open(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, results: Path, monkeypatch: Any
) -> None:
    monkeypatch.setattr(RunKeeper, "folders", staticmethod(quick(tmp_path)))
    engine(window, tmp_path)
    run(window, qtbot)
    rename = Path.rename

    def in_use(self: Path, target: Path) -> Path:
        if self == results / "heated_plate":
            raise PermissionError(13, "in use")
        return rename(self, target)

    with monkeypatch.context() as patched:
        patched.setattr(Path, "rename", in_use)
        change(window, "max_size: 2 mm", "max_size: 3 mm")
        run(window, qtbot)
    shown = window.results_view.results
    assert shown is not None and shown.folder == results / "heated_plate_running"
    assert "Another program is using the results" in window.log.toPlainText()
    path = window.document.path
    assert path is not None and window.open_file(path)
    qtbot.waitUntil(lambda: "in their place now" in window.log.toPlainText(), timeout=30_000)
    assert {f.name for f in results.iterdir()} == {"heated_plate", "heated_plate_previous"}


def test_without_room_the_run_goes_over_the_latest(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, results: Path, monkeypatch: Any
) -> None:
    seen = engine(window, tmp_path)
    run(window, qtbot)
    monkeypatch.setattr(RunFolders, "_room", lambda _self: False)
    run(window, qtbot)
    assert "-o" not in seen[1]
    assert "There is no disk space to keep the previous run." in window.log.toPlainText()
    shown = window.results_view.results
    assert shown is not None and shown.folder == results / "heated_plate"


def test_the_window_that_closes_leaves_nothing_of_its_run(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, results: Path
) -> None:
    engine(window, tmp_path)
    run(window, qtbot)
    before = files(results)
    engine(window, tmp_path, "hangs")
    assert window.run_model()
    qtbot.waitUntil(lambda: window.run_progress.text.startswith("mesh"), timeout=60_000)
    window.close()
    assert files(results) == before


def test_an_engine_that_writes_elsewhere(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, results: Path
) -> None:
    """What the engine says it wrote is shown where it says."""
    engine(window, tmp_path)
    popen = window.run_popen
    assert popen is not None
    window.run_popen = lambda command, **options: popen(
        [word if word != "-o" else "--other" for word in command], **options
    )
    run(window, qtbot)
    assert window.last_outcome is not None and window.last_outcome.ok
    assert window.results_view.results is not None
    qtbot.waitUntil(lambda: [f.name for f in results.iterdir()] == ["heated_plate"])


def test_the_window_is_told_of_the_end_when_the_folders_fail(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(self: RunFolders, run: object) -> Path:
        raise RuntimeError("not foreseen")

    monkeypatch.setattr(RunFolders, "finish", fail)
    monkeypatch.setattr("threading.excepthook", lambda _: None)
    keeper = RunKeeper()
    asked = keeper.begin(tmp_path, "fin", "name: fin")
    assert asked is not None
    (tmp_path / asked / "manifest.json").write_text("{}", encoding="utf-8")
    with qtbot.waitSignal(keeper.placed, timeout=5000) as told:
        assert keeper.end(well=True)
    assert told.args == [tmp_path / asked]
