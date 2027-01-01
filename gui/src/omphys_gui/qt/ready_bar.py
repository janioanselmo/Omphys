"""A line over the model with one thing to do: run it, or open the model of the results shown."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QWidget

from omphys_gui.qt.icon import icon


class OfferBar(QFrame):
    """A sentence and one button; hidden while there is nothing to say.

    Signals
    -------
    requested()
        The button was used.
    """

    requested = Signal()

    def __init__(self, name: str, does: str, tip: str, drawing: str, parent: QWidget) -> None:
        super().__init__(parent)
        self._drawing = drawing
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAccessibleName(name)
        self.message = QLabel(self)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.message.setMinimumWidth(20 * self.fontMetrics().averageCharWidth())
        self.message.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.button = QPushButton(does, self)
        self.button.setToolTip(tip)
        self.button.clicked.connect(lambda _checked=False: self.requested.emit())
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.addWidget(self.message, 1)
        layout.addWidget(self.button)
        self._draw_icon()
        self.hide()

    def offer(self, does: str, tip: str) -> None:
        """Change what the button does."""
        self.button.setText(does)
        self.button.setToolTip(tip)

    def say(self, text: str) -> None:
        """Show a sentence, or nothing if it is empty."""
        self.message.setText(text)
        self.setVisible(bool(text))

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt's name)
        """Draw the icon in the colours of a new palette (light or dark)."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "button"):
            self._draw_icon()

    def _draw_icon(self) -> None:
        side = self.fontMetrics().height()
        self.button.setIconSize(QSize(side, side))
        if self._drawing:
            self.button.setIcon(icon(self._drawing))
