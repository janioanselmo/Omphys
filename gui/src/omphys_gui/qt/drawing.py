"""The sheet where an outline is drawn with the mouse, in the place of the 3D view (ADR 0066).

A click puts a corner, a click on the first one closes the outline; a length or a place typed goes
to the field over the sheet, which has the keyboard all the time. Every rule is in
:mod:`omphys_gui.model.drawing`. The sheet draws the lines itself, so it follows the mouse without
Gmsh, and works where there is no OpenGL.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import replace
from itertools import pairwise

from PySide6.QtCore import QEvent, QLocale, QPointF, QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import (
    QAccessible,
    QAccessibleAnnouncementEvent,
    QColor,
    QFontMetrics,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QPixmap,
    QPolygonF,
    QResizeEvent,
    QShowEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.drawing import (
    UNITS,
    Drawing,
    DrawingError,
    Ground,
    Paper,
    Point,
    Snap,
    Target,
    factor,
    number,
    shown,
    snap,
    stepped,
)
from omphys_gui.model.placing import round_step
from omphys_gui.qt.panels import (
    SEVERITY_MARKS,
    CompactBox,
    icon_colours,
    paint_of,
    severity_colour,
)

_ARROWS = {
    Qt.Key.Key_Left: (-1, 0),
    Qt.Key.Key_Right: (1, 0),
    Qt.Key.Key_Up: (0, 1),
    Qt.Key.Key_Down: (0, -1),
}
_LEAP = 5
"""Steps of an arrow with Shift."""
_ZOOM = 1.25
_BLANK = 10
"""A sheet with nothing on it shows this many units, and a little more."""


class Sheet(QWidget):
    """The squared paper: the geometry there is, the outline, and where the next point goes.

    Parameters
    ----------
    parent : QWidget
        The owner.

    Signals
    -------
    pointed()
        The pointer moved, or the paper under it.
    clicked()
        The left button went down.
    """

    pointed = Signal()
    clicked = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAccessibleName(self.tr("Drawing sheet"))
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMinimumSize(200, 150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.drawing = Drawing("polygon")
        self.ground = Ground()
        self.target: Target | None = None
        """Where the next point would go."""
        self.paper = Paper(1, 1)
        self._framed = False
        self._mouse: QPointF | None = None  # while it is the mouse that points
        self._pan: QPointF | None = None
        self._under: tuple[object, QPixmap] | None = None

    # ------------------------------------------------------------------ what it shows
    def start(self, drawing: Drawing, ground: Ground) -> None:
        """Show a clean sheet over the geometry there is."""
        self.drawing, self.ground, self.target = drawing, ground, None
        self._mouse = self._pan = self._under = None
        self._framed = False
        self._frame()

    def show_ground(self, ground: Ground) -> None:
        """Show the geometry built meanwhile; the sheet stays where it is."""
        if ground != self.ground:
            self.ground, self._under = ground, None
            if not self.drawing.points:
                self._framed = False
                self._frame()
            self._point_again()

    def _frame(self) -> None:
        """Show the geometry there is, or as many units as a new part takes."""
        points = [p for line in self.ground.lines for p in line]
        if not points:
            size = _BLANK * factor(self.drawing.unit)
            points = [(0.0, 0.0), (size, 0.6 * size)]
        if self.drawing.turned:
            points.append((0.0, points[0][1]))
        self.paper = Paper.around(points, self.width(), self.height())
        self._framed = self.isVisible()  # else its size is still to come
        self.update()

    def change_unit(self, unit: str) -> None:
        """Draw in another unit; an empty sheet shows as many of the new one."""
        self.drawing.unit = unit
        if not self.drawing.points and not self.ground.lines:
            self._framed = False
            self._frame()
        self._point_again()

    def keep_in_sight(self, point: Point) -> None:
        """Widen the paper to have a point on it."""
        if self.paper.shows(point, 8):
            return
        width, height = self.width(), self.height()
        edges = [self.paper.at(0, 0), self.paper.at(width, height), point]
        self.paper = Paper.around(edges, width, height)
        self._point_again()

    # ------------------------------------------------------------------ the pointer
    def _point_again(self) -> None:
        """Find where the mouse points, after it or the paper moved."""
        if self._mouse is not None:
            at = self._mouse
            self.drawing.pointer = snap(
                self.paper,
                at.x(),
                at.y(),
                self.drawing.unit,
                self.drawing.points,
                self.ground.corners,
                turned=self.drawing.turned,
            )
        self.pointed.emit()
        self.update()

    def arrow(self, way: tuple[int, int], *, fresh: bool) -> None:
        """Move the pointer by a step of the grid.

        Parameters
        ----------
        way : tuple of int
            How many steps across and up.
        fresh : bool
            Start from the last point, to show the way of a length that is typed.
        """
        drawing = self.drawing
        start = drawing.pointer.point if drawing.pointer is not None else None
        if drawing.points and (fresh or start is None):
            start = drawing.points[-1]
        elif start is None:
            start = (0.0, 0.0)
            way = (0, 0)  # the first arrow brings the pointer
        self._mouse = None
        moved = stepped(start, way, self.paper, drawing.unit, turned=drawing.turned)
        drawing.pointer = Snap(moved)
        self.keep_in_sight(moved)
        self.pointed.emit()
        self.update()

    def went_on(self) -> None:
        """Point again after a point was put or taken back."""
        points = self.drawing.points
        if points:
            self.keep_in_sight(points[-1])
        if self._mouse is None and points:
            self.drawing.pointer = Snap(points[-1])
        self._point_again()

    def zoom(self, by: float, at: QPointF | None = None) -> None:
        """Look closer, or from farther, with the point under the mouse left where it is."""
        at = at or QPointF(self.width() / 2, self.height() / 2)
        self.paper = self.paper.zoomed(by, at.x(), at.y())
        self._point_again()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802, D102
        if event.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton):
            self._pan = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif event.button() == Qt.MouseButton.LeftButton:
            self._mouse = event.position()
            self._point_again()
            self.clicked.emit()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802, D102
        if self._pan is not None:
            by = event.position() - self._pan
            self._pan = event.position()
            self.paper = self.paper.moved(by.x(), by.y())
        self._mouse = event.position()
        self._point_again()

    def mouseReleaseEvent(self, _event: QMouseEvent) -> None:  # noqa: N802, D102
        self._pan = None
        self.setCursor(Qt.CursorShape.CrossCursor)

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802, D102
        turned = event.angleDelta().y() / 120
        if turned:
            self.zoom(_ZOOM**turned, event.position())
        event.accept()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802, D102
        super().resizeEvent(event)
        if self._framed:
            self.paper = replace(self.paper, width=self.width(), height=self.height())
        else:
            self._frame()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802, D102
        super().showEvent(event)
        if not self._framed:
            self._frame()

    # ------------------------------------------------------------------ drawing
    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802, D102
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._background())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._paint_outline(painter)
        painter.end()

    def _at(self, point: Point) -> QPointF:
        return QPointF(*self.paper.pixel(point))

    def _background(self) -> QPixmap:
        """Return the grid and the geometry there is, drawn once for each place and zoom."""
        ratio = self.devicePixelRatioF()
        key = (
            *(self.paper, self.size(), ratio, self.drawing.unit, self.drawing.turned),
            *(self.palette().cacheKey(), self.font().key()),
        )
        if self._under is None or self._under[0] != key:
            picture = QPixmap(QSize(round(self.width() * ratio), round(self.height() * ratio)))
            picture.setDevicePixelRatio(ratio)
            paint = paint_of(self.palette())
            picture.fill(QColor(paint.paper))
            painter = QPainter(picture)
            self._paint_grid(painter, QColor(paint.ink))
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._paint_ground(painter, QColor(paint.ink), paint.names)
            painter.end()
            self._under = (key, picture)
        return self._under[1]

    def _paint_grid(self, painter: QPainter, ink: QColor) -> None:
        paper, unit = self.paper, self.drawing.unit
        step = paper.step(unit)
        size = step * factor(unit)
        left, top = paper.at(0, 0)
        right, bottom = paper.at(self.width(), self.height())
        metrics = painter.fontMetrics()
        texts: list[tuple[QPointF, str]] = []
        far = max(map(abs, (left, right, bottom, top)))
        every = _apart(size / paper.per_pixel, step, number(far, unit), metrics)
        for axis, (low, high) in enumerate(((left, right), (bottom, top))):
            for place in range(math.ceil(low / size), math.floor(high / size) + 1):
                if axis == 0 and self.drawing.turned and place < 0:
                    continue
                point = (place * size, 0.0) if axis == 0 else (0.0, place * size)
                at = self._at(point)
                strength = 0.45 if place == 0 else (0.2 if place % every == 0 else 0.08)
                painter.setPen(QPen(_faint(ink, strength), 1))
                if axis == 0:
                    painter.drawLine(QPointF(at.x(), 0), QPointF(at.x(), self.height()))
                else:
                    start = max(self._at((0.0, 0.0)).x(), 0.0) if self.drawing.turned else 0.0
                    painter.drawLine(QPointF(start, at.y()), QPointF(self.width(), at.y()))
                if place % every == 0:
                    text = _written(float(number(place * size, unit)))
                    wide = metrics.horizontalAdvance(text)
                    if axis == 0:
                        texts.append((QPointF(at.x() - wide / 2, self.height() - 5), text))
                    elif at.y() < self.height() - 1.5 * metrics.height():
                        texts.append((QPointF(4, at.y() + metrics.ascent() / 2 - 1), text))
        paper_colour = QColor(paint_of(self.palette()).paper)
        for at, text in texts:
            box = QRectF(metrics.boundingRect(text)).translated(at).adjusted(-2, 0, 2, 0)
            painter.fillRect(box, _faint(paper_colour, 0.85))
            painter.setPen(_faint(ink, 0.7))
            painter.drawText(at, text)
        self._name_axes(painter, ink)

    def _name_axes(self, painter: QPainter, ink: QColor) -> None:
        """Name the two axes at their ends, and draw the one that the shape turns about."""
        across, up = self.drawing.axes
        origin = self._at((0.0, 0.0))
        metrics = painter.fontMetrics()
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(ink)
        y = min(max(origin.y(), 2.0 * metrics.height()), self.height() - 2.0 * metrics.height())
        x = min(max(origin.x(), 40.0), self.width() - 40.0)
        unit = self.drawing.unit
        name = f"{across} ({unit})"
        painter.drawText(QPointF(self.width() - metrics.horizontalAdvance(name) - 12, y - 5), name)
        painter.drawText(QPointF(x + 6, metrics.height()), f"{up} ({unit})")
        if self.drawing.turned and 0 <= origin.x() <= self.width():
            painter.setPen(QPen(ink, 2, Qt.PenStyle.DashDotLine))
            painter.drawLine(QPointF(origin.x(), 0), QPointF(origin.x(), self.height()))
            painter.setPen(ink)
            painter.save()
            painter.translate(origin.x() - 14, self.height() / 2)
            painter.rotate(-90)
            painter.drawText(QPointF(0, 0), self.tr("Axis of rotation"))
            painter.restore()
        font.setBold(False)
        painter.setFont(font)

    def _paint_ground(self, painter: QPainter, ink: QColor, names: Sequence[str]) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)  # no seams between cells
        for place, triangle in self.ground.areas:
            painter.setBrush(_faint(QColor(names[place % len(names)]) if place >= 0 else ink, 0.2))
            painter.drawPolygon(QPolygonF([self._at(p) for p in triangle]))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(_faint(ink, 0.6), 1.5))
        for a, b in self.ground.lines:
            painter.drawLine(self._at(a), self._at(b))

    def _paint_outline(self, painter: QPainter) -> None:
        drawing, target = self.drawing, self.target
        paint = paint_of(self.palette())
        accent = QColor(icon_colours(self.palette())[1])
        fault = severity_colour("error", self.palette()) or accent
        places = [self._at(p) for p in drawing.points]
        ends = [*places, *places[:1]] if drawing.closed else places
        if drawing.closed:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_faint(accent, 0.3))
            painter.drawPolygon(QPolygonF(places))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for side, (a, b) in enumerate(pairwise(ends)):
            wrong = target is not None and target.side == side
            painter.setPen(QPen(fault if wrong else accent, 4 if wrong else 2.5))
            painter.drawLine(a, b)
        if target is not None and not drawing.closed:
            self._paint_target(painter, target, accent, fault)
        painter.setPen(QPen(accent, 2))
        painter.setBrush(QColor(paint.paper))
        for place in places:
            painter.drawEllipse(place, 4, 4)
        self._paint_lengths(painter, QColor(paint.ink), QColor(paint.paper))
        if target is not None and not drawing.closed:
            self._paint_tag(painter, target, QColor(paint.ink), QColor(paint.paper))

    def _paint_target(
        self, painter: QPainter, target: Target, accent: QColor, fault: QColor
    ) -> None:
        """Draw the line that the next point would make, and what it is in line with."""
        points, at = self.drawing.points, self._at(target.point)
        pointer = self.drawing.pointer
        if pointer is not None and pointer.point == target.point:
            painter.setPen(QPen(_faint(accent, 0.8), 1, Qt.PenStyle.DotLine))
            for guide in pointer.guides:
                if guide != (points[-1] if points else None):
                    painter.drawLine(self._at(guide), at)
        colour = fault if target.problem else accent
        if points:
            painter.setPen(QPen(colour, 2, Qt.PenStyle.DashLine))
            painter.drawLine(self._at(points[-1]), at)
        painter.setPen(QPen(colour, 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        ring = 10 if target.closes or (pointer is not None and pointer.on_corner) else 5
        painter.drawEllipse(at, ring, ring)

    def _paint_lengths(self, painter: QPainter, ink: QColor, paper: QColor) -> None:
        """Write the length of each side beside its middle, where there is room."""
        drawing, metrics = self.drawing, painter.fontMetrics()
        ends = [*drawing.points, *drawing.points[:1]] if drawing.closed else drawing.points
        for a, b in pairwise(ends):
            text = self.length(math.dist(a, b))
            wide = metrics.horizontalAdvance(text)
            (x0, y0), (x1, y1) = self.paper.pixel(a), self.paper.pixel(b)
            if math.hypot(x1 - x0, y1 - y0) < wide + 16:
                continue
            box = QRectF(0, 0, wide + 6, metrics.height())
            box.moveCenter(QPointF((x0 + x1) / 2, (y0 + y1) / 2))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(paper)
            painter.drawRoundedRect(box, 3, 3)
            painter.setPen(ink)
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_tag(self, painter: QPainter, target: Target, ink: QColor, paper: QColor) -> None:
        """Write the length and the place beside the pointer, inside the sheet."""
        text = self.said(target)
        metrics = painter.fontMetrics()
        box = QRectF(0, 0, metrics.horizontalAdvance(text) + 14, metrics.height() + 8)
        at = self._at(target.point)
        x = at.x() + 16 if at.x() + 16 + box.width() < self.width() else at.x() - 16 - box.width()
        y = at.y() - 16 - box.height() if at.y() > 24 + box.height() else at.y() + 16
        box.moveTo(
            min(max(x, 2.0), max(self.width() - box.width() - 2, 2.0)),
            min(max(y, 2.0), max(self.height() - box.height() - 2, 2.0)),
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_faint(ink, 0.9))
        painter.drawRoundedRect(box, 4, 4)
        painter.setPen(paper)
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    def length(self, metres: float) -> str:
        """Write a length in the unit of the drawing, to be read and not typed."""
        unit = self.drawing.unit
        return _written(shown(metres, unit, self.paper.step(unit)))

    def said(self, target: Target) -> str:
        """Write the length of the next line and where it ends: ``6 cm  (6; 1)``."""
        drawing, unit = self.drawing, self.drawing.unit
        x, y = map(self.length, target.point)
        across, up = drawing.axes
        place = f"{across} {x}   {up} {y} {unit}"
        if target.closes and not target.problem:
            return self.tr("Close")
        if not drawing.points:
            return place
        length = self.length(math.dist(drawing.points[-1], target.point))
        return f"{length} {unit}   ({x}; {y})"


class DrawingPanel(QWidget):
    """The sheet, with the field to type in and the buttons over it.

    Signals
    -------
    finished(object)
        The outline was closed: the :class:`~omphys_gui.model.drawing.Drawing`.
    given_up()
        The user wants no outline.
    """

    finished = Signal(object)
    given_up = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAccessibleName(self.tr("Draw an outline"))
        self.sheet = Sheet(self)
        self.sheet.pointed.connect(self._pointed)
        self.sheet.clicked.connect(self._clicked)
        self.message = QLabel(self)
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setAccessibleName(self.tr("What to do next"))
        self.message.setMinimumHeight(2 * self.message.fontMetrics().lineSpacing())
        self.message.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.field = QLineEdit(self)
        self.field.setAccessibleName(self.tr("Length, or place, of the next point"))
        self.field.setToolTip(
            self.tr(
                "6 is a line of 6 the way the mouse points; 6, 1 is a place. With another unit: "
                "25 mm. Enter puts the point."
            )
        )
        self.field.setMinimumWidth(80)
        self.field.textChanged.connect(lambda _text: self._pointed())
        self.field.installEventFilter(self)
        self.sheet.setFocusProxy(self.field)
        label = QLabel(self.tr("&Exact value"), self)
        label.setBuddy(self.field)
        self.unit_box = CompactBox(self, 4)
        self.unit_box.setAccessibleName(self.tr("Unit of the drawing"))
        self.unit_box.currentTextChanged.connect(self._unit_changed)
        self.back_button = self._button(self.tr("&Back"), self.back)
        self.back_button.setToolTip(self.tr("Take the last point back (Backspace)"))
        self.close_button = self._button(self.tr("C&lose outline"), self.close_outline)
        self.close_button.setToolTip(
            self.tr("Draw the line back to the first point and make the shape (Enter)")
        )
        self.cancel_button = self._button(self.tr("&Give up"), self.given_up.emit)
        self.cancel_button.setToolTip(self.tr("Leave without a new shape (Esc)"))
        row = QHBoxLayout()
        row.setSpacing(4)
        row.addWidget(label)
        row.addWidget(self.field, 1)
        row.addWidget(self.unit_box)
        for button in (self.back_button, self.close_button, self.cancel_button):
            row.addWidget(button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(row)
        layout.addWidget(self.message)
        layout.addWidget(self.sheet, 1)

    def _button(self, text: str, slot: object) -> QPushButton:
        button = QPushButton(text, self)
        button.setAutoDefault(False)
        button.setMinimumWidth(button.fontMetrics().horizontalAdvance(text) + 14)
        button.clicked.connect(lambda _checked=False: slot())  # type: ignore[operator]
        return button

    # ------------------------------------------------------------------ the drawing
    @property
    def drawing(self) -> Drawing:
        """The outline being drawn."""
        return self.sheet.drawing

    def start(self, drawing: Drawing, ground: Ground) -> None:
        """Start an outline on a clean sheet, with the keyboard in the field."""
        for widget in (self.field, self.unit_box, self.cancel_button):
            widget.setEnabled(True)
        with QSignalBlocker(self.unit_box), QSignalBlocker(self.field):
            self.unit_box.clear()
            self.unit_box.addItems(list(dict.fromkeys((*UNITS, drawing.unit))))
            self.unit_box.setCurrentText(drawing.unit)
            self.field.clear()
        self.sheet.start(drawing, ground)
        self.field.setFocus(Qt.FocusReason.OtherFocusReason)
        self._pointed()

    def back(self) -> None:
        """Take the last point back."""
        self.field.clear()
        if self.drawing.back():
            self.sheet.went_on()
            self._announce()
        self.field.setFocus(Qt.FocusReason.OtherFocusReason)

    def put(self) -> None:
        """Put the point that is typed, or the one under the pointer."""
        try:
            closed = self.drawing.put(self.field.text())
        except DrawingError as error:
            self._refuse(str(error))
            return
        self.field.clear()
        if closed:
            self._finish()
            return
        self.sheet.went_on()
        self._announce()

    def close_outline(self) -> None:
        """Close the outline by a line back to the first point."""
        try:
            self.drawing.close()
        except DrawingError as error:
            self._refuse(str(error))
            self.field.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        self._finish()

    def _finish(self) -> None:
        """Leave the shape on the sheet, with nothing to press, and tell that it is made."""
        self.sheet.target = None
        self.sheet.update()
        self._say(self.tr("Building the shape..."))
        for widget in (
            *(self.field, self.unit_box),
            *(self.back_button, self.close_button, self.cancel_button),
        ):
            widget.setEnabled(False)
        self.finished.emit(self.drawing)

    def _clicked(self) -> None:
        """Put the point that is shown: a value typed wins over the place of the mouse."""
        if self.drawing.closed:
            return
        self.field.setFocus(Qt.FocusReason.MouseFocusReason)
        points, pointer = self.drawing.points, self.drawing.pointer
        still = pointer is not None and points[-1:] == [pointer.point]
        if still and not self.field.text().strip():
            return  # the second of two quick clicks
        self.put()

    def _unit_changed(self, unit: str) -> None:
        if unit:
            self.sheet.change_unit(unit)

    # ------------------------------------------------------------------ what it says
    def _pointed(self) -> None:
        """Show where the next point would go, and what to do."""
        drawing = self.drawing
        if drawing.closed:
            return
        try:
            target = drawing.target(self.field.text())
        except DrawingError:  # still being typed; Enter says what is wrong
            target = None
        self.sheet.target = target
        self.sheet.update()
        count = len(drawing.points)
        self.back_button.setEnabled(count > 0)
        self.close_button.setEnabled(count > 2)
        self.field.setPlaceholderText("0, 0" if not count else self.tr("6   or   6, 1"))
        at_rest = target is not None and drawing.points[-1:] == [target.point]
        if target is not None and target.problem and not at_rest:
            self._say(target.problem, wrong=True)
        else:
            self._say(self._next())

    def _next(self) -> str:
        count = len(self.drawing.points)
        if self.field.text().strip():
            return self.tr("Enter puts the point. Esc clears what was typed.")
        if not count:
            return self.tr(
                "Click where the outline starts, or type the place: 0, 0\n"
                "Wheel: closer or farther. Right button: drag the sheet."
            )
        if count < 3:
            return self.tr(
                "Click the next corner. For an exact size, point the way and type the length."
            )
        return self.tr("Click the next corner. The first point, or Enter, closes the outline.")

    def _say(self, text: str, *, wrong: bool = False) -> None:
        colour = severity_colour("error", self.palette()) if wrong else None
        palette = QPalette(self.palette())
        if colour is not None:
            palette.setColor(QPalette.ColorRole.WindowText, colour)
        self.message.setPalette(palette)
        self.message.setText(f"{SEVERITY_MARKS['error']} {text}" if wrong else text)
        self.field.setAccessibleDescription(text)

    def _refuse(self, text: str) -> None:
        self._say(text, wrong=True)
        self._tell(text)

    def _announce(self) -> None:
        """Tell those who hear the screen where the last point is, or where the pointer is."""
        points, target = self.drawing.points, self.sheet.target
        if target is not None and not (points and target.point == points[-1]):
            self._tell(self.sheet.said(target))
        elif points:
            x, y = map(self.sheet.length, points[-1])
            self._tell(self.tr("{0} points, the last at ({1}; {2})").format(len(points), x, y))

    def _tell(self, text: str) -> None:
        QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(self.field, text))

    # ------------------------------------------------------------------ the keyboard
    def eventFilter(self, watched: object, event: QEvent) -> bool:  # noqa: N802
        """Take the keys that draw before the field, and before the window's shortcuts."""
        if watched is not self.field or not isinstance(event, QKeyEvent):
            return False
        draws = self._key(event, act=event.type() == QEvent.Type.KeyPress)
        if draws:
            event.accept()
        return draws

    def _key(self, event: QKeyEvent, *, act: bool) -> bool:
        """Say whether a key draws, and do what it does."""
        if event.type() == QEvent.Type.KeyRelease:
            return False
        key, typed = event.key(), bool(self.field.text().strip())
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        plain = not event.modifiers() & (
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
        )
        do = None
        if (event.matches(QKeySequence.StandardKey.Undo) and not typed) or (
            key == Qt.Key.Key_Backspace and plain and not self.field.text()
        ):
            do = self.back
        elif event.matches(QKeySequence.StandardKey.ZoomIn):
            do = lambda: self.sheet.zoom(_ZOOM)  # noqa: E731
        elif event.matches(QKeySequence.StandardKey.ZoomOut):
            do = lambda: self.sheet.zoom(1 / _ZOOM)  # noqa: E731
        elif key == Qt.Key.Key_Escape:
            do = self.field.clear if self.field.text() else self.given_up.emit
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            do = self.put if typed else self.close_outline
        elif key == Qt.Key.Key_Space and plain and not typed:
            do = self.put
        elif key in _ARROWS and plain:
            way = tuple(by * (_LEAP if shift else 1) for by in _ARROWS[Qt.Key(key)])
            do = lambda: self._arrow((way[0], way[1]), fresh=typed)  # noqa: E731
        if do is not None and act:
            do()
        return do is not None

    def _arrow(self, way: tuple[int, int], *, fresh: bool) -> None:
        self.sheet.arrow(way, fresh=fresh)
        self._announce()


def _written(value: float) -> str:
    """Write a number as the system does (``2,5``), with nothing between the thousands.

    Only for what is read on the sheet: the model file always takes a point.
    """
    locale = QLocale()
    locale.setNumberOptions(QLocale.NumberOption.OmitGroupSeparator)
    return locale.toString(value, "g", 10)


def _faint(colour: QColor, strength: float) -> QColor:
    made = QColor(colour)
    made.setAlphaF(strength)
    return made


def _apart(pixels: float, step: float, largest: str, metrics: QFontMetrics) -> int:
    """Return how many lines of the grid there are from one number to the next.

    The lines are ``pixels`` apart; the longest number has the whole part of the largest one and
    the decimals of the step. The numbers go by 1, 2 or 5 of a power of ten, as the lines do.
    """
    text = largest.partition(".")[0] + f"{step:g}".partition(".")[2]
    needed = (metrics.horizontalAdvance(f"-{text}.") + 14) / pixels
    while True:
        lines = round_step(needed * step) / step
        if abs(lines - round(lines)) < 1e-6:
            return round(lines)
        needed = lines * 1.01
