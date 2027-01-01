"""The latest run and the one before it, beside each other in the results view.

The figure of the results view stays the one of the latest run. :class:`Comparison` puts another
beside it, or over it where a long part is then larger, with a title over each and one colour bar
under both. The two figures have one camera, so a part is as large and as far in one as in the
other, and turning one turns both. What they show is made ready by
:mod:`omphys_gui.view3d.compare`, in a thread.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from html import escape
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPaintEvent, QPalette, QShortcut
from PySide6.QtWidgets import QFrame, QLabel, QSizePolicy, QWidget

from omphys_gui.model.language import tr
from omphys_gui.model.results import RunResults
from omphys_gui.qt.panels import paint_of
from omphys_gui.qt.plot import letter_scale
from omphys_gui.qt.workers import LatestTask
from omphys_gui.view3d.bar import end_texts, round_numbers
from omphys_gui.view3d.canvas import Canvas
from omphys_gui.view3d.compare import Pair, make_pair
from omphys_gui.view3d.paint import Paint
from omphys_gui.view3d.results import Display, ResultsScene

if TYPE_CHECKING:
    from omphys_gui.view3d.results_widget import ResultsView

LARGER = 1.15
"""How many times larger the figures must be to be put one over the other."""


class Head(QLabel):
    """What is over a figure: which run it is of, and what it has that the other has not."""

    def say(self, name: str, *more: str, paint: Paint, apart: bool) -> None:
        """Write the name of the run, and the rest in a line of its own (``apart``) or after it."""
        told = [text for text in more if text]
        rest = f"{'<br>' if apart else ' &nbsp; '}{escape('; '.join(told))}" if told else ""
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setText(f"<b>{escape(name)}</b>{rest}")
        self.setAccessibleName(": ".join(filter(None, (name, "; ".join(told)))))
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.setContentsMargins(6, 4, 6, 2)
        _colour(self, paint)


class BarStrip(QWidget):
    """The colour bar of both figures, as the one of a figure (:mod:`omphys_gui.view3d.bar`)."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.title = ""
        self.limits = (0.0, 1.0)
        self._colours = QImage()
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def show_bar(self, title: str, limits: tuple[float, float], table: Any, paint: Paint) -> None:
        """Show a bar: its title, its ends and its colours from the lowest to the highest."""
        import numpy as np

        self.title, self.limits = title, limits
        row = np.ascontiguousarray(
            np.round(255.0 * np.asarray(table)[None, :, :3]), dtype=np.uint8
        )
        size = row.shape[1]
        self._colours = QImage(row.tobytes(), size, 1, 3 * size, QImage.Format.Format_RGB888)
        self._colours = self._colours.copy()  # it does not keep the bytes
        low, high = end_texts(*limits)
        self.setAccessibleName(tr("Colours of both pictures: {0}").format(title))
        self.setAccessibleDescription(tr("{0} to {1}").format(low, high))
        _colour(self, paint)
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt's name)
        """Return the room of the title, the numbers and the bar."""
        return QSize(200, round(3.9 * self.fontMetrics().height()))

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (Qt's name)
        """Draw the title, the round numbers with their marks, and the bar with its ends."""
        painter = QPainter(self)
        painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        metrics = painter.fontMetrics()
        line, width = float(metrics.height()), float(self.width())
        low, high = self.limits
        ends = end_texts(low, high)
        gap = 0.5 * line
        side = max(map(metrics.horizontalAdvance, ends)) + 2.0 * gap
        long = max(min(0.6 * width, 34.0 * line, width - 2.0 * side), 0.2 * width)
        left, top = (width - long) / 2.0, 2.5 * line
        centred, middle = Qt.AlignmentFlag.AlignCenter, Qt.AlignmentFlag.AlignVCenter
        painter.drawText(QRectF(0.0, 0.1 * line, width, line), centred, self.title)
        for many in range(7, 0, -1):  # as many numbers as have room
            numbers = round_numbers(low, high, many)
            widest = max((metrics.horizontalAdvance(text) for _, text in numbers), default=0)
            if len(numbers) < 2:
                break
            if long * (numbers[1][0] - numbers[0][0]) / (high - low) >= widest + 2.0 * gap:
                break
        for value, text in numbers:
            x = left + long * (value - low) / (high - low)
            painter.drawText(QRectF(x - long, 1.2 * line, 2.0 * long, line), centred, text)
            painter.drawLine(QPointF(x, top - 0.25 * line), QPointF(x, top))
        painter.drawImage(QRectF(left, top, long, 0.9 * line), self._colours)
        before = QRectF(0.0, top, left - gap, 0.9 * line)
        after = QRectF(left + long + gap, top, width - left - long - gap, 0.9 * line)
        painter.drawText(before, Qt.AlignmentFlag.AlignRight | middle, ends[0])
        painter.drawText(after, Qt.AlignmentFlag.AlignLeft | middle, ends[1])
        painter.end()


class Comparison(QObject):
    """The run before, beside the one that the results view shows.

    Parameters
    ----------
    view : ResultsView
        The results view, whose controls hold for both.

    Signals
    -------
    changed(bool)
        The two runs are seen together from now on, or only the latest.
    """

    changed = Signal(bool)

    def __init__(self, view: ResultsView) -> None:
        super().__init__(view)
        self._view = view
        self.previous: RunResults | None = None
        """The run before, while the two are seen together."""
        self.pair: Pair | None = None
        """What is drawn of both; ``None`` until it is ready."""
        self._heads = ("", "")
        self._key: tuple[Any, ...] | None = None  # what the pair is of
        self._asked: tuple[Any, ...] | None = None
        self._known: tuple[Path, Any] | None = None
        self._task = LatestTask("omphys-compare", self)
        self._task.finished.connect(self._made)
        self._scene: ResultsScene | None = None
        self._points: list[Any] = [None, None]  # where each figure was last seen from
        self._following = False
        self._laid = ""

        frame = view.canvas
        self.canvas = Canvas(
            frame,
            name=self.tr("3D view of the previous run"),
            hint="",
            without="",
            render=view.canvas.renders,
            graphics=view.canvas.graphics,
        )
        self.before_head, self.now_head = Head(frame), Head(frame)
        self.message = QLabel(frame)
        """What is said in the place of the figure of the run before, where there is none."""
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setMinimumSize(self.canvas.minimumSize())
        self.message.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.strip = BarStrip(frame)
        self.line = QFrame(frame)
        self.line.setFrameStyle(QFrame.Shape.VLine | QFrame.Shadow.Plain)
        self.line.setForegroundRole(QPalette.ColorRole.Mid)
        for part in self._parts:
            part.hide()
        self._escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), view)
        self._escape.activated.connect(self.leave)
        self._escape.setEnabled(False)

    @property
    def _parts(self) -> tuple[QWidget, ...]:
        return self.canvas, self.before_head, self.now_head, self.message, self.strip, self.line

    @property
    def on(self) -> bool:
        """Whether the two runs are seen together."""
        return self.previous is not None

    @property
    def scene(self) -> ResultsScene | None:
        """The figure of the run before, where there is one."""
        return self._scene if self.pair is not None and self.pair.before is not None else None

    # ------------------------------------------------------------------ in and out
    def enter(self, previous: RunResults, heads: tuple[str, str] = ("", "")) -> None:
        """See a run beside the one shown; ``heads`` is what to write over each."""
        self._forget()
        self.previous, self._heads = previous, heads
        self._escape.setEnabled(True)
        self.changed.emit(True)

    def leave(self) -> None:
        """See only the latest run."""
        if not self.on:
            return
        self._forget()
        self.previous = None
        self._escape.setEnabled(False)
        self._lay("")
        if self._scene is not None:
            self._scene.clear()
        scene = self._view.scene
        if scene is not None:
            scene.beside, scene.arrows_of = (), None
            scene.shared, scene.bar = False, "picture"
        self.changed.emit(False)

    def shut(self) -> None:
        """Free the figure and stop reading (when the main window closes)."""
        self._task.shutdown()
        if self.canvas.plotter is not None:
            import pyvista as pv

            own: Any = pv.Camera
            self.canvas.plotter.camera = own()  # it has that of the other
        self._scene = None
        self.canvas.shut()

    def _forget(self) -> None:
        self._task.drop()
        self.pair = self._key = self._asked = self._known = None

    # ------------------------------------------------------------------ what is seen
    def ready(self, display: Display) -> Pair | None:
        """Return what to draw now; ``None`` while it is read, and the view is drawn after it."""
        view = self._view
        field, frame, mesh = view.field, view.frame, view.mesh
        assert self.previous is not None
        if view.results is None or field is None or frame is None or mesh is None:
            return None
        display = replace(display, span=None)
        key = (field.stem, frame, display)
        if self._matches(self._key, mesh, key):
            return self.pair
        if not self._matches(self._asked, mesh, key):
            self._asked = (mesh, key)
            results, previous, known = view.results, self.previous, self._known
            self._task.request(
                lambda: make_pair(results, field, frame, mesh, display, previous, known)
            )
        return None

    @staticmethod
    def _matches(one: tuple[Any, ...] | None, mesh: Any, key: tuple[Any, ...]) -> bool:
        return one is not None and one[0] is mesh and one[1] == key

    def _made(self, number: int, answer: object) -> None:
        if number != self._task.number or self._asked is None:
            return
        if not isinstance(answer, Pair):
            self.leave()
            self._view.say_problem(f"{type(answer).__name__}: {answer}")
            return
        self.pair, self._key, self._asked = answer, self._asked, None
        before = answer.before
        self._known = None if before is None else (before.frame.file, before.mesh)
        self._view.draw_again()

    def told(self, display: Display) -> bool:
        """Whether all there is to say is known, where nothing can be drawn."""
        return self.ready(display) is not None

    def words(self, text: str, tip: str) -> tuple[str, str]:
        """Return what to say under the figures, and its tip: of both runs, once they are seen."""
        view = self._view
        if not self.on or view.pages.currentWidget() is not view.canvas:
            return text, tip
        pair = self.ready(view.display)
        if pair is None:
            return self.tr("Reading the previous run..."), ""
        return (pair.text, pair.tip) if pair.text else (text, tip)

    # ------------------------------------------------------------------ drawing
    @property
    def corner(self) -> Any:
        """The plotter that has the axes and the scale: that of the first figure."""
        scene = self.scene or self._view.scene
        return scene.plotter if scene is not None else None

    def open(self, pair: Pair) -> None:
        """Make room for both, and the figure of the run before the first time."""
        self._lay(self._laid or "beside")
        if pair.before is None or self._view.scene is None or self._scene is not None:
            return
        plotter = self.canvas.open()
        if plotter is None:
            return
        self._scene = ResultsScene(plotter, max(letter_scale(self._view), 1.0), bar="none")
        plotter.camera = self._view.scene.plotter.camera
        self._scene.shared = True
        for place, one in enumerate((plotter, self._view.scene.plotter)):
            one.renderer.AddObserver("EndEvent", lambda *_, place=place: self._seen(place))
        if plotter.iren is not None:  # none in a plotter without a window
            plotter.iren.add_observer("EndInteractionEvent", lambda *_: self._view.changed.emit())

    def draw(self, pair: Pair, *, keep_camera: bool, camera: Mapping[str, Any] | None) -> None:
        """Draw both figures: the size and the place of the parts are those of both together."""
        scene, first = self._view.scene, self._scene
        assert scene is not None
        scene.bar = "none"
        scene.beside, scene.arrows_of, scene.shared = (), None, True
        if pair.before is not None and first is not None:
            side = pair.before
            first.paint = scene.paint
            first.arrows_of = scene.arrows_of = max(side.mesh.length, pair.now.mesh.length)
            first.show(
                side.mesh,
                side.field,
                side.display,
                keep_camera=True,
                marks=side.marks,
                render=False,
            )
            scene.beside = first.shapes
        now = pair.now
        scene.show(
            now.mesh,
            now.field,
            now.display,
            keep_camera=keep_camera,
            camera=camera,
            marks=now.marks,
        )
        self.arrange()
        if pair.before is not None and first is not None:
            first.plotter.render()

    def tell(self, pair: Pair) -> None:
        """Write what is over the figures and between them, and the colour bar."""
        paint = paint_of(self._view.palette())
        apart = self._laid != "over"
        drawn = pair.before is not None
        self.before_head.say(
            self.tr("Previous run"),
            pair.times[0],
            self._heads[0],
            pair.note_before,
            paint=paint,
            apart=apart,
        )
        self.now_head.say(self.tr("Now"), pair.times[1], self._heads[1], paint=paint, apart=apart)
        self.message.setText(pair.problem)
        _colour(self.message, paint)
        self.message.setVisible(not drawn)
        self.canvas.setVisible(drawn)
        scene = self._view.scene
        self.strip.setVisible(scene is not None)
        if scene is not None and scene.limits is not None:
            self.strip.show_bar(scene.title, scene.limits, scene.colour_table(), paint)

    def arrange(self) -> None:
        """Put the figures beside each other, or one over the other where they are then larger."""
        scene = self._view.scene
        if not self.on or not self._laid or scene is None or scene.reach is None:
            return
        across, up = scene.reach
        line = self._view.fontMetrics().height()
        width = float(self._view.canvas.width())
        height = float(self._view.canvas.height()) - self.strip.sizeHint().height()
        beside = min(width / 2.0 / across, (height - 2.5 * line) / up)
        over = min(width / across, (height - 3.5 * line) / 2.0 / up)
        now = self._laid == "over"
        wanted = over > (1.0 if now else LARGER) * beside
        if wanted != now:
            self._lay("over" if wanted else "beside")
            if self.pair is not None:
                self.tell(self.pair)

    def _lay(self, how: str) -> None:
        """Lay the figures ``beside`` or ``over`` each other; empty for the latest alone."""
        if how == self._laid:
            return
        self._laid = how
        frame = self._view.canvas
        grid = frame.grid
        for part in self._parts:
            grid.removeWidget(part)
        for place in range(6):
            grid.setRowStretch(place, 0)
        for place in range(3):
            grid.setColumnStretch(place, 0)
        if not how:
            frame.put(0, 0)
            for part in self._parts:
                part.hide()
            return
        over = how == "over"
        rows = (1, 3) if over else (1, 1)
        column = 0 if over else 2
        grid.addWidget(self.before_head, 0, 0)
        grid.addWidget(self.canvas, rows[0], 0)
        grid.addWidget(self.message, rows[0], 0)
        grid.addWidget(self.now_head, rows[1] - 1, column)
        frame.put(rows[1], column)
        grid.addWidget(self.strip, 4, 0, 1, column + 1)
        if not over:
            grid.addWidget(self.line, 0, 1, 2, 1)
        for row in set(rows):
            grid.setRowStretch(row, 1)
        for place in {0, column}:
            grid.setColumnStretch(place, 1)
        for part in (self.before_head, self.now_head, self.strip):
            part.show()
        self.line.setVisible(not over)

    # ------------------------------------------------------------------ one camera
    def _seen(self, place: int) -> None:
        """Draw the other figure too when this one is seen from another place."""
        if not self.on or self.scene is None:
            return
        self._points[place] = self._point()
        if self._points[0] != self._points[1] and not self._following:
            self._following = True
            QTimer.singleShot(0, self, self._follow)

    def _follow(self) -> None:
        self._following = False
        first, scene = self.scene, self._view.scene
        if not self.on or first is None or scene is None:
            return
        now = self._point()
        for place, one in enumerate((first, scene)):
            if self._points[place] != now:
                one.plotter.render()

    def _point(self) -> tuple[Any, ...]:
        assert self._view.scene is not None
        seen = self._view.scene.plotter.renderer.GetActiveCamera()
        return (
            seen.GetPosition(),
            seen.GetFocalPoint(),
            seen.GetViewUp(),
            seen.GetViewAngle(),
            seen.GetParallelScale(),
        )


def _colour(widget: QWidget, paint: Paint) -> None:
    """Give a widget the background and the letters of a figure."""
    palette = widget.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(paint.paper))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(paint.ink))
    widget.setPalette(palette)
    widget.setAutoFillBackground(True)
