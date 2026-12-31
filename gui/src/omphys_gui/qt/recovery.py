"""A model or a study not saved is not lost: the window keeps a copy, and offers it after a crash.

:mod:`omphys_gui.model.recovery` has the copies. Here a timer looks at the model once a second,
which finds a change wherever it was made, and a thread writes: typing never waits for the disk.
"""

from __future__ import annotations

import contextlib
import os
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QCoreApplication,
    QDateTime,
    QLocale,
    QObject,
    QStandardPaths,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QAccessible, QAccessibleEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.recovery import Copies, Left, OnDisk, Snapshot, mark
from omphys_gui.update import old_versions

if TYPE_CHECKING:
    from omphys_gui.qt.main_window import MainWindow

LOOK_MS = 1000
"""How often the model is looked at."""

WAIT = 3.0
"""Seconds without changes before a copy is written."""

AT_MOST = 15.0
"""Seconds of changes one after another before a copy is written all the same."""

_LAST_WAIT = 5.0
"""Seconds that the program, as it closes, gives to the disk."""


def copies_folder() -> Path:
    r"""Return the folder of the copies: ``%LOCALAPPDATA%\Omphys\unsaved`` on Windows."""
    if sys.platform == "win32":
        ours = old_versions.record_folder().parent
    else:
        data = QStandardPaths.StandardLocation.GenericDataLocation
        ours = Path(QStandardPaths.writableLocation(data)) / "Omphys"
    return ours / "unsaved"


class RecoveryBar(QFrame):
    """The models to have back, one in each line, over the window; hidden while there is none.

    Signals
    -------
    recover_requested(Left)
    discarded(Left, bool)
        Whether it was discarded, or that was undone.
    """

    recover_requested = Signal(object)
    discarded = Signal(object, bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAccessibleName(self.tr("Models not saved"))
        self._lines = QVBoxLayout(self)
        self._lines.setContentsMargins(10, 6, 10, 6)
        self.rows: dict[Left, QWidget] = {}
        self.hide()

    def offer(self, left: Left) -> None:
        """Offer a model."""
        self._show(left, self._text(left))
        name = _name(left)
        self._button(left, self.tr("Recover"), name, lambda: self.recover_requested.emit(left))
        self._button(left, self.tr("Discard"), name, lambda: self._discard(left))

    def remove(self, left: Left) -> None:
        """Take a line away."""
        row = self.rows.pop(left, None)
        if row is not None:
            row.hide()
            row.deleteLater()
        self.setVisible(bool(self.rows))

    def _text(self, left: Left) -> str:
        changed = QDateTime.fromSecsSinceEpoch(int(left.snapshot.changed))
        when = QLocale().toString(changed, QLocale.FormatType.ShortFormat)
        text = self.tr("Omphys stopped before {0} was saved. Last change: {1}.").format(
            _name(left), when
        )
        if left.on_disk is OnDisk.CHANGED:
            text += "\n" + self.tr("The file has changed since then: saving will replace it.")
        elif left.on_disk is OnDisk.GONE:
            text += "\n" + self.tr("The file is not there now.")
        return text

    def _discard(self, left: Left) -> None:
        self._show(left, self.tr("Discarded: {0}.").format(_name(left)))
        self._button(left, self.tr("Undo"), _name(left), lambda: self._undo(left)).setFocus()
        self.discarded.emit(left, True)

    def _undo(self, left: Left) -> None:
        self.offer(left)
        self.discarded.emit(left, False)

    def _show(self, left: Left, text: str) -> None:
        """Write a line, in the place it had."""
        row = QWidget(self)
        across = QHBoxLayout(row)
        across.setContentsMargins(0, 0, 0, 0)
        label = QLabel(text, row)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        if left.snapshot.path is not None:
            label.setToolTip(str(left.snapshot.path))
        across.addWidget(label, 1)
        old = self.rows.get(left)
        place = self._lines.count() if old is None else self._lines.indexOf(old)
        self._lines.insertWidget(place, row)
        if old is not None:
            old.hide()
            old.deleteLater()
        self.rows[left] = row
        row.show()
        self.show()
        told = QAccessibleEvent(label, QAccessible.Event.Alert)
        QAccessible.updateAccessibility(told)  # a screen reader says it, the focus stays

    def _button(self, left: Left, text: str, name: str, do: Callable[[], None]) -> QPushButton:
        row = self.rows[left]
        button = QPushButton(text, row)
        button.setAccessibleName(f"{text}: {name}")
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.clicked.connect(lambda _checked=False: do())
        layout = row.layout()
        assert layout is not None
        layout.addWidget(button)
        layout.setAlignment(button, Qt.AlignmentFlag.AlignTop)
        button.show()
        return button


def _name(left: Left) -> str:
    """Return the name of a model, and that of its file if it has one."""
    title, path = left.snapshot.title, left.snapshot.path
    return title if path is None or path.name == title else f"{title} ({path.name})"


class Recovery(QObject):
    """Keeps a copy of the model of a window while it is not saved.

    Parameters
    ----------
    window : MainWindow
        The window.
    folder : Path
        Where the copies are.
    """

    _sent = Signal(object)

    def __init__(self, window: MainWindow, folder: Path) -> None:
        super().__init__(window)
        self._window = window
        self._copies = Copies(folder)
        self._disk = ThreadPoolExecutor(1, thread_name_prefix="omphys-copies")
        self._document: ModelDocument | None = None
        self._text = ""
        self._path: Path | None = None
        self._changed = self._waiting_since = 0.0
        self._when = 0.0
        self._waiting = False
        self._kept = False
        """Whether there is a copy on the disk, or on the way to it."""
        self._discarded: list[Left] = []
        self._failed = False
        self._finished = False
        self.bar = RecoveryBar()
        middle = window.update_bar.parentWidget()
        layout = middle.layout() if middle is not None else None
        assert isinstance(layout, QVBoxLayout)
        layout.insertWidget(0, self.bar)
        self.bar.recover_requested.connect(self.recover)
        self.bar.discarded.connect(self._discard)
        self._sent.connect(self._receive)
        self._timer = QTimer(self)
        self._timer.setInterval(LOOK_MS)
        self._timer.timeout.connect(self.look)
        application = QCoreApplication.instance()
        if application is not None:
            application.aboutToQuit.connect(self.finish)

    def start(self) -> None:
        """Begin to keep copies, and offer what a crash left."""
        self._timer.start()
        self._do(self._copies.left)

    def look(self, *, now: bool = False, instead_of: Left | None = None) -> None:
        """Look at the model, and keep a copy or remove the one there is.

        Parameters
        ----------
        now : bool, optional
            Do not wait for the changes to stop.
        instead_of : Left, optional
            A copy to remove once the new one is written.
        """
        document = self._shown()
        if document is not self._document:
            self._document = document
            self._forget()
        if document is None or not document.modified or document.untouched:
            self._forget()
            return
        moment = time.monotonic()
        if not (self._kept or self._waiting) or (document.text, document.path) != (
            self._text,
            self._path,
        ):
            self._text, self._path = document.text, document.path
            self._changed, self._when = moment, time.time()
            if not self._waiting:
                self._waiting, self._waiting_since = True, moment
        if self._waiting and (
            now or moment - self._changed >= WAIT or moment - self._waiting_since >= AT_MOST
        ):
            self._waiting, self._kept = False, True
            keep = partial(self._keep, document.title, self._path, self._text, document.saved_text)
            self._do(partial(keep, self._when, instead_of))

    def recover(self, left: Left) -> bool:
        """Open a model that a crash left, as changed and not saved."""
        window = self._window
        if not window.menuBar().isEnabled():  # a new version is about to open
            return False
        if not window.confirm_discard():
            return False
        window.set_document(left.document())
        self._recovered(left)
        return True

    def finish(self) -> None:
        """Remove the copy, if the window closed: what there was to save was asked."""
        if self._finished:
            return
        closed = not self._window.isVisible()
        if not closed:  # the system ends the program without asking
            self.look(now=True)
        self._timer.stop()
        for left in self._discarded:
            self._do(partial(self._copies.discard, left))
        self._finished = True
        last = self._disk.submit(self._copies.close, keep=not closed)
        with contextlib.suppress(OSError, TimeoutError):  # another start finds what is left
            last.result(_LAST_WAIT)
        self._disk.shutdown(wait=False)

    # ------------------------------------------------------------------ the thread
    def _do(self, work: Callable[[], object]) -> None:
        """Have the thread do something, after what it has to do."""
        if not self._finished:
            self._disk.submit(self._in_thread, work)

    def _in_thread(self, work: Callable[[], object]) -> None:
        try:
            found = work()
        except OSError as error:
            found = error
        if found:
            self._sent.emit(found)

    def _keep(
        self,
        title: str,
        path: Path | None,
        text: str,
        saved: str,
        when: float,
        instead_of: Left | None,
    ) -> None:
        self._copies.keep(Snapshot(title, path, text, mark(saved), when))
        if instead_of is not None:
            self._copies.discard(instead_of)

    # ------------------------------------------------------------------ parts
    def _shown(self) -> ModelDocument | None:
        """Return what this keeps the copies of."""
        return self._window.document

    def _recovered(self, left: Left) -> None:
        self._window.log.write(self.tr("Recovered {0}: it is not saved yet").format(_name(left)))
        self.bar.remove(left)
        self.look(now=True, instead_of=left)

    def _receive(self, found: object) -> None:
        if isinstance(found, tuple):
            for left in found:
                self.bar.offer(left)
        elif not self._failed:  # once: it would be said at each change
            self._failed = True
            text = self.tr("No copy of the changes not saved can be kept: {0}")
            self._window.log.write(text.format(found))

    def _forget(self) -> None:
        if self._kept or self._waiting:
            self._kept = self._waiting = False
            self._do(self._copies.forget)

    def _discard(self, left: Left, yes: bool) -> None:
        if yes:
            self._discarded.append(left)
        else:
            self._discarded.remove(left)


class StudyRecovery(Recovery):
    """Keeps a copy of the sensitivity study of a window while it is not saved.

    A study is a file beside its model, and is shown only with it.
    """

    def _shown(self) -> ModelDocument | None:
        return self._window.study_panel.study

    def recover(self, left: Left) -> bool:
        """Open a study that a crash left, as changed and not saved, with its model."""
        window, study = self._window, left.document()
        if not window.menuBar().isEnabled():  # a new version is about to open
            return False
        model = study.base_folder / str(study.value(("model",), ""))
        shown = window.document.path
        if shown is not None and os.path.realpath(shown) == os.path.realpath(model):
            if not window.confirm_discard_study():
                return False
        elif not window.open_file(model):  # it asks about what is open, and says why not
            return False
        window.show_study(study)
        self._recovered(left)
        return True
