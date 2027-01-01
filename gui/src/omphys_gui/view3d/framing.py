"""What both 3D views have to look at the whole: a button, the axes with the mouse, and keys."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import partial
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QCursor, QKeySequence, QShortcut
from PySide6.QtWidgets import QPushButton, QToolTip, QWidget

from omphys_gui.qt.icon import icon
from omphys_gui.qt.plot import letter_scale
from omphys_gui.view3d.canvas import Canvas
from omphys_gui.view3d.paint import Paint


class Framing(QObject):
    """The button *Frame*, and the axes and the scale of a canvas.

    Parameters
    ----------
    canvas : Canvas
        The view.
    frame : callable
        Brings all of what is shown back to the view, seen from where it is.
    parent : QWidget
        The owner of the button.

    Signals
    -------
    moved()
        The camera was moved.
    """

    moved = Signal()

    def __init__(self, canvas: Canvas, frame: Callable[[], None], parent: QWidget) -> None:
        super().__init__(parent)
        self.canvas = canvas
        self.compass: Any = None
        """The axes and the scale (:class:`~omphys_gui.view3d.compass.Compass`)."""
        self._others: list[Any] = []  # those of the other figures, hidden
        self.up = 2
        """The axis that stands on the screen when another is looked along."""
        self._frame = frame
        self._over: int | None = None
        self.button = QPushButton(icon("frame"), "", parent)
        self.button.setAccessibleName(self.tr("Frame"))
        self.button.setToolTip(
            self.tr(
                "Frame: see all of it again (F, with the view in use). "
                "X, Y and Z look along an axis"
            )
        )
        self.button.setEnabled(False)  # until something is drawn
        self.button.clicked.connect(lambda _checked=False: self.frame())
        self.keys = [self._key("F", self.frame)]
        self.keys += [self._key(key, partial(self.look, axis)) for axis, key in enumerate("XYZ")]

    def _key(self, key: str, slot: Callable[[], None]) -> QShortcut:
        """Give the view a key, only while it has the keyboard: elsewhere it is a letter."""
        found = QShortcut(QKeySequence(key), self.canvas)
        found.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        found.activated.connect(slot)
        return found

    def show(self, plotter: Any, names: Sequence[str], paint: Paint, *, turns: bool) -> None:
        """Draw the axes, by their names, and the scale."""
        from omphys_gui.view3d.compass import Compass

        if self.compass is not None and self.compass.plotter is not plotter:
            self.compass.hide()
            self._others.append(self.compass)
            self.compass = next((one for one in self._others if one.plotter is plotter), None)
            if self.compass is not None:
                self._others.remove(self.compass)
        if self.compass is None:
            self.compass = Compass(plotter, max(letter_scale(self.canvas), 1.0))
            interactor = plotter.iren.interactor if plotter.iren is not None else None
            if interactor is not None:
                self._watch(interactor, self.compass)
        self.compass.show(names, paint, turns=turns)
        self.button.setEnabled(True)

    def hide(self) -> None:
        """Take them away: there is nothing to look at."""
        if self.compass is not None:
            self.compass.hide()
        self.button.setEnabled(False)

    def close(self) -> None:
        """Let go of the plotter (when the main window closes)."""
        for one in filter(None, (self.compass, *self._others)):
            one.close()
        self.compass = None
        self._others.clear()

    def frame(self) -> None:
        """See all of it again."""
        if self.button.isEnabled():
            self._frame()
            self.moved.emit()

    def look(self, axis: int) -> None:
        """Look along an axis; along it already, from the other end."""
        if self.compass is not None and self.compass.turns:
            self.compass.look(axis, self.up)
            self.frame()

    # ------------------------------------------------------------------ internals
    def _watch(self, interactor: Any, compass: Any) -> None:
        """Take a click on an axis before the camera does, and any other that follows it."""

        def pressed(*_args: Any) -> None:
            axis = compass.axis_at(*interactor.GetEventPosition())
            if axis is not None:
                interactor.GetCommand(tag).SetAbortFlag(1)
                self.look(axis)

        tag = interactor.AddObserver("LeftButtonPressEvent", pressed, 20.0)
        interactor.AddObserver("MouseMoveEvent", lambda *_: self._point(interactor, compass), 20.0)

    def _point(self, interactor: Any, compass: Any) -> None:
        """Say what a click on the axis under the mouse does."""
        axis = compass.axis_at(*interactor.GetEventPosition())
        if axis == self._over:
            return
        self._over = axis
        if axis is None:
            QToolTip.hideText()
            return
        name = compass.names[axis]
        text = self.tr("Look along {0} (key {1})").format(name, "XYZ"[axis])
        QToolTip.showText(QCursor.pos(), text, self.canvas)
