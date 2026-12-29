"""The gallery: a card for each example, with the picture of its result, to open with one click."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QRect, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QKeyEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QPixmap,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.gallery import GALLERY, Example, Subject, found, picture
from omphys_gui.qt.focus import follow_reading_order
from omphys_gui.qt.plot import soft_colour
from omphys_gui.qt.start import GAP, SIDE, bold

LETTERS = 38
"""The width of a card, in letters: that of a line of its sentence."""

SHAPE = 1.6
"""The width of a picture over its height."""

_ARROWS = {
    Qt.Key.Key_Left: (0, -1),
    Qt.Key.Key_Right: (0, 1),
    Qt.Key.Key_Up: (-1, 0),
    Qt.Key.Key_Down: (1, 0),
}


class Picture(QWidget):
    """A picture that is read from its file the first time it is seen."""

    def __init__(self, file: Path, parent: QWidget) -> None:
        super().__init__(parent)
        self._file = file
        self._pixmap: QPixmap | None = None

    @property
    def loaded(self) -> bool:
        """Whether the file was read."""
        return self._pixmap is not None

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (Qt's name)
        """Draw the picture as large as it fits, in the middle; nothing if it cannot be read."""
        if self._pixmap is None:
            self._pixmap = QPixmap(str(self._file))
        if self._pixmap.isNull():
            return
        size = self._pixmap.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        place = QRect(0, 0, size.width(), size.height())
        place.moveCenter(self.rect().center())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(place, self._pixmap)
        painter.end()


class ExampleCard(QPushButton):
    """A button with the picture of an example, its title, a sentence and, softer, the details.

    Signals
    -------
    arrow_pressed(int)
        An arrow key was pressed on it, to go to another card.
    """

    arrow_pressed = Signal(int)

    def __init__(self, name: str, example: Example, parent: QWidget) -> None:
        super().__init__(parent)
        title, sentence = self.tr(example.title), self.tr(example.sentence)
        self.setAccessibleName(title)
        self.setAccessibleDescription(f"{sentence} {example.details}")
        self.picture = Picture(picture(name), self)
        heading = QLabel(title, self)
        heading.setFont(bold(heading.font(), 1.0))
        text = QLabel(sentence, self)
        self.details = QLabel(example.details, self)
        self._layout = layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(4)
        layout.addWidget(self.picture)
        for label in (heading, text, self.details):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            layout.addWidget(label)
        layout.setStretchFactor(text, 1)  # so that the details are at the foot of every card
        for part in (self.picture, heading, text, self.details):
            part.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._soften()

    def height_for(self, width: int) -> int:
        """Return the height that shows every word in a width, after sizing the picture for it."""
        margins = self._layout.contentsMargins()
        inside = width - margins.left() - margins.right()
        self.picture.setFixedHeight(round(inside / SHAPE))
        return self._layout.heightForWidth(width)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt's name)
        """Open with Enter as with the space bar; the arrows go to the card beside."""
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        elif event.key() in _ARROWS:
            self.arrow_pressed.emit(event.key())
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt's name)
        """Draw a line around the card that has the keyboard: some themes hardly show it."""
        super().paintEvent(event)
        if self.hasFocus():
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(self.palette().color(QPalette.ColorRole.Highlight), 2))
            painter.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 3, 3)
            painter.end()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt's name)
        """Write the details in the soft colour of a new theme."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "details"):
            self._soften()

    def _soften(self) -> None:
        softer = QPalette(self.palette())
        softer.setColor(QPalette.ColorRole.WindowText, QColor(soft_colour(softer)))
        self.details.setPalette(softer)
        self.details.setForegroundRole(QPalette.ColorRole.WindowText)  # not that of a button


class SubjectButton(QPushButton):
    """A button that stays down, in the colour of a selection: some themes hardly show it."""

    def __init__(self, text: str, parent: QWidget) -> None:
        super().__init__(text, parent)
        self.setCheckable(True)
        self.toggled.connect(lambda _on: self._paint())

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt's name)
        """Take the colours of a new theme."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.ApplicationPaletteChange:
            self._paint()

    def _paint(self) -> None:
        colours = QPalette()
        if self.isChecked():
            for role, of in (
                (QPalette.ColorRole.Button, QPalette.ColorRole.Highlight),
                (QPalette.ColorRole.ButtonText, QPalette.ColorRole.HighlightedText),
            ):
                colours.setColor(role, colours.color(of))
        self.setPalette(colours)


class GalleryPage(QWidget):
    """The examples, by subject and by a search.

    Signals
    -------
    example_requested(str)
        Open an example (:data:`omphys_gui.model.examples.EXAMPLES`).
    back_requested()
        Go back to the start page.
    """

    example_requested = Signal(str)
    back_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        title = QLabel(self.tr("Examples"), self)
        title.setFont(bold(title.font(), 1.8))
        about = QLabel(
            self.tr(
                "Click one to open it as a new model of yours, ready to run and to change. "
                "The time is that of its first run; the next ones are faster."
            ),
            self,
        )
        about.setWordWrap(True)
        self.search = QLineEdit(self)
        self.search.setPlaceholderText(self.tr("Search the examples"))
        self.search.setAccessibleName(self.tr("Search the examples"))
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(self.fontMetrics().averageCharWidth() * 36)
        self.search.textChanged.connect(lambda _text: self._filter())
        self.back_button = QPushButton(self.tr("Start page"), self)
        self.back_button.clicked.connect(lambda _checked=False: self.back_requested.emit())
        top = QHBoxLayout()
        top.setSpacing(2 * GAP)
        top.addWidget(title)
        top.addStretch(1)
        top.addWidget(self.search)
        top.addWidget(self.back_button)

        self.subjects: dict[Subject | None, QPushButton] = {}
        self._group = QButtonGroup(self)
        row = QHBoxLayout()
        row.setSpacing(GAP)
        for subject in (None, *Subject):
            button = SubjectButton(self.tr("All") if subject is None else self.tr(subject), self)
            button.setChecked(subject is None)
            self._group.addButton(button)
            self.subjects[subject] = button
            row.addWidget(button)
        row.addStretch(1)
        self._group.buttonToggled.connect(lambda _button, on: self._filter() if on else None)

        self.area = QScrollArea(self)
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget(self.area)
        self.area.setWidget(body)
        self.nothing = QLabel(self.tr("No example has these words. Try fewer, or All."), body)
        self.nothing.hide()
        self._grid = QGridLayout()
        self._grid.setSpacing(GAP)
        inside = QVBoxLayout(body)
        inside.setContentsMargins(0, 0, 0, SIDE)
        inside.addWidget(self.nothing)
        inside.addLayout(self._grid)
        inside.addStretch(1)
        self.cards: dict[str, ExampleCard] = {}
        for name, example in GALLERY.items():
            card = ExampleCard(name, example, body)
            card.clicked.connect(lambda _checked=False, name=name: self._chosen(name))
            card.arrow_pressed.connect(lambda key, name=name: self._move(name, Qt.Key(key)))
            self.cards[name] = card
        self.shown = list(self.cards)
        """The names of the cards that pass the filter, in order."""
        self.columns = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SIDE, 24, 0, 0)
        layout.setSpacing(GAP)
        for line in (top, row):
            line.setContentsMargins(0, 0, SIDE, 0)
        layout.addLayout(top)
        layout.addWidget(about)
        layout.addSpacing(GAP)
        layout.addLayout(row)
        layout.addSpacing(GAP)
        layout.addWidget(self.area, 1)
        self._arrange()
        follow_reading_order(self)

    def _chosen(self, name: str) -> None:
        self.example_requested.emit(name)

    def _filter(self) -> None:
        subject = next(s for s, button in self.subjects.items() if button.isChecked())
        self.shown = list(found(subject, self.search.text()))
        self.nothing.setVisible(not self.shown)
        self.area.verticalScrollBar().setValue(0)
        self._arrange()

    def _arrange(self) -> None:
        """Put the cards that pass the filter in as many columns as fit, all of one size."""
        bar = self.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent)
        room = self.width() - SIDE - max(bar, SIDE)
        least = self.fontMetrics().averageCharWidth() * LETTERS + 24
        self.columns = max((room + GAP) // (least + GAP), 1)
        width = max((room + GAP) // self.columns - GAP, least)
        height = max(card.height_for(width) for card in self.cards.values())
        for card in self.cards.values():
            self._grid.removeWidget(card)
            card.setFixedSize(QSize(width, height))
            card.hide()
        for column in range(self._grid.columnCount()):
            self._grid.setColumnStretch(column, 0)
        for place, name in enumerate(self.shown):
            self._grid.addWidget(self.cards[name], *divmod(place, self.columns))
            self.cards[name].show()
        self._grid.setColumnStretch(self.columns, 1)  # the last line starts at the left too

    def _move(self, name: str, key: Qt.Key) -> None:
        """Take the keyboard to the card beside, above or below."""
        down, right = _ARROWS[key]
        place = self.shown.index(name) + down * self.columns + right
        if 0 <= place < len(self.shown):
            card = self.cards[self.shown[place]]
            card.setFocus(Qt.FocusReason.OtherFocusReason)
            self.area.ensureWidgetVisible(card)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt's name)
        """Take back the search with Escape, then the page."""
        if event.key() != Qt.Key.Key_Escape:
            super().keyPressEvent(event)
        elif self.search.text():
            self.search.clear()
        else:
            self.back_requested.emit()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt's name)
        """Arrange the cards in the new width."""
        super().resizeEvent(event)
        self._arrange()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt's name)
        """Give the keyboard to the search."""
        super().showEvent(event)
        self.search.setFocus(Qt.FocusReason.OtherFocusReason)
