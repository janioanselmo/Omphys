"""What the results view shows while it has none: what to do, in place of controls turned off."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from omphys_gui.qt.icon import icon

GAP = 8


class NoResults(QWidget):
    """A short message, a button that runs the model and one that opens earlier results.

    Signals
    -------
    run_requested()
        Run the model.
    open_requested()
        Open the results of an earlier run.
    """

    run_requested = Signal()
    open_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAccessibleName(self.tr("No results yet"))
        self.title = QLabel(self)
        font = self.title.font()
        font.setBold(True)
        self.title.setFont(font)
        self.text = QLabel(self)
        self.reason = QLabel(self)
        self.reason.setAccessibleName(self.tr("Before the model can run"))
        for label in (self.title, self.text, self.reason):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
        self.run_button = QPushButton(self.tr("Run model"), self)
        self.run_button.clicked.connect(lambda _checked=False: self.run_requested.emit())
        self.open_button = QPushButton(self.tr("&Open results..."), self)
        self.open_button.setAccessibleName(self.tr("Open the results of a run"))
        self.open_button.clicked.connect(lambda _checked=False: self.open_requested.emit())
        buttons = QHBoxLayout()
        buttons.setSpacing(GAP)
        buttons.addStretch(1)
        buttons.addWidget(self.run_button)
        buttons.addWidget(self.open_button)
        buttons.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setSpacing(GAP)
        layout.addStretch(1)
        layout.addWidget(self.title)
        layout.addWidget(self.text)
        layout.addSpacing(GAP)
        layout.addLayout(buttons)
        layout.addWidget(self.reason)
        layout.addStretch(1)
        self._draw_icon()
        self.show_state()

    def show_state(
        self,
        *,
        running: bool = False,
        progress: str = "",
        refusal: str = "",
        failed: bool = False,
        first: str = "",
    ) -> None:
        """Say how things are.

        Parameters
        ----------
        running : bool, optional
            Whether the model is running.
        progress : str, optional
            How far the run is.
        refusal : str, optional
            Why the model cannot run as it is; the button is then turned off.
        failed : bool, optional
            Whether the last run ended with an error.
        first : str, optional
            What the button asks before the run; it is not turned off by that.
        """
        if running:
            self.title.setText(self.tr("The model is running"))
            self.text.setText(progress or self.tr("starting the engine..."))
        elif failed:
            self.title.setText(self.tr("The last run failed"))
            self.text.setText(
                self.tr("The Log, below, says why. Correct the model and run it again.")
            )
        else:
            self.title.setText(self.tr("No results yet"))
            self.text.setText(
                self.tr("Run the model to see its results here, or open those of an earlier run.")
            )
        if running and self.run_button.hasFocus():
            self.title.setFocus(Qt.FocusReason.OtherFocusReason)  # not on to a field of the form
        self.run_button.setVisible(not running)
        self.run_button.setEnabled(not refusal)
        self.reason.setText(refusal or first)
        self.reason.setVisible(bool(refusal or first) and not running)
        tip = refusal or first or self.tr("Run the model (F5)")
        self.run_button.setToolTip(tip)
        self.run_button.setAccessibleDescription(tip)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt's name)
        """Draw the icon in the colours of a new palette (light or dark)."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "run_button"):
            self._draw_icon()

    def _draw_icon(self) -> None:
        side = self.fontMetrics().height()
        self.run_button.setIconSize(QSize(side, side))
        self.run_button.setIcon(icon("run"))
