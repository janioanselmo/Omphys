"""How many problems the model has and the way to the first, always at the foot of the window."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QHBoxLayout, QLabel, QToolButton, QWidget

from omphys_gui.qt.panels import SEVERITY_MARKS, ProblemRow, missing_icon

_COUNTED = ("error", "missing", "warning")
"""What is a problem, the worst first; a note is not."""


class ProblemsFooter(QWidget):
    """The count of the problems and the first one, seen also with the list of them closed.

    Signals
    -------
    list_requested()
        Show the list of the problems.
    problem_requested(object)
        Go to the place of a :class:`~omphys_gui.qt.panels.ProblemRow`.
    """

    list_requested = Signal()
    problem_requested = Signal(object)

    LETTERS = 55

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._first: ProblemRow | None = None
        self.message = QLabel(self)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setAccessibleName(self.tr("The first problem"))
        self.go_button = QToolButton(self)
        self.go_button.setText(self.tr("Go there"))
        self.go_button.setToolTip(self.tr("Go to the field of the first problem"))
        self.go_button.clicked.connect(self._go)
        self.count_button = QToolButton(self)
        self.count_button.setToolTip(self.tr("Show the list of the problems"))
        self.count_button.clicked.connect(lambda _checked=False: self.list_requested.emit())
        for button in (self.go_button, self.count_button):
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.setAutoRaise(False)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in (self.message, self.go_button, self.count_button):
            layout.addWidget(widget)
        self.show_problems(())

    def show_problems(self, rows: Sequence[ProblemRow]) -> None:
        """Count the problems and offer the worst of them, the first in the file."""
        counts = {kind: sum(row.severity == kind for row in rows) for kind in _COUNTED}
        self._first = next((r for kind in _COUNTED for r in rows if r.severity == kind), None)
        signs = [
            self.tr("{0} missing").format(count)
            if kind == "missing"
            else f"{SEVERITY_MARKS[kind]} {count}"
            for kind, count in counts.items()
            if count
        ]
        between = " \N{MIDDLE DOT} "
        self.count_button.setText(f"{self.tr('Problems:')} {between.join(signs or ['0'])}")
        only = counts["missing"] and not counts["error"]
        self.count_button.setIcon(missing_icon(self.count_button) if only else QIcon())
        self.count_button.setAccessibleName(
            self.tr("Problems: {0} errors, {1} missing, {2} warnings").format(*counts.values())
        )
        text = self._first.message if self._first is not None else ""
        width = self.fontMetrics().averageCharWidth() * self.LETTERS
        self.message.setText(
            self.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, width)
        )
        self.message.setToolTip(text)
        for widget in (self.message, self.go_button):
            widget.setVisible(self._first is not None)

    def _go(self, _checked: bool = False) -> None:
        if self._first is not None:
            self.problem_requested.emit(self._first)
