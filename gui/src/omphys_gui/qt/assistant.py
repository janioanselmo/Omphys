"""The guided start: three questions on one page, and a button that makes the model."""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPalette, QPen, QResizeEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.assistant import (
    BODIES,
    GOALS,
    MATERIALS,
    PHYSICS,
    Body,
    Goal,
    Option,
    model,
    says,
    suitable,
)
from omphys_gui.model.language import later, tr
from omphys_gui.model.library import LibraryMaterial
from omphys_gui.qt.focus import follow_reading_order
from omphys_gui.qt.materials import MaterialDialog
from omphys_gui.qt.start import GAP, SIDE, Card, arrange, bold

ANY_OTHER = Option(later("Another material..."), later("Choose it in the library"), "search")

LETTERS = 30
"""The most of a material's name on its card; the tip has it whole."""


TINT = 28
"""How strong the tint of the card that is chosen is, of 255."""


class Answer(Card):
    """A card that stays chosen, with a tick and a line around it: never colour alone."""

    def __init__(self, option: Option, parent: QWidget) -> None:
        super().__init__(option.drawing, tr(option.title), tr(option.about), parent)
        self.setCheckable(True)
        self.tick = QLabel("\N{CHECK MARK}", self)
        self.tick.setFont(bold(self.tick.font(), 1.2))
        self.tick.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.tick.adjustSize()
        self.tick.hide()
        self.toggled.connect(self.tick.setVisible)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt's name)
        """Keep the tick in the corner."""
        super().resizeEvent(event)
        self.tick.move(self.width() - self.tick.width() - 12, 10)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt's name)
        """Draw the card that is chosen as the others, with a tint and a line around it.

        A style may fill a button that is pressed in with the strong colour of the system, where
        neither the text nor the icon is seen.
        """
        if not self.isChecked():
            super().paintEvent(event)
            return
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.state &= ~QStyle.StateFlag.State_On
        option.state |= QStyle.StateFlag.State_Off
        painter = QStylePainter(self)
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        line = self.palette().color(QPalette.ColorRole.Highlight)
        painter.setPen(QPen(line, 2))
        painter.setBrush(QColor(line.red(), line.green(), line.blue(), TINT))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 3, 3)
        painter.end()


class AssistantPage(QScrollArea):
    """What to calculate, which shape and which material; every question has an answer already.

    Parameters
    ----------
    library : callable
        Reads the materials of the library, the first time that they are asked for.
    parent : QWidget, optional
        The window.

    Signals
    -------
    model_made(object)
        A complete model, a :class:`~omphys_gui.model.document.ModelDocument`.
    back_requested()
        Go back to the start page.
    """

    model_made = Signal(object)
    back_requested = Signal()

    def __init__(
        self, library: Callable[[], Sequence[LibraryMaterial]], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._library = library
        self.goal, self.shape_, self.material = Goal.HEAT, Body.BAR, next(iter(MATERIALS))
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        body = QWidget(self)
        self.setWidget(body)
        middle = QHBoxLayout(body)
        middle.setContentsMargins(SIDE, 24, SIDE, 24)
        self._layout = QVBoxLayout()
        self._layout.setSpacing(GAP)
        middle.addStretch(1)
        middle.addLayout(self._layout)
        middle.addStretch(1)

        title = QLabel(self.tr("Three questions, and the model is ready"), body)
        title.setFont(bold(title.font(), 1.8))
        self.back_button = QPushButton(self.tr("Start page"), body)
        self.back_button.clicked.connect(lambda _checked=False: self.back_requested.emit())
        top = QHBoxLayout()
        top.addWidget(title, 1)
        top.addWidget(self.back_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self._layout.addLayout(top)

        self.goals = {goal: Answer(option, body) for goal, option in GOALS.items()}
        self.bodies = {shape: Answer(option, body) for shape, option in BODIES.items()}
        self.materials = {name: Answer(option, body) for name, option in MATERIALS.items()}
        self.other = Answer(ANY_OTHER, body)
        self._grids: list[tuple[QGridLayout, list[Card]]] = []
        self._ask(self.tr("1. What do you want to know?"), list(self.goals.values()))
        self._ask(self.tr("2. What shape is the part?"), list(self.bodies.values()))
        self._ask(self.tr("3. What is it made of?"), [*self.materials.values(), self.other])

        self.summary = QLabel(body)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        self.summary.setAccessibleName(self.tr("What the model will be"))
        self.make_button = QPushButton(self.tr("Make the model"), body)
        self.make_button.setFont(bold(self.make_button.font(), 1.0))
        self.make_button.clicked.connect(
            lambda _checked=False: self.model_made.emit(
                model(self.goal, self.shape_, self.material)
            )
        )
        foot = QHBoxLayout()
        foot.setSpacing(2 * GAP)
        foot.addWidget(self.summary, 1)
        foot.addWidget(self.make_button)
        self._layout.addSpacing(2 * GAP)
        self._layout.addLayout(foot)
        self._layout.addStretch(1)
        self._columns = 0
        self._show_answers()
        for goal, card in self.goals.items():
            card.clicked.connect(lambda _checked=False, goal=goal: self._goal_chosen(goal))
        for shape, card in self.bodies.items():
            card.clicked.connect(lambda _checked=False, shape=shape: self._shape_chosen(shape))
        for name, card in self.materials.items():
            card.clicked.connect(lambda _checked=False, name=name: self._material_chosen(name))
        self.other.clicked.connect(lambda _checked=False: self._other_chosen())
        self._arrange()
        follow_reading_order(self)

    def _ask(self, question: str, cards: list[Card]) -> None:
        label = QLabel(question, self.widget())
        label.setFont(bold(label.font(), 1.0))
        self._layout.addSpacing(GAP)
        self._layout.addWidget(label)
        grid = QGridLayout()
        grid.setSpacing(GAP)
        self._layout.addLayout(grid)
        self._grids.append((grid, cards))
        group = QButtonGroup(self)
        for card in cards:
            card.setAccessibleDescription(f"{question} {card.accessibleDescription()}")
            group.addButton(card)

    # ------------------------------------------------------------------ answers
    def _goal_chosen(self, goal: Goal) -> None:
        self.goal = goal
        if self.material not in MATERIALS and self.material not in {
            material.id for material in suitable(self._library(), goal)
        }:
            self.material = next(iter(MATERIALS))
        self._show_answers()

    def _shape_chosen(self, shape: Body) -> None:
        self.shape_ = shape
        self._show_answers()

    def _material_chosen(self, name: str) -> None:
        self.material = name
        self._show_answers()

    def _other_chosen(self) -> None:
        """Take a material of the library, or keep the one there was."""
        self.material = self.ask_material() or self.material
        self._show_answers()

    def ask_material(self) -> str | None:
        """Ask for a material of the library (a dialog; tests replace it)."""
        dialog = MaterialDialog(suitable(self._library(), self.goal), self)
        return dialog.chosen() if dialog.exec() == QDialog.DialogCode.Accepted else None

    def _show_answers(self) -> None:
        self.goals[self.goal].setChecked(True)
        self.bodies[self.shape_].setChecked(True)
        self.materials.get(self.material, self.other).setChecked(True)
        title, tip = tr(ANY_OTHER.title), ""
        if self.material not in MATERIALS:
            tip = next((m.title for m in self._library() if m.id == self.material), self.material)
            title = tip if len(tip) <= LETTERS else f"{tip[:LETTERS]}\N{HORIZONTAL ELLIPSIS}"
        self.other.rename(title)
        self.other.setToolTip(tip)
        self.summary.setText(
            f"{says(self.goal)} "
            + self.tr("Every size and value can be changed in the model, before or after the run.")
        )

    def offer(self, installed: Collection[str] | None) -> None:
        """Hide what no installed module calculates.

        Parameters
        ----------
        installed : collection of str or None
            The types of physics there are; ``None`` while the modules are being read.
        """
        for goal, card in self.goals.items():
            card.setVisible(installed is None or PHYSICS[goal] in installed)
        if self.goals[self.goal].isHidden():
            there = [goal for goal, card in self.goals.items() if not card.isHidden()]
            if there:
                self._goal_chosen(there[0])

    # ------------------------------------------------------------------ on the screen
    def _arrange(self) -> None:
        self._columns = arrange(self, self._grids, self._columns)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt's name)
        """Arrange the cards in the new width."""
        super().resizeEvent(event)
        self._arrange()

    def draw_again(self) -> None:
        """Draw the icons in the colours of the theme of now."""
        for _, cards in self._grids:
            for card in cards:
                card.draw_again()
