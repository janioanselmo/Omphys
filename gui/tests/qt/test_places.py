"""Where things are in the window: what opens by itself, and what gives its room to the picture."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings
from pytestqt.qtbot import QtBot

from omphys_gui.model.run import EngineSettings
from omphys_gui.qt import main_window
from omphys_gui.qt.main_window import MainWindow

from .test_run import fake_engine


@pytest.fixture
def window(
    qtbot: QtBot,
    complete_schema: dict[str, Any],
    examples: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> MainWindow:
    file = str(tmp_path / "settings.ini")
    monkeypatch.setattr(
        main_window, "QSettings", lambda: QSettings(file, QSettings.Format.IniFormat)
    )
    folder = tmp_path / "model"
    shutil.copytree(examples / "thermal" / "heated_plate", folder)
    main = MainWindow(
        schema=complete_schema,
        engine_settings=EngineSettings(use_engine_file=False, mode="native"),
        render_3d=False,
    )
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.confirm_abort = lambda: True  # type: ignore[method-assign]
    main.errors = []  # type: ignore[attr-defined]
    main.report_error = main.errors.append  # type: ignore[attr-defined, method-assign]
    assert main.open_file(folder / "model.yaml")
    main.resize(1366, 720)
    main.show()
    qtbot.waitUntil(lambda: main.last_result is not None, timeout=30_000)
    return main


# ---------------------------------------------------------------------- the log
def _broken_engine(_command: list[str], **options: Any) -> Any:
    code = "print('no memory'); raise SystemExit(3)"
    return subprocess.Popen([sys.executable, "-c", code], **options)


def _run(window: MainWindow, qtbot: QtBot, engine: Any) -> None:
    window.run_popen = engine
    assert window.run_model()
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)


def test_the_log_opens_only_when_a_run_fails(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    _run(window, qtbot, fake_engine(tmp_path))
    assert window.log_dock.isHidden()
    assert "Finished" in window.log.toPlainText()
    _run(window, qtbot, _broken_engine)
    assert window.log_dock.isVisible()
    _run(window, qtbot, fake_engine(tmp_path))
    assert window.log_dock.isHidden()  # it opened by itself


def test_a_log_that_the_user_opened_stays(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    window.log_dock.toggleViewAction().trigger()
    _run(window, qtbot, fake_engine(tmp_path))
    assert window.log_dock.isVisible()


def test_a_failure_does_not_take_the_start_page_away(window: MainWindow, qtbot: QtBot) -> None:
    window.run_popen = _broken_engine
    assert window.run_model()
    window.show_start()
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    assert window.at_start and window.log_dock.isHidden()
    window.leave_start()
    assert window.log_dock.isVisible()
