"""The bar in the status bar, with Qt standing in for FreeCAD's window where Qt is there."""

from __future__ import annotations

import os
import sys
import threading
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from omphys_freecad import gui_thread
from omphys_freecad.progress import StatusBar, duration


def test_durations() -> None:
    assert [duration(s) for s in (0.4, 8.9, 125, 3725)] == [
        "0 s",
        "8 s",
        "2 min 05 s",
        "1 h 02 min",
    ]


def test_without_the_gui_nothing_is_shown() -> None:
    bar = StatusBar()
    bar.show("meshing", 0.0)
    bar.close()


def test_one_change_at_a_time_waits_for_the_gui_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    """FEM's *Run solver* blocks that thread for the whole solve."""
    posted: list[Any] = []
    monkeypatch.setattr(gui_thread, "gui_is_up", lambda: True)
    monkeypatch.setattr(gui_thread, "call_in_gui_thread", posted.append)
    bar = StatusBar()
    for step in range(1000):
        bar.show("solving", step / 1000)
    bar.close()
    assert len(posted) == 1
    posted[0]()  # at last, after the end: no bar is made
    assert bar._widget is None


@pytest.fixture
def window(monkeypatch: pytest.MonkeyPatch) -> Any:
    """A main window, and the modules through which the add-on reaches it."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from PySide6 import QtCore, QtWidgets
    except ImportError as error:
        pytest.skip(f"Qt does not load here: {error}")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    pyside: Any = ModuleType("PySide")  # FreeCAD's: the widgets are in QtGui
    pyside.QtCore = QtCore
    pyside.QtGui = SimpleNamespace(
        **{name: getattr(QtWidgets, name) for name in ("QWidget", "QLabel", "QHBoxLayout")},
        QProgressBar=QtWidgets.QProgressBar,
    )
    made = QtWidgets.QMainWindow()
    freecad: Any = ModuleType("FreeCAD")
    freecad.GuiUp = True
    gui: Any = ModuleType("FreeCADGui")
    gui.getMainWindow = lambda: made
    for name, module in (("PySide", pyside), ("FreeCAD", freecad), ("FreeCADGui", gui)):
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(gui_thread, "_invoker", None)
    yield SimpleNamespace(app=app, main=made, widgets=QtWidgets)
    made.close()


def test_the_bar_follows_the_solve_from_a_worker_thread(window: Any) -> None:
    bar = StatusBar()

    def from_a_worker(call: Any) -> None:
        worker = threading.Thread(target=call)
        worker.start()
        worker.join()
        window.app.processEvents()

    from_a_worker(lambda: bar.show("meshing", 0.0))
    (shown,) = window.main.statusBar().findChildren(window.widgets.QProgressBar)
    (label,) = window.main.statusBar().findChildren(window.widgets.QLabel)
    assert (shown.minimum(), shown.maximum()) == (0, 0)  # busy: how far is not known yet
    from_a_worker(lambda: bar.show("main: t = 30 of 60 s", 0.5))
    assert shown.value() / shown.maximum() == 0.5
    assert label.text() == "Omphys: main: t = 30 of 60 s (0 s)"
    from_a_worker(bar.close)
    assert bar._widget is None
