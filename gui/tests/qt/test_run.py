from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.run import EngineSettings
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.run import EnginePanel

RECORDED = Path(__file__).resolve().parents[3] / "runner" / "tests" / "data" / "ramped_wall.jsonl"

FAKE_ENGINE = """\
import sys, time
lines = open(sys.argv[1], encoding="utf-8").read().splitlines()
print("omphys run: solving", flush=True)
for number, line in enumerate(lines):
    sys.stderr.write(line + "\\n")
    sys.stderr.flush()
    time.sleep(float(sys.argv[2]))
    if number == 5 and float(sys.argv[3]) > 0:
        time.sleep(float(sys.argv[3]))  # hang here until aborted
"""


def fake_engine(tmp_path: Path, pause: float = 0.0, hang: float = 0.0) -> Any:
    """A process factory that starts a fake engine replaying a recorded transient run."""
    script = tmp_path / "fake_engine.py"
    script.write_text(FAKE_ENGINE, encoding="utf-8")
    seen: list[list[str]] = []

    def popen(command: list[str], **options: Any) -> Any:
        seen.append(list(command))
        program = [sys.executable, str(script), str(RECORDED), str(pause), str(hang)]
        if os.name == "posix":
            # As the runner does for its own Popen: the stop goes to this process group.
            options["start_new_session"] = True
        return subprocess.Popen(program, **options)

    popen.seen = seen  # type: ignore[attr-defined]
    return popen


@pytest.fixture
def window(
    qtbot: QtBot, complete_schema: dict[str, Any], examples: Path, tmp_path: Path
) -> MainWindow:
    folder = tmp_path / "model"
    shutil.copytree(examples / "bio" / "muscle_slab", folder)
    main = MainWindow(
        schema=complete_schema,
        engine_settings=EngineSettings(use_engine_file=False, mode="native", processes=1),
    )
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.confirm_abort = lambda: True  # type: ignore[method-assign]
    assert main.open_file(folder / "model.yaml")
    qtbot.waitUntil(lambda: main.last_result is not None, timeout=30_000)
    return main


def test_run_with_progress_and_log(window: MainWindow, qtbot: QtBot, tmp_path: Path) -> None:
    window.run_popen = fake_engine(tmp_path)
    assert window.run_model()
    assert not window.run_action.isEnabled() and window.abort_action.isEnabled()
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    outcome = window.last_outcome
    assert outcome is not None and outcome.ok
    command = window.run_popen.seen[0]  # type: ignore[attr-defined]
    folder = "results/muscle_slab_running"
    assert command == ["omphys", "run", "model.yaml", "-o", folder, "--progress", "jsonl"]
    assert window.progress_bar.value() == 1000
    assert window.run_label.text() == "finished"
    log = window.log.toPlainText()
    assert f"$ omphys run model.yaml -o {folder} --progress jsonl" in log
    assert "omphys run: solving" in log
    assert "Finished" in log
    assert window.run_progress.done is not None
    assert window.run_action.isEnabled() and not window.abort_action.isEnabled()


def test_a_run_that_ended_is_not_told_over_another_model(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    window.run_popen = fake_engine(tmp_path)
    assert window.run_model()
    window.set_document(ModelDocument())
    assert not window.progress_bar.isHidden(), "it still runs, and can be stopped"
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    window.new_model()
    assert window.run_label.text() == "" and window.progress_bar.isHidden()


def test_abort_stops_the_engine(window: MainWindow, qtbot: QtBot, tmp_path: Path) -> None:
    window.run_popen = fake_engine(tmp_path, hang=60)
    assert window.run_model()
    qtbot.waitUntil(lambda: window.run_progress.step >= 1, timeout=30_000)
    window.abort_run()
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    assert window.last_outcome is not None and not window.last_outcome.ok
    assert window.run_label.text() == "aborted"
    assert "Run aborted." in window.log.toPlainText()


def test_a_model_with_errors_is_not_run(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reported: list[str] = []
    monkeypatch.setattr(window, "report_error", reported.append)
    window.run_popen = fake_engine(tmp_path)
    window.yaml_editor.setPlainText(window.document.text.replace("10 W/(m^2*K)", "10 K"))
    assert not window.run_model()
    assert reported and "errors" in reported[0]
    assert window.run_popen.seen == []  # type: ignore[attr-defined]


def test_a_changed_model_is_saved_before_the_run(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    window.run_popen = fake_engine(tmp_path)
    window.yaml_editor.setPlainText(window.document.text.replace("10 W/(m^2*K)", "12 W/(m^2*K)"))
    assert window.run_model()
    assert not window.document.modified
    assert window.document.path is not None
    assert "12 W/(m^2*K)" in window.document.path.read_text(encoding="utf-8")
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)


def test_engine_panel_settings_and_check(qtbot: QtBot) -> None:
    from omphys import __version__

    settings = EngineSettings(use_engine_file=False, mode="native", processes=2)
    panel = EnginePanel(settings, None, ".")
    qtbot.addWidget(panel)
    assert not panel.use_engine_file.isEnabled()
    assert panel.settings() == settings
    panel.processes.setValue(3)
    assert panel.settings().processes == 3
    panel.jobs.setValue(1)
    assert panel.settings().jobs == 1
    panel.check()  # the real `omphys --version` of this environment
    qtbot.waitUntil(lambda: panel.last_check is not None, timeout=60_000)
    assert panel.last_check is not None and panel.last_check.ok
    assert panel.last_check.version == __version__
    assert panel.check_result.text().startswith("✔")
