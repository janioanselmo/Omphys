"""The button that checks the mesh, with an engine that only pretends (ADR 0078)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from omphys_gui.model.check_copy import CheckCopy
from omphys_gui.model.mesh_check import MARK_FILE
from omphys_gui.model.run import EngineSettings
from omphys_gui.qt import recovery
from omphys_gui.qt.main_window import MainWindow

DATA = Path(__file__).resolve().parents[1] / "data"

ENGINE = """\
import json, sys, time
from pathlib import Path
first, cells, hang = Path(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
arguments = sys.argv[4:]
model = Path(arguments[arguments.index("run") + 1])
output = Path(arguments[arguments.index("-o") + 1])
assert "max_size" in model.read_text(encoding="utf-8")
def say(event, **data):
    data |= {"progress": 1, "event": event, "elapsed_s": 0.1}
    sys.stderr.write(json.dumps(data) + chr(10))
    sys.stderr.flush()
say("mesh_start")
say("mesh_end", cells=cells, vertices=cells)
(output / "part.csv").write_text("half", encoding="utf-8")
time.sleep(hang)
manifest = json.loads(first.read_text(encoding="utf-8"))
manifest["mesh"]["cells"] = cells
manifest["model"]["file"] = model.name  # as the engine: the copy, which is removed
manifest["fields"][0]["max"] += 0.1
(output / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
say("done", ok=True, output_dir=str(output), manifest=str(output / "manifest.json"))
"""


def engine(window: MainWindow, tmp_path: Path, cells: int, hang: float = 0.0) -> None:
    """Give the window an engine whose mesh has some cells, and that waits after making it."""
    script = tmp_path / "engine.py"
    script.write_text(ENGINE, encoding="utf-8")
    first = window.document.base_folder / "results" / "heated_plate" / "manifest.json"

    def popen(command: list[str], **options: Any) -> Any:
        if os.name == "posix":
            options["start_new_session"] = True
        program = [sys.executable, str(script), str(first), str(cells), str(hang), *command]
        return subprocess.Popen(program, **options)

    window.run_popen = popen


def files(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.fixture
def window(
    qtbot: QtBot, complete_schema: dict[str, Any], examples: Path, tmp_path: Path
) -> MainWindow:
    """Return a window with the results of the heated plate, which has 308 cells."""
    from omphys.application.use_cases.run_model import model_content
    from omphys.interfaces.api import validate_text

    folder = tmp_path / "model"
    shutil.copytree(
        examples / "thermal" / "heated_plate", folder, ignore=shutil.ignore_patterns("results")
    )
    shutil.copytree(DATA / "heated_plate", folder / "results" / "heated_plate")
    file = folder / "results" / "heated_plate" / "manifest.json"
    manifest = json.loads(file.read_text(encoding="utf-8"))
    text = (folder / "model.yaml").read_text(encoding="utf-8")
    manifest["model"]["content"] = model_content(validate_text(text, folder).data)
    file.write_text(json.dumps(manifest), encoding="utf-8")
    main = MainWindow(
        schema=complete_schema,
        engine_settings=EngineSettings(use_engine_file=False, mode="native", processes=1),
        render_3d=False,
    )
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.confirm_abort = lambda: True  # type: ignore[method-assign]
    assert main.open_file(folder / "model.yaml")
    assert main.open_results(folder / "results" / "heated_plate")
    return main


def _ended(window: MainWindow, qtbot: QtBot) -> None:
    qtbot.waitUntil(lambda: not window.mesh_check.busy, timeout=30_000)


def test_the_check_from_the_button_to_the_answer(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    folder = window.document.base_folder
    before, text = files(folder), window.document.text
    engine(window, tmp_path, 1240)
    window.results_view.check_button.click()
    dialog = window.mesh_check.dialog
    assert dialog.isVisible() and dialog.start_button.isVisible()
    assert "About 1200 cells, in place of 308." in dialog.text.text()
    assert "Time:" in dialog.text.text() and "Memory:" in dialog.text.text()
    assert files(folder) == before  # nothing is written before the user says so
    dialog.start_button.click()
    assert window.running and not window.run_model()  # one run at a time
    assert not window.run_action.isEnabled()
    _ended(window, qtbot)
    assert window.run_action.isEnabled() and not window.abort_action.isEnabled()
    assert dialog.title.text() == "The numbers hardly changed: 0.35 % at most."
    assert dialog.table.rowCount() == 4
    header = dialog.table.horizontalHeaderItem
    assert header(1).text() == "Your mesh\n308 cells"
    assert header(2).text() == "Finer mesh\n1240 cells"
    assert dialog.table.item(0, 0).text() == "Largest temperature"
    assert dialog.table.item(0, 1).text() == "48.85 \N{DEGREE SIGN}C"
    after = files(folder)
    assert {k: after[k] for k in before} == before and window.document.text == text
    new = {Path(k).parts[:2] for k in after.keys() - before.keys()}
    assert new == {("results", "heated_plate_finer_mesh")}  # the copy of the model is gone
    dialog.open_button.click()
    assert window.results_view.results is not None
    assert window.results_view.results.folder.name == "heated_plate_finer_mesh"
    assert not dialog.isVisible()


def test_cancel_in_the_middle_leaves_nothing(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    folder = window.document.base_folder
    before = files(folder)
    engine(window, tmp_path, 1240, hang=60)
    window.mesh_check.ask()
    dialog = window.mesh_check.dialog
    dialog.start_button.click()
    qtbot.waitUntil(lambda: "1240 cells" in dialog.text.text(), timeout=30_000)
    qtbot.waitUntil(lambda: any("part.csv" in name for name in files(folder)), timeout=30_000)
    qtbot.keyClick(dialog, Qt.Key.Key_Escape)
    assert window.mesh_check.busy  # a key pressed by accident does not lose the run
    dialog.close_button.click()
    _ended(window, qtbot)
    assert "Cancelled" in dialog.text.text() and dialog.isVisible()
    assert files(folder) == before
    dialog.close_button.click()
    assert not dialog.isVisible()


def test_the_window_that_closes_ends_the_check(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    folder = window.document.base_folder
    before = files(folder)
    engine(window, tmp_path, 1240, hang=60)
    window.mesh_check.ask()
    window.mesh_check.start()
    qtbot.waitUntil(lambda: any("part.csv" in name for name in files(folder)), timeout=30_000)
    assert window.close()
    assert files(folder) == before


def test_a_mesh_that_is_not_finer_stops_before_solving(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    engine(window, tmp_path, 320, hang=60)  # it would take a minute, for nothing
    window.mesh_check.ask()
    window.mesh_check.start()
    _ended(window, qtbot)
    text = window.mesh_check.dialog.text.text()
    assert "almost the same" in text and "320 cells, and 308 before" in text
    assert not (window.document.base_folder / "results" / "heated_plate_finer_mesh").exists()


def test_an_engine_that_fails_says_so_and_leaves_nothing(window: MainWindow, qtbot: QtBot) -> None:
    folder = window.document.base_folder
    before = files(folder)
    window.run_popen = lambda _command, **options: subprocess.Popen(
        [sys.executable, "-c", "raise SystemExit(137)"], **options
    )
    window.mesh_check.ask()
    window.mesh_check.start()
    _ended(window, qtbot)
    text = window.mesh_check.dialog.text.text()
    assert "code 137" in text and "memory" in text
    assert files(folder) == before


def test_checked_again_from_the_second_mesh(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    engine(window, tmp_path, 1240)
    window.mesh_check.ask()
    window.mesh_check.start()
    _ended(window, qtbot)
    dialog = window.mesh_check.dialog
    assert dialog.again_button.isVisible()
    dialog.again_button.click()
    assert dialog.start_button.isVisible() and "in place of 1240" in dialog.text.text()
    engine(window, tmp_path, 4960)
    dialog.start_button.click()
    _ended(window, qtbot)
    assert dialog.table.horizontalHeaderItem(1).text() == "Mesh before\n1240 cells"
    folders = {p.name for p in (window.document.base_folder / "results").iterdir()}
    assert folders == {"heated_plate", "heated_plate_finer_mesh", "heated_plate_finer_mesh_2"}


def test_results_that_cannot_be_checked(window: MainWindow) -> None:
    results = window.results_view.results
    assert results is not None
    del results.manifest["model"]["content"]
    window.mesh_check.ask()
    dialog = window.mesh_check.dialog
    assert not dialog.start_button.isVisible() and "older version" in dialog.text.text()


def test_a_folder_with_files_of_the_user_is_not_used(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    own = window.document.base_folder / "results" / "heated_plate_finer_mesh"
    own.mkdir()
    (own / "notes.txt").write_text("mine", encoding="utf-8")
    engine(window, tmp_path, 1240)
    window.mesh_check.ask()
    window.mesh_check.start()
    _ended(window, qtbot)
    assert [p.name for p in own.iterdir()] == ["notes.txt"]
    assert (own.with_name("heated_plate_finer_mesh_2") / MARK_FILE).is_file()


def test_the_next_check_removes_what_a_killed_window_left(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    folder = window.document.base_folder
    lost = CheckCopy(recovery.copies_folder().with_name("mesh-checks"))
    left = lost.write(folder, "name: wall\n")
    assert lost._slot is not None
    lost._slot.lock.close()  # as when its window ends
    before = files(folder)
    engine(window, tmp_path, 1300)
    window.results_view.check_button.click()
    assert left.is_file()  # asking changes nothing
    window.mesh_check.dialog.start_button.click()
    assert not left.exists()
    _ended(window, qtbot)
    assert left.name in window.log.toPlainText()
    kept = {name: data for name, data in files(folder).items() if "_finer_mesh" not in name}
    assert kept == {name: data for name, data in before.items() if name != left.name}
