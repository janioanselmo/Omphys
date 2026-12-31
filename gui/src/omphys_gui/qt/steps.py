"""The bar with the steps of making a model and how far each one is."""

from __future__ import annotations

from collections.abc import Mapping
from functools import partial

from PySide6.QtCore import QEvent, QObject, QSize, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QKeySequence
from PySide6.QtWidgets import (
    QSizePolicy,
    QStyle,
    QStyleOptionToolButton,
    QStylePainter,
    QToolBar,
    QToolButton,
    QWidget,
)

from omphys_gui.model.steps import Progress, Step, StepState
from omphys_gui.qt.icon import icon
from omphys_gui.qt.panels import icon_colours

_ICONS = {Step.MATERIALS: "material"}


class StepBar(QToolBar):
    """One button per step, with a sign and its words: never colour alone (ADR 0036 §8).

    Signals
    -------
    step_requested(object)
        Go to a :class:`~omphys_gui.model.steps.Step`.
    """

    step_requested = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Steps"))
        self.setObjectName("steps")
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setIconSize(QSize(20, 20))
        self._names = {
            Step.GEOMETRY: self.tr("Geometry"),
            Step.MATERIALS: self.tr("Materials"),
            Step.PHYSICS: self.tr("Physics"),
            Step.MESH: self.tr("Mesh"),
            Step.STUDY: self.tr("Study"),
            Step.RESULTS: self.tr("Results"),
        }
        group = QActionGroup(self)
        self.step_actions: dict[Step, QAction] = {}
        for place, step in enumerate(Step, start=1):
            action = QAction(icon(_ICONS.get(step, step.value)), self._names[step], self)
            action.setCheckable(True)
            action.setShortcut(QKeySequence(f"Ctrl+{place}"))
            action.triggered.connect(partial(self._chosen, step))
            group.addAction(action)
            self.addAction(action)
            button = self.widgetForAction(action)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            button.installEventFilter(self)
            self.step_actions[step] = action

    def show_step(self, step: Step) -> None:
        """Mark the step where the window is."""
        self.step_actions[step].setChecked(True)

    def show_states(self, states: Mapping[Step, StepState]) -> None:
        """Say how far each step is, in its text, its tip and what a screen reader says."""
        for step, state in states.items():
            sign, words = self._said(step, state)
            action = self.step_actions[step]
            name = self._names[step]
            action.setText(f"{name}  {sign}")
            keys = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
            action.setToolTip(f"{name} ({keys})\n{words}")
            button = self.widgetForAction(action)
            if isinstance(button, QToolButton):
                button.setAccessibleName(f"{name}, {words}")

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt's name)
        """Underline the step where the window is, as a tab: some styles would fill its button.

        The icon would then be on a colour of the style, where it may not be seen.
        """
        if not isinstance(watched, QToolButton) or event.type() != QEvent.Type.Paint:
            return super().eventFilter(watched, event)
        option = QStyleOptionToolButton()
        watched.initStyleOption(option)
        option.state &= ~QStyle.StateFlag.State_On
        painter = QStylePainter(watched)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option)
        if watched.isChecked():
            line = watched.rect().adjusted(2, watched.height() - 3, -2, 0)
            painter.fillRect(line, QColor(icon_colours(watched.palette())[1]))
        painter.end()
        return True

    def _said(self, step: Step, state: StepState) -> tuple[str, str]:
        if state.progress is Progress.TO_DO:
            return str(state.to_do), self.tr("to fill in or correct: {0}").format(state.to_do)
        if step is Step.MESH and state.progress is Progress.DEFAULT:
            text = self.tr("nothing to do here: the mesh is made by itself when you run")
            return "\N{CHECK MARK}", text
        return {
            Progress.CHECKING: ("\N{HORIZONTAL ELLIPSIS}", self.tr("being checked")),
            Progress.DEFAULT: ("\N{EN DASH}", self.tr("not filled in, and nothing is asked for")),
            Progress.READY: ("\N{CHECK MARK}", self.tr("ready")),
            Progress.NOT_RUN: ("\N{EN DASH}", self.tr("no results yet: run the model")),
            Progress.SHOWN: ("\N{CHECK MARK}", self.tr("results of a run to see")),
        }[state.progress]

    def _chosen(self, step: Step, _checked: bool = False) -> None:
        self.step_requested.emit(step)
