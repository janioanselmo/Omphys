"""The window on the small and scaled screens of notebooks."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRect
from pytestqt.qtbot import QtBot

from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.panels import CompactBox
from omphys_gui.qt.plot import Note


class _Screen:
    def __init__(self, width: int, height: int) -> None:
        self._area = QRect(0, 0, width, height)

    def availableGeometry(self) -> QRect:  # noqa: N802 (Qt's name)
        return self._area


@pytest.mark.parametrize("scaling", [1.0, 1.25, 1.5])
def test_the_window_fits_a_1366_by_768_screen(
    qtbot: QtBot,
    complete_schema: dict[str, Any],
    examples: Path,
    monkeypatch: pytest.MonkeyPatch,
    scaling: float,
) -> None:
    screen = _Screen(round(1366 / scaling), round((768 - 48) / scaling))
    monkeypatch.setattr(MainWindow, "screen", lambda _self: screen)
    window = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(window)
    window.confirm_discard = lambda: True  # type: ignore[method-assign]
    window.show()
    assert window.open_file(examples / "thermal" / "wall_sweep" / "model.yaml")
    window.select_path(("sweep",))
    window.view_tabs.setCurrentWidget(window.results_view)
    qtbot.wait(50)
    assert window.width() <= screen.availableGeometry().width()
    assert window.height() <= screen.availableGeometry().height()
    form = window.form
    assert form is not None
    # The offscreen platform's letters are about 1.5 times as wide as a desktop's, so the form is
    # checked here only without scaling (on Windows it was measured to fit the three).
    if scaling == 1.0:
        assert form.width() <= window.settings.scroll_area.viewport().width()


def test_a_long_list_and_a_long_note_do_not_widen_their_pane(qtbot: QtBot) -> None:
    box = CompactBox()
    qtbot.addWidget(box)
    before = box.sizeHint().width()
    box.addItem("a very long name of a result of the sweep, much longer than the box")
    assert box.sizeHint().width() == before
    note = Note(box)
    note.setFixedWidth(120)
    box.show()
    note.show()
    note.setText("one line")
    one = note.minimumHeight()
    note.setText("a text that needs several lines in a pane as narrow as this one is")
    assert note.minimumHeight() >= 3 * one
