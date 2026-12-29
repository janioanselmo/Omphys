"""The window keeps a copy of a model not saved, and offers it after a crash."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox, QPushButton
from pytestqt.qtbot import QtBot

from omphys_gui.model import recovery as model
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.recovery import Copies, Snapshot, mark
from omphys_gui.qt import recovery
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.recovery import Recovery

SAVED = "schema_version: 1\nname: plate\n"
CHANGED = SAVED + "description: changed\n"

CHILD = """
import sys
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from omphys_gui.model.document import ModelDocument
from omphys_gui.qt import recovery
from omphys_gui.qt.main_window import MainWindow

folder, file, text = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
recovery.LOOK_MS, recovery.WAIT = 50, 0.2
app = QApplication([])
document = ModelDocument.open(file) if file else ModelDocument.new()
window = MainWindow(document, load_schema=False, live_validation=False, render_3d=False)
window.show()
kept = recovery.Recovery(window, folder)
kept.start()
window.yaml_editor.setPlainText(text)
app.exec()
"""

Make = Callable[..., tuple[MainWindow, Recovery]]


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path / "unsaved"


@pytest.fixture
def file(tmp_path: Path) -> Path:
    path = tmp_path / "plate.yaml"
    path.write_text(SAVED, encoding="utf-8", newline="")
    return path


@pytest.fixture
def make(qtbot: QtBot, folder: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Make]:
    monkeypatch.setattr(recovery, "LOOK_MS", 20)
    monkeypatch.setattr(recovery, "WAIT", 0.1)
    made: list[tuple[MainWindow, Recovery]] = []

    def one(document: ModelDocument | None = None) -> tuple[MainWindow, Recovery]:
        window = MainWindow(document, load_schema=False, live_validation=False, render_3d=False)
        qtbot.addWidget(window)
        window.show()
        monkeypatch.setattr(
            window, "ask_to_save", lambda _name: QMessageBox.StandardButton.Discard
        )
        kept = Recovery(window, folder)
        kept.start()
        made.append((window, kept))
        return window, kept

    yield one
    for window, kept in made:
        window.hide()
        kept.finish()


def copies(folder: Path) -> list[Path]:
    return sorted(folder.glob("*.json"))


def crashed(folder: Path, path: Path | None = None, text: str = CHANGED) -> None:
    left = Copies(folder)
    left.keep(Snapshot("plate", path, text, mark(SAVED), time.time()))
    left.close(keep=True)


def press(kept: Recovery, text: str) -> None:
    buttons = [b for b in kept.bar.findChildren(QPushButton) if b.isVisibleTo(kept.bar)]
    next(b for b in buttons if b.text() == text).click()


def killed_with(folder: Path, file: str, qtbot: QtBot) -> None:
    """Change a model in another process, see that it is not offered here, and kill it."""
    process = subprocess.Popen([sys.executable, "-c", CHILD, str(folder), file, CHANGED])
    try:
        qtbot.waitUntil(lambda: bool(copies(folder)), timeout=60_000)
        assert process.poll() is None
        assert Copies(folder).left() == ()  # its window is open
    finally:
        process.kill()
        process.wait(30)


def test_a_process_killed_with_changes_not_saved(
    make: Make, folder: Path, file: Path, qtbot: QtBot
) -> None:
    killed_with(folder, str(file), qtbot)
    window, kept = make()
    qtbot.waitUntil(lambda: len(kept.bar.rows) == 1)
    assert kept.bar.isVisible()
    press(kept, "Recover")
    assert window.document.text == CHANGED and window.document.path == file
    assert window.isWindowModified() and not kept.bar.isVisible()
    assert file.read_text(encoding="utf-8") == SAVED  # only the user writes over it
    qtbot.waitUntil(lambda: len(copies(folder)) == 1 and not list(folder.glob("*.offered")))
    assert Copies(folder).left() == ()  # it is this window's now
    assert window.save()
    assert file.read_text(encoding="utf-8") == CHANGED
    qtbot.waitUntil(lambda: not copies(folder))


def test_a_model_never_saved_and_killed(make: Make, folder: Path, qtbot: QtBot) -> None:
    killed_with(folder, "", qtbot)
    window, kept = make()
    qtbot.waitUntil(lambda: len(kept.bar.rows) == 1)
    press(kept, "Recover")
    assert window.document.text == CHANGED and window.document.path is None
    assert window.document.modified and not window.document.untouched


def test_two_windows_at_once(make: Make, folder: Path, qtbot: QtBot) -> None:
    one, _ = make()
    one.yaml_editor.setPlainText(CHANGED)
    qtbot.waitUntil(lambda: len(copies(folder)) == 1)
    other, kept = make()
    other.yaml_editor.setPlainText(SAVED)
    qtbot.waitUntil(lambda: len(copies(folder)) == 2)
    assert not kept.bar.rows
    other.set_document(ModelDocument.new())  # without the changes: only its own copy goes
    qtbot.waitUntil(lambda: len(copies(folder)) == 1)
    assert json.loads(copies(folder)[0].read_text("utf-8"))["text"] == CHANGED


def test_a_normal_close_leaves_nothing(make: Make, folder: Path, qtbot: QtBot) -> None:
    window, kept = make()
    window.yaml_editor.setPlainText(CHANGED)
    qtbot.waitUntil(lambda: bool(copies(folder)))
    assert window.close()
    kept.finish()
    assert list(folder.iterdir()) == []


def test_ended_by_the_system_with_the_window_open(make: Make, folder: Path) -> None:
    window, kept = make()
    window.yaml_editor.setPlainText(CHANGED)
    kept.finish()  # at once: no copy was written yet
    (left,) = Copies(folder).left()
    assert left.snapshot.text == CHANGED


def test_undo_back_to_the_file_removes_the_copy(
    make: Make, folder: Path, file: Path, qtbot: QtBot
) -> None:
    window, _ = make(ModelDocument.open(file))
    window.yaml_editor.setPlainText(CHANGED)
    qtbot.waitUntil(lambda: bool(copies(folder)))
    window.yaml_editor.setPlainText(SAVED)
    qtbot.waitUntil(lambda: not copies(folder))


def test_discard_and_undo(make: Make, folder: Path, qtbot: QtBot) -> None:
    crashed(folder)
    window, kept = make()
    qtbot.waitUntil(lambda: len(kept.bar.rows) == 1)
    press(kept, "Discard")
    assert len(copies(folder)) == 1  # until the window closes
    press(kept, "Undo")
    press(kept, "Discard")
    window.close()
    kept.finish()
    assert list(folder.iterdir()) == []


def test_without_an_answer_it_is_offered_again(make: Make, folder: Path, qtbot: QtBot) -> None:
    crashed(folder)
    for _ in range(2):
        window, kept = make()
        qtbot.waitUntil(lambda kept=kept: len(kept.bar.rows) == 1)
        window.close()
        kept.finish()
    assert len(copies(folder)) == 1


def test_the_line_says_which_when_and_whether_the_file_changed(
    make: Make, folder: Path, file: Path, qtbot: QtBot
) -> None:
    crashed(folder, file)
    file.write_text("name: other\n", encoding="utf-8", newline="")
    _, kept = make()
    qtbot.waitUntil(lambda: len(kept.bar.rows) == 1)
    (left,) = kept.bar.rows
    text = kept.bar._text(left)
    assert "plate (plate.yaml)" in text and "Last change: " in text
    assert "The file has changed since then" in text


def test_recover_asks_about_the_model_that_is_open(
    make: Make, folder: Path, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    crashed(folder)
    window, kept = make()
    qtbot.waitUntil(lambda: len(kept.bar.rows) == 1)
    window.yaml_editor.setPlainText("name: mine\n")
    monkeypatch.setattr(window, "ask_to_save", lambda _: QMessageBox.StandardButton.Cancel)
    press(kept, "Recover")
    assert window.document.text == "name: mine\n" and len(kept.bar.rows) == 1


def test_a_disk_that_fails_is_said_once(
    make: Make, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(model, "write_whole", full)
    window, kept = make()
    for text in ("name: a\n", "name: b\n"):
        window.yaml_editor.setPlainText(text)
        qtbot.waitUntil(lambda: kept._waiting)
        qtbot.waitUntil(lambda: not kept._waiting)
    qtbot.waitUntil(lambda: "disk full" in window.log.toPlainText())
    qtbot.wait(100)
    assert window.log.toPlainText().count("disk full") == 1


def test_typing_does_not_wait_for_a_slow_disk(
    make: Make, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each write takes half a second, of a model of 2 MB: the window goes on meanwhile."""
    writes = []

    def slow(path: Path, content: bytes) -> None:
        time.sleep(0.5)
        writes.append(len(content))

    monkeypatch.setattr(model, "write_whole", slow)
    monkeypatch.setattr(recovery, "WAIT", 0.0)
    window, kept = make()
    kept._timer.stop()
    document = window.document
    longest = 0.0
    for number in range(20):
        document._text = f"# {number}\n" + "x" * 2_000_000  # without the reader: that is not new
        start = time.perf_counter()
        kept.look()
        longest = max(longest, time.perf_counter() - start)
    assert longest < 0.1
    kept._disk.submit(lambda: None).result(30)
    assert writes and min(writes) > 2_000_000
