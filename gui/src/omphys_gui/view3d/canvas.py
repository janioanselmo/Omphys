"""A place in the window where VTK draws, if this machine's OpenGL can (ADR 0036 §8).

The VTK window (``pyvistaqt.QtInteractor``) is made the first time something is drawn, and
only after a separate process found OpenGL 3.2 or later (:mod:`omphys_gui.model.graphics`; an
older OpenGL may end the process that tries it). Until then, and where PyVista is missing or
OpenGL is not enough, a text stands in its place. The geometry preview and the results view
each have a canvas; they share the check, which runs once per process.
"""

from __future__ import annotations

from concurrent.futures import Future
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QLabel, QWidget

from omphys_gui.model.graphics import PROBE_TIMEOUT_S, GraphicsCheck, start_graphics_check
from omphys_gui.model.language import tr


class Canvas(QWidget):
    """A widget that holds a VTK window or says why there is none.

    Parameters
    ----------
    parent : QWidget
        The owner.
    name : str
        The accessible name of the VTK window.
    hint : str
        What to say before anything is drawn.
    without : str
        What the user can still do where nothing can be drawn (said with the reason).
    render : bool, optional
        Whether to draw at all (tests, machines without OpenGL).
    graphics : GraphicsCheck, optional
        The answer of the OpenGL check, given instead of running it (tests).
    """

    def __init__(
        self,
        parent: QWidget,
        *,
        name: str,
        hint: str,
        without: str,
        render: bool = True,
        graphics: GraphicsCheck | None = None,
    ) -> None:
        super().__init__(parent)
        self._name = name
        self._without = without
        self._render = render
        self.graphics: GraphicsCheck | None = None
        """The OpenGL check's answer, once read (``None`` before the first drawing)."""
        self.plotter: Any = None
        """The ``pyvistaqt.QtInteractor``, once made."""
        self._answer: Future[GraphicsCheck] | None = None
        if render and graphics is not None:
            self._answer = Future()
            self._answer.set_result(graphics)
        self.setMinimumSize(200, 150)
        self.grid = QGridLayout(self)
        """Where the VTK window is, with room for others beside it (:meth:`put`)."""
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(1)
        self._cell = 0, 0
        self._hint, self._refused = hint, False
        self.placeholder = QLabel(hint, self)
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.grid.addWidget(self.placeholder, *self._cell)

    @property
    def renders(self) -> bool:
        """Whether it draws, as far as is known."""
        return self._render

    def put(self, row: int, column: int) -> None:
        """Move the VTK window, and the text in its place, to a cell of the grid."""
        self._cell = row, column
        for part in (self.placeholder, self.plotter):
            if isinstance(part, QWidget):  # a test may draw without a window
                self.grid.removeWidget(part)
                self.grid.addWidget(part, row, column)

    def say(self, text: str = "") -> None:
        """Say in place of the drawing why there is none yet; nothing gives the hint back.

        That this machine cannot draw stays said.
        """
        if not self._refused:
            self.placeholder.setText(text or self._hint)

    def cover(self, *, on: bool) -> None:
        """Put the text of :meth:`say` in the place of the drawing, or take it away."""
        if isinstance(self.plotter, QWidget):
            self.placeholder.setVisible(on)
            self.plotter.setVisible(not on)

    def _refuse(self, text: str) -> None:
        self._refused = True
        self.placeholder.setText(text)

    def prepare(self) -> None:
        """Start the OpenGL check in the background."""
        if self._render and self._answer is None:
            self._answer = start_graphics_check()

    def open(self) -> Any:
        """Return the plotter, making it the first time; ``None`` if this machine cannot draw.

        Waits for the OpenGL check if it is still running.
        """
        if self.plotter is not None or not self._render or not self._graphics_ok():
            return self.plotter
        try:
            from pyvistaqt import QtInteractor

            plotter = QtInteractor(self)
        except Exception as error:  # noqa: BLE001 (no PyVista, no OpenGL: the rest still works)
            self._render = False
            self._refuse(self.tr("No 3D view: {0}").format(error))
            return None
        plotter.setAccessibleName(self._name)
        self.placeholder.setVisible(False)
        self.grid.addWidget(plotter, *self._cell)
        self.plotter = plotter
        return plotter

    def shut(self) -> None:
        """Free the VTK window (when the main window closes)."""
        if self.plotter is not None:
            self.plotter.close()
            self.plotter = None

    def _graphics_ok(self) -> bool:
        """Read the OpenGL check (waiting for it if needed); off with the reason if not ok."""
        self.prepare()
        assert self._answer is not None
        try:
            check = self._answer.result(timeout=PROBE_TIMEOUT_S)
        except TimeoutError:
            check = GraphicsCheck(ok=False, reason=tr("the OpenGL test did not answer"))
        self.graphics = check
        if not check.ok:
            self._render = False
            self._refuse(check.message(self._without))
        return check.ok
