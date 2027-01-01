"""The bar that asks about new versions and tells of one, and never a dialog (ADR 0074)."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QAccessible, QAccessibleEvent, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.qt.panels import SEVERITY_MARKS, monospace


@dataclass(frozen=True, slots=True)
class HowTo:
    """A line on how to update: what to do, with the command to copy or the address of a file."""

    text: str
    command: str = ""
    download: str = ""


Button = tuple[str, Callable[[], None]]


class UpdateBar(QFrame):
    """One message about versions over the window, hidden while there is none.

    Signals
    -------
    answered(bool)
        Whether to check for new versions, once a day.
    skipped(str)
        A version not to be told of again.
    """

    answered = Signal(bool)
    skipped = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAccessibleName(self.tr("Versions and engine"))
        self.message = self._label()
        self._buttons = QHBoxLayout()
        self._lines = QVBoxLayout()
        self.progress = QProgressBar(self)
        self.progress.setAccessibleName(self.tr("Progress"))
        self.progress.setTextVisible(False)
        self.progress.setMaximumHeight(8)
        self.progress.hide()
        self._closed: Callable[[], None] | None = None
        self._work = ""
        first = QHBoxLayout()
        first.addWidget(self.message, 1)
        first.addLayout(self._buttons)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.addLayout(first)
        layout.addWidget(self.progress)
        layout.addLayout(self._lines)
        self.asking = False
        """Whether the question is waiting for an answer."""
        self.hide()

    def ask(self) -> None:
        """Ask whether to check for new versions."""
        self._show(
            self.tr(
                "Check for new versions, at most once a day?\n"
                "Omphys asks GitHub for the list of the latest version. It sends nothing about "
                "you or your models; GitHub sees your network address, as in any visit. "
                "Edit, Preferences changes this at any time."
            )
        )
        self.asking = True
        self._button(self.tr("Yes, check"), lambda: self._answer(yes=True))
        self._button(self.tr("No"), lambda: self._answer(yes=False))

    def offer(
        self,
        version: str,
        running: str,
        notes: str,
        how: Sequence[HowTo],
        *,
        corrects: bool,
        update: Callable[[], None] | None = None,
    ) -> None:
        """Tell of a new version, and how to update.

        Parameters
        ----------
        version, running : str
            The new version and the one in use.
        notes : str
            The address of what is new.
        how : sequence of HowTo
            What to do to have it.
        corrects : bool
            Whether earlier versions gave wrong results that this one does not; one between the
            two may have corrected them.
        update : callable, optional
            What the button *Update* does; without it there is no button.
        """
        text = self.tr("Omphys {0} is available. You have {1}.").format(version, running)
        if corrects:
            warning = self.tr(
                "Earlier versions gave some wrong results, which are right in this one: see in "
                "What is new whether yours are among them."
            )
            text += f"\n{SEVERITY_MARKS['warning']} {warning}"
        self._show(text)
        if update is not None:
            self._button(self.tr("Update"), update)
        self._button(self.tr("What is new"), lambda: _open(notes))
        self._button(self.tr("Later"), self.close_bar)
        self._button(self.tr("Skip this version"), lambda: self._skip(version))
        for line in how:
            self._add_line(line)

    def work(
        self,
        text: str,
        cancel: Callable[[], None] | None = None,
        done: int = 0,
        total: int = 0,
        buttons: Sequence[Button] = (),
    ) -> None:
        """Show a step of an update; the bar only moves while the step is the same.

        Parameters
        ----------
        text : str
            What is being done.
        cancel : callable, optional
            What the button *Cancel* does; without it there is no button.
        done, total : int, optional
            How far it is; without a total, only that it goes on.
        buttons : sequence, optional
            Others: their texts and what they do. With them it is waiting for the user.
        """
        kind = f"{cancel is not None} {total > 0} " + (text if not total else "")
        if self._work != kind:
            self._show(text)
            self._work = kind
            for name, do in buttons:
                self._button(name, do)
            if cancel is not None:
                self._button(self.tr("Cancel"), cancel)
        self.message.setText(text)
        self.progress.setRange(0, 1000 if total else 0)
        self.progress.setValue(1000 * done // total if total else 0)
        self.progress.setVisible(not buttons)

    def say(
        self,
        text: str,
        *,
        waiting: bool = False,
        buttons: Sequence[Button] = (),
        closed: Callable[[], None] | None = None,
        close: str = "",
    ) -> None:
        """Show a message.

        Parameters
        ----------
        text : str
            The message.
        waiting : bool, optional
            Whether another will come by itself: this one has no button to close it.
        buttons : sequence, optional
            The buttons before *Close*: their texts and what they do.
        closed : callable, optional
            Called once, if the user closes the message.
        close : str, optional
            What the button that closes it says; *Close* by default.
        """
        self._show(_breakable(text))
        self._closed = closed
        for name, do in buttons:
            self._button(name, do)
        if not waiting:
            self._button(close or self.tr("Close"), self.close_bar)

    def close_bar(self) -> None:
        """Take the message away."""
        self.asking = False
        self._work = ""
        self.hide()
        closed, self._closed = self._closed, None
        if closed is not None:
            closed()

    # ------------------------------------------------------------------ parts
    def _show(self, text: str) -> None:
        self.asking = False
        self._closed = None
        self._work = ""
        self.progress.hide()
        for layout in (self._buttons, self._lines):
            while (item := layout.takeAt(0)) is not None:
                widget = item.widget()
                if widget is not None:
                    widget.hide()
                    widget.deleteLater()
        self.message.setText(text)
        self.show()
        told = QAccessibleEvent(self.message, QAccessible.Event.Alert)
        QAccessible.updateAccessibility(told)  # a screen reader says it, the focus stays

    def _label(self) -> QLabel:
        label = QLabel(self)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        letters = self.fontMetrics().averageCharWidth()
        label.setMinimumWidth(20 * letters)  # a longer word does not widen the window
        label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        return label

    def _button(self, text: str, do: Callable[[], None]) -> None:
        button = QPushButton(text, self)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.clicked.connect(lambda _checked=False: do())
        self._buttons.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
        button.show()

    def _add_line(self, line: HowTo) -> None:
        row = QWidget(self)
        across = QHBoxLayout(row)
        across.setContentsMargins(0, 0, 0, 0)
        words = QVBoxLayout()
        text = self._label()
        text.setText(_breakable(line.text))
        words.addWidget(text)
        across.addLayout(words, 1)
        if line.command:
            command = self._label()
            command.setFont(monospace())
            command.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            command.setText(line.command)
            words.addWidget(command)
            copy = QPushButton(self.tr("Copy"), row)
            copy.setAccessibleName(self.tr("Copy the command: {0}").format(line.command))
            copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(line.command))
            across.addWidget(copy, 0, Qt.AlignmentFlag.AlignBottom)
        if line.download:
            download = QPushButton(self.tr("Download"), row)
            download.setToolTip(line.download)
            download.clicked.connect(lambda: _open(line.download))
            across.addWidget(download, 0, Qt.AlignmentFlag.AlignTop)
        self._lines.addWidget(row)
        row.show()

    def _answer(self, *, yes: bool) -> None:
        self.close_bar()
        self.answered.emit(yes)

    def _skip(self, version: str) -> None:
        self.close_bar()
        self.skipped.emit(version)


def _breakable(text: str) -> str:
    """Let a path go on in the line below."""
    return re.sub(r"([\\/])", "\\1\u200b", text)


def _open(address: str) -> None:
    QDesktopServices.openUrl(QUrl(address))
