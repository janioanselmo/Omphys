"""The line over the model that says it is complete, with the button that runs it."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QWidget

from omphys_gui.qt.icon import icon


class ReadyBar(QFrame):
    """A sentence and one button; hidden while there is nothing to say.

    Signals
    -------
    run_requested()
        Run the model.
    """

    run_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAccessibleName(self.tr("The model is ready"))
        self.message = QLabel(self)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.message.setMinimumWidth(20 * self.fontMetrics().averageCharWidth())
        self.message.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.run_button = QPushButton(self.tr("Run model"), self)
        self.run_button.setToolTip(self.tr("Run the model (F5)"))
        self.run_button.clicked.connect(lambda _checked=False: self.run_requested.emit())
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.addWidget(self.message, 1)
        layout.addWidget(self.run_button)
        self._draw_icon()
        self.hide()

    def say(self, text: str) -> None:
        """Show a sentence, or nothing if it is empty."""
        self.message.setText(text)
        self.setVisible(bool(text))

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt's name)
        """Draw the icon in the colours of a new palette (light or dark)."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "run_button"):
            self._draw_icon()

    def _draw_icon(self) -> None:
        side = self.fontMetrics().height()
        self.run_button.setIconSize(QSize(side, side))
        self.run_button.setIcon(icon("run"))
