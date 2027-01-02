"""A long job that writes a file, followed in a line of the window: its bar and its Cancel."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QPushButton, QWidget

from omphys_runner.process import Cancellation

Progress = Callable[[str, int, int], None]
Work = Callable[[Progress, Cancellation], Any]
"""Does the job, telling how far it is, and returns its outcome."""


class _Job(QObject):
    """One job in a thread; the drawing is in a process of its own."""

    progress = Signal(str, int, int)
    finished = Signal(object)

    def __init__(self, work: Work, failed: Callable[[str], Any], parent: QObject) -> None:
        super().__init__(parent)
        self._do = work
        self._failed = failed
        self.cancellation = Cancellation()
        # Not a daemon: when the window closes, it still removes the unfinished file.
        self._thread = threading.Thread(target=self._work, name="omphys-writing")

    def start(self) -> None:
        self._thread.start()

    def _work(self) -> None:
        def progress(phase: str, done: int, of: int) -> None:
            try:
                self.progress.emit(phase, done, of)
            except RuntimeError:  # the window went away
                self.cancellation.cancel()

        try:
            outcome = self._do(progress, self.cancellation)
        except Exception as error:  # noqa: BLE001 (shown, not lost in a thread)
            outcome = self._failed(str(error))
        try:
            self.finished.emit(outcome)
        except RuntimeError:
            return


class JobRow(QWidget):
    """A line with the state of a job, its bar and a button to cancel; hidden without one.

    A subclass starts it with :meth:`follow` and gives its texts in :meth:`state` and
    :meth:`ending`.

    Parameters
    ----------
    parent : QWidget or None
        The owner.
    label, bar : str
        The accessible names of the text and of the bar.

    Signals
    -------
    finished(object)
        The outcome, also when cancelled.
    """

    finished = Signal(object)

    def __init__(self, parent: QWidget | None, label: str, bar: str) -> None:
        super().__init__(parent)
        self._job: _Job | None = None
        self.label = QLabel(self)
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setAccessibleName(label)
        self.bar = QProgressBar(self)
        self.bar.setAccessibleName(bar)
        self.button = QPushButton(self)
        self.button.clicked.connect(self._pressed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.label, 1)
        layout.addWidget(self.bar)
        layout.addWidget(self.button)
        self.hide()

    @property
    def busy(self) -> bool:
        """Whether a job is going on."""
        return self._job is not None

    def follow(self, text: str, work: Work, failed: Callable[[str], Any]) -> None:
        """Start a job (one at a time).

        Parameters
        ----------
        text : str
            What is said until it tells how far it is.
        work : callable
            The job.
        failed : callable
            Makes an outcome of an error that the job did not expect.
        """
        if self._job is not None:
            return
        self._job = _Job(work, failed, self)
        self._job.progress.connect(self._progress)
        self._job.finished.connect(self._ended)
        self.label.setText(text)
        self.bar.setRange(0, 0)
        self.bar.show()
        self.button.setText(self.tr("Cancel"))
        self.button.setEnabled(True)
        self.show()
        self._job.start()

    def state(self, phase: str, done: int, of: int) -> str:
        """Return what is said while the job goes on."""
        raise NotImplementedError

    def ending(self, outcome: Any) -> str:
        """Return what is said of an outcome."""
        raise NotImplementedError

    def cancel(self) -> None:
        """Stop the job; nothing of it stays."""
        if self._job is not None:
            self._job.cancellation.cancel()
            self.button.setEnabled(False)

    def forget(self) -> None:
        """Say nothing of a job that ended; one going on is still followed."""
        if not self.busy:
            self.hide()

    def shutdown(self) -> None:
        """Stop for good (when the window closes)."""
        self.cancel()

    def _pressed(self) -> None:
        if self.busy:
            self.cancel()
        else:
            self.hide()

    def _progress(self, phase: str, done: int, of: int) -> None:
        self.bar.setRange(0, of)
        self.bar.setValue(done)
        self.label.setText(self.state(phase, done, of))

    def _ended(self, outcome: Any) -> None:
        if self._job is not None:
            self._job.deleteLater()
        self._job = None
        self.label.setText(self.ending(outcome))
        self.bar.hide()
        self.button.setText(self.tr("Close"))
        self.button.setEnabled(True)
        self.finished.emit(outcome)
