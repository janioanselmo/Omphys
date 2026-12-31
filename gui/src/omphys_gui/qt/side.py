"""The right side of the window: the settings, that fold into a thin tab where nothing is chosen.

In the step of the results most of the time there is nothing to set, and the picture is what is
looked at: it takes the room. The thin tab says what is folded, and opens it by hand too.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QSizePolicy,
    QSplitter,
    QStyle,
    QStyleOptionToolButton,
    QStylePainter,
    QToolButton,
    QWidget,
)

NO_LIMIT = 16_777_215
"""The largest width of a widget (Qt's own ``QWIDGETSIZE_MAX``)."""


class SideTab(QToolButton):
    """A thin button as high as the window, with its words along it."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt's name)
        """As wide as a line of text is high."""
        metrics = self.fontMetrics()
        return QSize(metrics.height() + 8, metrics.horizontalAdvance(self.text()) + 40)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt's name)
        """Its width is always whole."""
        return QSize(self.sizeHint().width(), 0)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (Qt's name)
        """Draw a button of the style, the arrow on top and the words along it."""
        painter = QStylePainter(self)
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        words, option.text = option.text, ""
        option.features = QStyleOptionToolButton.ToolButtonFeature.None_
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option)
        arrow = (
            QStyle.PrimitiveElement.PE_IndicatorArrowRight
            if self.arrowType() is Qt.ArrowType.RightArrow
            else QStyle.PrimitiveElement.PE_IndicatorArrowLeft
        )
        whole = option.rect
        side = min(12, self.width())
        option.rect = whole.adjusted(
            (self.width() - side) // 2, 8, -((self.width() - side) // 2), 8 + side - self.height()
        )
        painter.drawPrimitive(arrow, option)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.translate(0, self.height())
        painter.rotate(-90)
        painter.setPen(self.palette().buttonText().color())
        along = self.height() - side - 16
        painter.drawText(0, 0, along, self.width(), Qt.AlignmentFlag.AlignCenter, words)
        painter.restore()


class SidePanel(QWidget):
    """What is on the right of the window, and the thin tab that it folds into.

    Parameters
    ----------
    content : QWidget
        What folds.
    splitter : QSplitter
        Where this is placed: the room given up goes to what is beside it.
    parent : QWidget, optional
        The owner.

    Signals
    -------
    toggled(bool)
        The thin tab was used: whether the content is to be open.
    """

    toggled = Signal(bool)

    def __init__(
        self, content: QWidget, splitter: QSplitter, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.content = content
        self._splitter = splitter
        self._sizes: list[int] = []
        self._folded = False
        self.tab = SideTab(self)
        self.tab.clicked.connect(lambda _checked=False: self.toggled.emit(self._folded))
        self.tab.hide()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.tab)
        layout.addWidget(content, 1)
        self._say()

    @property
    def folded(self) -> bool:
        """Whether only the thin tab is seen."""
        return self._folded

    def show_state(self, *, tab: bool, folded: bool) -> None:
        """Show or hide the thin tab, and fold or open the content."""
        self.tab.setVisible(tab)
        if folded == self._folded:
            return
        self._folded = folded
        if folded:
            self._sizes = self._splitter.sizes()
        self.content.setVisible(not folded)
        self.setMaximumWidth(self.tab.sizeHint().width() if folded else NO_LIMIT)
        if not folded and self._sizes:
            self._splitter.setSizes(self._sizes)
        self._say()

    def _say(self) -> None:
        self.tab.setText(self.tr("Settings"))
        self.tab.setArrowType(Qt.ArrowType.LeftArrow if self._folded else Qt.ArrowType.RightArrow)
        words = self.tr("Show the settings") if self._folded else self.tr("Fold the settings")
        self.tab.setAccessibleName(words)
        self.tab.setToolTip(words)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt's name)
        """Keep the width of the thin tab in a larger font."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and self._folded:
            self.setMaximumWidth(self.tab.sizeHint().width())
