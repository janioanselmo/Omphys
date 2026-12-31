"""The start page: a new model by its space, a file, an example that runs, the last models."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPalette, QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.recent import Recent
from omphys_gui.qt.icon import app_icon, icon
from omphys_gui.qt.plot import soft_colour

GAP = 8
SIDE = 32
"""The least margin at the sides; on a wide window the page is in the middle."""


class Card(QPushButton):
    """A button with a drawing, a title and what it is about; the title is its spoken name."""

    def __init__(self, drawing: str, title: str, about: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAccessibleName(title)
        self.setAccessibleDescription(about)
        side = self.fontMetrics().height() * 3 // 2
        picture = QLabel(self)
        picture.setPixmap(icon(drawing).pixmap(QSize(side, side), self.devicePixelRatio()))
        self._picture, self._drawing, self._side = picture, drawing, side
        self._name = name = QLabel(title, self)
        name.setFont(bold(name.font(), 1.0))
        text = QLabel(about, self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(4)
        for label in (picture, name, text):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            label.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(label)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt's name)
        """Return the size of what is written in it, which a push button does not measure."""
        layout = self.layout()
        return layout.sizeHint() if layout is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt's name)
        """Return the same: no word is cut."""
        return self.sizeHint()

    def rename(self, title: str) -> None:
        """Give it another title."""
        self._name.setText(title)
        self.setAccessibleName(title)

    def draw_again(self) -> None:
        """Draw the icon in the colours of the theme of now."""
        size = QSize(self._side, self._side)
        self._picture.setPixmap(icon(self._drawing).pixmap(size, self.devicePixelRatio()))


class RecentButton(QPushButton):
    """A flat button with the name of a model and, softer, the folder of its file."""

    def __init__(self, recent: Recent, parent: QWidget) -> None:
        super().__init__(parent)
        file, name = recent
        folder = "/".join(file.parent.parts[-2:])
        self.setAccessibleName(name)
        self.setAccessibleDescription(str(file))
        self.setToolTip(str(file))
        self.setFlat(True)
        side = self.fontMetrics().height()
        picture = QLabel(self)
        picture.setPixmap(icon("model").pixmap(QSize(side, side), self.devicePixelRatio()))
        self.where = where = QLabel(folder, self)
        softer = QPalette(self.palette())
        softer.setColor(QPalette.ColorRole.WindowText, QColor(soft_colour(softer)))
        where.setPalette(softer)
        where.setForegroundRole(QPalette.ColorRole.WindowText)  # not that of a button
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(GAP)
        for label in (picture, QLabel(name, self), where):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            label.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(label)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt's name)
        """Return the size of what is written in it, which a push button does not measure."""
        layout = self.layout()
        return layout.sizeHint() if layout is not None else super().sizeHint()


class StartPage(QScrollArea):
    """What the window shows when it opens without a model.

    Signals
    -------
    new_requested(str)
        Start a model in a space: ``2d``, ``2d_axisymmetric`` or ``3d``.
    open_requested()
        Choose a model file.
    example_requested(str)
        Open an example (:data:`omphys_gui.model.examples.EXAMPLES`).
    recent_requested(object)
        Open a model file of the list, a :class:`~pathlib.Path`.
    gallery_requested()
        Show all the examples.
    guide_requested()
        Show the three questions that make a model.
    back_requested()
        Go back to the model being edited.
    """

    new_requested = Signal(str)
    open_requested = Signal()
    example_requested = Signal(str)
    recent_requested = Signal(object)
    gallery_requested = Signal()
    guide_requested = Signal()
    back_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.body = body = QWidget(self)
        self.setWidget(body)
        middle = QHBoxLayout(body)
        middle.setContentsMargins(SIDE, 24, SIDE, 24)
        self._layout = QVBoxLayout()
        middle.addStretch(1)
        middle.addLayout(self._layout)
        middle.addStretch(1)
        self._layout.setSpacing(GAP)

        logo = QLabel(body)
        side = logo.fontMetrics().height() * 3
        logo.setPixmap(app_icon().pixmap(QSize(side, side), self.devicePixelRatio()))
        name = QLabel("Omphys", body)
        name.setFont(bold(name.font(), 1.8))
        question = QLabel(self.tr("What do you want to simulate?"), body)
        words = QVBoxLayout()
        words.setSpacing(0)
        words.addWidget(name)
        words.addWidget(question)
        top = QHBoxLayout()
        top.setSpacing(2 * GAP)
        top.addWidget(logo)
        top.addLayout(words, 1)
        self.back_button = QPushButton(self.tr("Back to the model"), body)
        self.back_button.clicked.connect(lambda _checked=False: self.back_requested.emit())
        self.back_button.hide()
        top.addWidget(self.back_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self._layout.addLayout(top)

        self._layout.addSpacing(GAP)
        self.guided = Card(
            "help",
            self.tr("New here? Start with three questions"),
            self.tr("What to calculate, shape and material: ready to run"),
            body,
        )
        self.guided.clicked.connect(lambda _checked=False: self.guide_requested.emit())
        self._layout.addWidget(self.guided)
        self.cards: dict[str, Card] = {}
        starts = (
            ("2d", "plane", self.tr("2D"), self.tr("A section drawn from shapes")),
            (
                "2d_axisymmetric",
                "axisymmetric",
                self.tr("2D axisymmetric"),
                self.tr("A body of revolution"),
            ),
            ("3d", "geometry", self.tr("3D"), self.tr("Shapes or a CAD file")),
            ("open", "open", self.tr("Open a model"), self.tr("A model file of yours")),
        )
        examples = (
            (
                "heated_plate",
                "heat",
                self.tr("Heated plate"),
                self.tr("Heat transfer, stationary"),
            ),
            (
                "joule_wire",
                "coupling",
                self.tr("Wire heated by its current"),
                self.tr("Electric currents and heat"),
            ),
            (
                "cantilever",
                "solid",
                self.tr("Cantilever beam"),
                self.tr("Solid mechanics, plane stress"),
            ),
            ("lid_driven_cavity", "flow", self.tr("Lid-driven cavity"), self.tr("Laminar flow")),
        )
        self._grids = [
            self._group(self.tr("Start a model"), starts),
            self._group(self.tr("Or open an example that runs"), examples),
        ]
        self.gallery_button = QPushButton(self.tr("See all the examples"), body)
        self.gallery_button.clicked.connect(lambda _checked=False: self.gallery_requested.emit())
        self._layout.addWidget(self.gallery_button, 0, Qt.AlignmentFlag.AlignLeft)
        for key, card in self.cards.items():
            card.clicked.connect(lambda _checked=False, key=key: self._chosen(key))
        self.recent_title = self._title(self.tr("Recent"))
        self.recent_buttons: list[RecentButton] = []
        self._recent = QVBoxLayout()
        self._recent.setSpacing(2)
        self._layout.addLayout(self._recent)
        self._layout.addStretch(1)
        self._columns = 0
        self._arrange()
        self.show_recent(())

    def _title(self, text: str) -> QLabel:
        label = QLabel(text, self.body)
        label.setFont(bold(label.font(), 1.0))
        self._layout.addSpacing(GAP)
        self._layout.addWidget(label)
        return label

    def _group(
        self, title: str, entries: Sequence[tuple[str, str, str, str]]
    ) -> tuple[QGridLayout, list[Card]]:
        self._title(title)
        grid = QGridLayout()
        grid.setSpacing(GAP)
        cards = [Card(*entry[1:], self.body) for entry in entries]
        self.cards.update({entry[0]: card for entry, card in zip(entries, cards, strict=True)})
        self._layout.addLayout(grid)
        return grid, cards

    def _chosen(self, key: str) -> None:
        if key == "open":
            self.open_requested.emit()
        elif key in ("2d", "2d_axisymmetric", "3d"):
            self.new_requested.emit(key)
        else:
            self.example_requested.emit(key)

    def show_recent(self, models: Sequence[Recent]) -> None:
        """Offer the last models, each with its folder, without looking for their files."""
        for button in self.recent_buttons:
            self._recent.removeWidget(button)
            button.hide()
            button.deleteLater()
        self.recent_buttons = []
        for recent in models:
            button, file = RecentButton(recent, self.body), recent.file
            button.clicked.connect(lambda _checked=False, file=file: self._open_recent(file))
            self._recent.addWidget(button)
            self.recent_buttons.append(button)
        self.recent_title.setVisible(bool(models))
        previous: QWidget = self.back_button
        for control in (
            self.guided,
            *self.cards.values(),
            self.gallery_button,
            *self.recent_buttons,
        ):
            QWidget.setTabOrder(previous, control)
            previous = control

    def _open_recent(self, file: Path) -> None:
        self.recent_requested.emit(file)

    def _arrange(self) -> None:
        self._columns = arrange(self, self._grids, self._columns)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt's name)
        """Arrange the cards in the new width."""
        super().resizeEvent(event)
        self._arrange()

    def draw_again(self) -> None:
        """Draw the icons in the colours of the theme of now."""
        for card in (self.guided, *self.cards.values()):
            card.draw_again()


def arrange(page: QScrollArea, grids: Sequence[tuple[QGridLayout, list[Card]]], now: int) -> int:
    """Put four cards in a row, or two or one where four would be cut, in the middle.

    Parameters
    ----------
    page : QScrollArea
        What the cards are in.
    grids : sequence of tuple
        The layouts, each with its cards.
    now : int
        How many are in a row; nothing moves where that is still right.

    Returns
    -------
    int
        How many are in a row.
    """
    widest = max(card.sizeHint().width() for _, cards in grids for card in cards)
    # The room with a scroll bar, there or not: the bar comes and goes with the rows of cards,
    # and the rows with the bar, without end.
    bar = page.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent)
    room = page.width() - bar - 2 * SIDE
    columns = next((n for n in (4, 2) if n * widest + (n - 1) * GAP <= room), 1)
    if columns == now:
        return now
    for grid, cards in grids:
        while (item := grid.takeAt(0)) is not None:
            held = item.widget()
            if held is not None and held not in cards:
                held.deleteLater()
        for place, card in enumerate(cards):
            grid.addWidget(card, place // columns, place % columns)
        # As wide as a card, so that the rows stay in line. A widget: Qt takes away the gap beside
        # a column that has only a spacer.
        for empty in range(len(cards), columns):
            grid.addWidget(QWidget(page.widget()), 0, empty)
        for column in range(4):
            grid.setColumnMinimumWidth(column, widest if column < columns else 0)
            grid.setColumnStretch(column, int(column < columns))
    return columns


def bold(font: QFont, times: float) -> QFont:
    """Return a font in bold and larger by a factor."""
    font.setBold(True)
    font.setPointSizeF(font.pointSizeF() * times)
    return font
