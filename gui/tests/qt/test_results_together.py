"""A value read, the check of the mesh and the copy of a model not saved, at the same time."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from omphys_gui.model.recovery import Copies, Snapshot, mark
from omphys_gui.qt import recovery
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.recovery import Recovery
from omphys_gui.view3d.results_widget import READ

from .test_mesh_check import engine, window  # noqa: F401 (a fixture)

FINER = 1300


@pytest.fixture
def copies(
    window: MainWindow,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Iterator[Recovery]:
    """Keep copies of the model of the window, soon after each change."""
    monkeypatch.setattr(recovery, "LOOK_MS", 20)
    monkeypatch.setattr(recovery, "WAIT", 0.1)
    window.show()
    kept = Recovery(window, tmp_path / "unsaved")
    yield kept
    window.hide()
    kept.finish()


def _read(window: MainWindow, qtbot: QtBot, text: str) -> None:  # noqa: F811
    view = window.results_view
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    view.readings.point_edit.setText(text)
    qtbot.keyClick(view.readings.point_edit, Qt.Key.Key_Return)
    assert view.readings.reading is not None


def test_a_change_during_the_check_is_kept_and_a_value_can_be_read(
    window: MainWindow,  # noqa: F811
    copies: Recovery,
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    copies.start()
    engine(window, tmp_path, FINER, hang=60.0)
    window.results_view.check_button.click()
    window.mesh_check.dialog.start_button.click()
    assert window.mesh_check.busy
    window.document.set_value(("description",), "changed while the mesh is checked")
    window._document_changed()
    unsaved = tmp_path / "unsaved"
    qtbot.waitUntil(lambda: bool(list(unsaved.glob("*.json"))), timeout=30_000)
    _read(window, qtbot, "20 mm, 10 mm")
    window.results_view.readings.extremes_box.setChecked(True)
    assert window.results_view.readings.found is not None
    window.mesh_check.cancel()
    qtbot.waitUntil(lambda: not window.mesh_check.busy, timeout=30_000)
    folder = window.document.base_folder
    assert not list(folder.glob("omphys-mesh-check-*"))
    assert list(unsaved.glob("*.json")) and window.document.modified
    assert window.results_view.readings.reading is not None


def test_the_place_read_stays_on_the_results_of_the_finer_mesh(
    window: MainWindow,  # noqa: F811
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    _read(window, qtbot, "20 mm, 10 mm")
    view = window.results_view
    first, place = view.readings.reading, view.readings.point_edit.text()
    engine(window, tmp_path, FINER)
    view.check_button.click()
    window.mesh_check.dialog.start_button.click()
    qtbot.waitUntil(lambda: not window.mesh_check.busy, timeout=30_000)
    output = window.mesh_check._output
    source = window.document.base_folder / "results" / "heated_plate"
    for file in source.glob("*.*vtu"):  # the engine that pretends writes no fields
        (output / file.name).write_bytes(file.read_bytes())
    for file in source.glob("*.pvd"):
        (output / file.name).write_bytes(file.read_bytes())
    window.mesh_check.dialog.open_button.click()
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    assert view.results is not None and view.results.folder.name == output.name
    assert view.readings.point_edit.text() == place and view.readings.reading is not None
    assert first is not None and view.readings.reading.parts == pytest.approx(first.parts)
    assert place in view.tools.buttons[READ].toolTip()


def test_a_model_recovered_during_the_check_leaves_the_check_alone(
    window: MainWindow,  # noqa: F811
    copies: Recovery,
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    text = "schema_version: 1\nname: other\n"
    lost = Copies(tmp_path / "unsaved")
    lost.keep(Snapshot("other", None, text, mark(""), time.time()))
    lost.close(keep=True)
    copies.start()
    qtbot.waitUntil(lambda: bool(copies.bar.rows), timeout=30_000)
    engine(window, tmp_path, FINER, hang=1.0)
    window.results_view.check_button.click()
    window.mesh_check.dialog.start_button.click()
    [left] = copies.bar.rows
    assert copies.recover(left)
    assert window.document.title == "other" and window.results_view.results is None
    assert not window.results_view.check_button.isEnabled()
    qtbot.waitUntil(lambda: not window.mesh_check.busy, timeout=30_000)
    assert window.mesh_check.comparison is not None
    assert window.document.title == "other" and window.document.modified
    assert not list(tmp_path.rglob("omphys-mesh-check-*"))
