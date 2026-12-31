"""The window keeps a copy of a sensitivity study not saved, and offers it after a crash."""

from __future__ import annotations

import shutil
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox
from pytestqt.qtbot import QtBot

from omphys_gui.model import uq
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.recovery import Copies, Snapshot, mark
from omphys_gui.qt import recovery
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.recovery import StudyRecovery
from omphys_gui.qt.steps import Step

Make = Callable[..., tuple[MainWindow, StudyRecovery]]


@pytest.fixture
def file(tmp_path: Path, examples: Path) -> Path:
    folder = tmp_path / "model"
    shutil.copytree(examples / "thermal" / "wall_sweep", folder)
    return folder / "model.yaml"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path / "unsaved-studies"


@pytest.fixture
def make(qtbot: QtBot, folder: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Make]:
    monkeypatch.setattr(recovery, "LOOK_MS", 20)
    monkeypatch.setattr(recovery, "WAIT", 0.1)
    made: list[tuple[MainWindow, StudyRecovery]] = []

    def one(file: Path | None = None) -> tuple[MainWindow, StudyRecovery]:
        window = MainWindow(load_schema=False, live_validation=False, render_3d=False)
        qtbot.addWidget(window)
        window.show()
        monkeypatch.setattr(
            window, "ask_to_save", lambda _name: QMessageBox.StandardButton.Discard
        )
        if file is not None:
            assert window.open_file(file)
        kept = StudyRecovery(window, folder)
        kept.start()
        made.append((window, kept))
        return window, kept

    yield one
    for window, kept in made:
        window.hide()
        kept.finish()


def crashed(file: Path, folder: Path) -> ModelDocument:
    """Leave the copy of a study that was changed and not saved."""
    model = ModelDocument.open(file)
    study = uq.create_study(model)
    saved = study.text
    uq.add_input(study, model, "k")
    left = Copies(folder)
    left.keep(Snapshot(study.title, study.path, study.text, mark(saved), time.time()))
    left.close(keep=True)
    return study


def copies(folder: Path) -> list[Path]:
    return sorted(folder.glob("*.json"))


def test_a_copy_is_kept_while_the_study_is_not_saved(
    make: Make, file: Path, folder: Path, qtbot: QtBot
) -> None:
    window, _ = make(file)
    assert window.new_study()
    qtbot.wait(300)
    assert not copies(folder)  # it is as in its file
    window.study_panel.editor.add_input("k")
    qtbot.waitUntil(lambda: bool(copies(folder)), timeout=30_000)
    assert window.save_study()
    qtbot.waitUntil(lambda: not copies(folder), timeout=30_000)


@pytest.mark.parametrize("model_open", [True, False])
def test_a_study_comes_back_with_its_model(
    make: Make, file: Path, folder: Path, qtbot: QtBot, model_open: bool
) -> None:
    lost = crashed(file, folder)
    assert lost.path is not None
    on_disk = lost.path.read_text(encoding="utf-8")
    window, kept = make(file if model_open else None)
    before = window.document
    qtbot.waitUntil(lambda: bool(kept.bar.rows), timeout=30_000)
    assert kept.recover(next(iter(kept.bar.rows)))
    study = window.study_panel.study
    assert study is not None and study.text == lost.text and study.modified
    assert [item.name for item in uq.read_inputs(study)] == ["k"]
    assert window.document.path == file and (window.document is before) == model_open
    assert window.step is Step.RESULTS and window.page is window.study_panel
    assert lost.path.read_text(encoding="utf-8") == on_disk
    assert not kept.bar.rows
    qtbot.waitUntil(lambda: len(copies(folder)) == 1, timeout=30_000)  # of this window now


def test_a_study_whose_model_is_gone_stays_offered(
    make: Make, file: Path, folder: Path, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    crashed(file, folder)
    file.unlink()
    window, kept = make()
    said: list[str] = []
    monkeypatch.setattr(window, "report_error", said.append)
    qtbot.waitUntil(lambda: bool(kept.bar.rows), timeout=30_000)
    assert not kept.recover(next(iter(kept.bar.rows)))
    assert len(said) == 1 and "model.yaml" in said[0]
    assert kept.bar.rows and copies(folder) and window.study_panel.study is None
