"""Show how far a solve has gone: lines in the task panel, a bar in FreeCAD's status bar.

:class:`Reporter` takes the engine's progress events (``omphys run --progress jsonl``, ADR 0036
§5) and writes the main ones as lines, with the time since the start; :class:`StatusBar` shows
the phase, a bar and the time while the solve goes on. Neither is needed to solve: without
FreeCAD's GUI there are only the lines.

FEM's *Run solver* command blocks FreeCAD's GUI thread until the solve ends, so the bar moves
only when the solver runs from its task panel.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from omphys_freecad import gui_thread
from omphys_freecad._runner.progress import (
    MeshEnd,
    MeshStart,
    ProgressEvent,
    StepStart,
    TimeStep,
)
from omphys_freecad._runner.tracker import RunProgress

LINES = 10
"""Lines a transient run writes, one for each tenth of it; the bar follows every time step."""


def duration(seconds: float) -> str:
    """Return a time as ``8 s``, ``2 min 05 s`` or ``1 h 02 min``."""
    whole = int(seconds)
    if whole < 60:
        return f"{whole} s"
    if whole < 3600:
        return f"{whole // 60} min {whole % 60:02d} s"
    return f"{whole // 3600} h {whole % 3600 // 60:02d} min"


class Reporter:
    """Turn progress events into lines and into the state of the bar.

    Parameters
    ----------
    push : callable
        Takes a line, with its line end (the task's ``pushStatus``).
    show : callable
        Takes the phase and the fraction done, from 0 to 1, after every event.
    """

    def __init__(
        self, push: Callable[[str], Any], show: Callable[[str, float], None] = lambda *_: None
    ) -> None:
        self.progress = RunProgress()
        self.events = 0
        """How many events came; 0 for an engine that writes none."""
        self._push = push
        self._show = show
        self._lines = 0

    def event(self, event: ProgressEvent) -> None:
        """Take one event."""
        self.events += 1
        self.progress.update(event)
        fraction = self.progress.fraction
        self._show(self.progress.text, fraction)
        part = int(LINES * fraction + 1e-9)
        if isinstance(event, TimeStep):
            if part <= self._lines:
                return
        elif not isinstance(event, MeshStart | MeshEnd | StepStart):
            return
        self._lines = part
        self._push(f"[{fraction:4.0%}, {duration(event.elapsed_s)}] {self.progress.phase}\n")


class StatusBar:
    """The phase, a bar and the time, in FreeCAD's status bar.

    Called from the machine's worker thread; the widgets are made and changed in the GUI thread.
    At most one change waits for that thread, whatever the number of events. Does nothing
    without FreeCAD's GUI.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state = ("starting", 0.0)
        self._posted = False
        self._closed = False
        self._start = time.monotonic()
        self._widget: Any = None
        self._label: Any = None
        self._bar: Any = None
        self._timer: Any = None

    def show(self, phase: str, fraction: float) -> None:
        """Show a phase and the fraction done, from 0 to 1 (0: the bar only says it is busy)."""
        with self._lock:
            self._state = (phase, fraction)
        self._post()

    def close(self) -> None:
        """Take the bar away."""
        self._closed = True
        self._post()

    def _post(self) -> None:
        if not gui_thread.gui_is_up():
            return
        with self._lock:
            if self._posted:
                return
            self._posted = True
        gui_thread.call_in_gui_thread(self._update)

    def _update(self) -> None:
        """Bring the widgets to the latest state (in the GUI thread)."""
        with self._lock:
            self._posted = False
            phase, fraction = self._state
        if self._closed:
            if self._widget is not None:
                self._timer.stop()
                self._status_bar().removeWidget(self._widget)
                self._widget.deleteLater()
                self._widget = None
            return
        if self._widget is None:
            self._build()
        self._bar.setRange(0, 1000 if fraction > 0 else 0)
        self._bar.setValue(round(1000 * fraction))
        self._label.setText(f"Omphys: {phase} ({duration(time.monotonic() - self._start)})")

    def _build(self) -> None:
        from PySide import QtCore, QtGui

        self._widget = QtGui.QWidget()
        self._widget.setObjectName("OmphysProgress")
        self._label = QtGui.QLabel(self._widget)
        self._bar = QtGui.QProgressBar(self._widget)
        self._bar.setMaximumWidth(200)
        self._bar.setAccessibleName("Progress of the Omphys solve")
        layout = QtGui.QHBoxLayout(self._widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._label)
        layout.addWidget(self._bar)
        self._status_bar().addPermanentWidget(self._widget)
        self._timer = QtCore.QTimer(self._widget)  # the time goes on between two events
        self._timer.timeout.connect(self._update)
        self._timer.start(1000)

    @staticmethod
    def _status_bar() -> Any:
        import FreeCADGui

        return FreeCADGui.getMainWindow().statusBar()
