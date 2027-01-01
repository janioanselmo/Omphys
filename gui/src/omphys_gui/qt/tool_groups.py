"""Controls that are not used all the time, folded under a bar of buttons, one group at a time.

One group at a time, so that what is under the bar (the picture of the results) loses the height
of one row at most. The button of a group that is folded says whether something inside it is in
use, and its tip says what.
"""

from __future__ import annotations

from collections.abc import Mapping

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QHBoxLayout, QToolButton, QVBoxLayout, QWidget

OPEN_KEY = "results/tools"
"""Key of the group left open, in the GUI's settings store (QSettings)."""

IN_USE = "\N{CHECK MARK}"


class ToolGroups(QWidget):
    """A bar with a button for each group of controls, and the group that is open under it.

    Parameters
    ----------
    parent : QWidget, optional
        The owner.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.buttons: dict[str, QToolButton] = {}
        self.panels: dict[str, QWidget] = {}
        self._words: dict[str, tuple[str, str]] = {}
        self._used: dict[str, str | None] = {}
        """What is in use in each group that is offered; ``None`` where it is not offered."""
        self._wanted = str(QSettings().value(OPEN_KEY, ""))
        self._bar = QHBoxLayout()
        self._bar.setSpacing(2)
        self._bar.addStretch(1)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.addLayout(self._bar)

    @property
    def opened(self) -> str:
        """The group whose controls are seen, or ``""``."""
        return self._wanted if self._used.get(self._wanted) is not None else ""

    def put_last(self, widget: QWidget) -> None:
        """Put something that is always there at the end of the bar."""
        self._bar.addWidget(widget)

    def add(self, name: str, title: str, tip: str) -> QHBoxLayout:
        """Add a group, not offered yet, and return the row for its controls."""
        button = QToolButton(self)
        button.setCheckable(True)
        button.setAutoRaise(True)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.clicked.connect(lambda on: self.open(name if on else ""))
        self._bar.insertWidget(len(self.buttons), button)
        panel = QWidget(self)
        row = QHBoxLayout(panel)
        row.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(panel)
        self.buttons[name], self.panels[name] = button, panel
        self._words[name], self._used[name] = (title, tip), None
        self._show()
        return row

    def open(self, name: str) -> None:
        """Open a group and fold the one that was open; ``""`` folds them all. It is remembered."""
        self._wanted = name
        QSettings().setValue(OPEN_KEY, name)
        self._show()

    def offer(self, groups: Mapping[str, str | None]) -> None:
        """Say what is in use in each group (``""`` for nothing); ``None`` takes the group away.

        A group that is taken away while it is open is open again when it comes back.
        """
        if any(self._used[name] != used for name, used in groups.items()):
            self._used.update(groups)
            self._show()

    def _show(self) -> None:
        opened = self.opened
        for name, button in self.buttons.items():
            used, on = self._used[name], name == opened
            title, tip = self._words[name]
            button.setVisible(used is not None)
            button.setChecked(on)
            button.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
            button.setText(f"{IN_USE} {title}" if used else title)
            now = self.tr("In use: {0}").format(used) if used else ""
            button.setToolTip("\n".join(filter(None, (tip, now))))
            spoken = title.replace("&", "")
            button.setAccessibleName(self.tr("{0}, in use").format(spoken) if used else spoken)
            button.setAccessibleDescription(button.toolTip())
            self.panels[name].setVisible(on)
