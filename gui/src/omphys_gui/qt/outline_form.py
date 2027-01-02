"""The table that edits the outline of a shape, with a drawing that follows the typing (ADR 0066).

Each row is a corner and the segment that leaves it (:mod:`omphys_gui.model.outline_edit`). The
drawing under it shows what the table says, before the 3D view is made again: the names of the
sides, the chosen segment, and what is wrong with which segment.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QPointF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QPainter, QPaintEvent, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model import outline_edit
from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.forms import DocumentEdit, FieldSpec
from omphys_gui.model.outline_edit import COLUMNS, CornerTable
from omphys_gui.model.units import pointed
from omphys_gui.model.validation import Finding, worst
from omphys_gui.qt.forms import FieldEditor
from omphys_gui.qt.panels import SEVERITY_MARKS

if TYPE_CHECKING:
    from omphys.interfaces.outlines import Outline

_ROWS_SHOWN = 6
_NAME = COLUMNS.index("name")
_LABELS_UP_TO = 30
"""Segments beyond which the drawing names only the chosen one."""


class _Cells(QStyledItemDelegate):
    """Cells that tell what is being typed, and show the name a side has without one."""

    typed = Signal(int, int, str)

    def createEditor(  # noqa: N802
        self,
        parent: QWidget,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> QWidget:
        editor = super().createEditor(parent, option, index)
        if isinstance(editor, QLineEdit):
            row, column = index.row(), index.column()
            editor.textEdited.connect(lambda text: self.typed.emit(row, column, text))
        return editor

    def initStyleOption(  # noqa: N802
        self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> None:
        super().initStyleOption(option, index)
        default = index.data(Qt.ItemDataRole.UserRole)
        if default and not index.data():
            option.text = str(default)
            option.palette.setBrush(
                QPalette.ColorRole.Text,
                option.palette.brush(QPalette.ColorRole.PlaceholderText),
            )


class OutlineDrawing(QWidget):
    """An outline drawn to scale, with the names of its sides.

    A segment at fault is dashed as well as red: never colour alone (ADR 0036 §8).
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.outline: Outline | None = None
        self.chosen = -1
        self.axis = False
        self.setMinimumHeight(180)
        self.setAccessibleName(self.tr("Drawing of the outline"))

    def show_outline(self, outline: Outline | None, chosen: int, *, axis: bool) -> None:
        """Draw an outline, with a segment chosen (from 0; -1 for none)."""
        self.outline, self.chosen, self.axis = outline, chosen, axis
        self.update()

    def lines(self) -> tuple[QPolygonF, ...]:
        """Return each segment where it is drawn, in pixels; those that cannot be read, empty."""
        segments = self.outline.segments if self.outline is not None else ()
        points = [p for segment in segments for p in segment.points]
        points = [p for p in points if math.isfinite(p[0]) and math.isfinite(p[1])]
        if not points:
            return tuple(QPolygonF() for _ in segments)
        x0, x1 = min(p[0] for p in points), max(p[0] for p in points)
        y0, y1 = min(p[1] for p in points), max(p[1] for p in points)
        if self.axis:
            x0 = min(x0, 0.0)
        margin = 2.0 * self.fontMetrics().height()
        wide = max(self.width() - 2 * margin, 1.0)
        high = max(self.height() - 2 * margin, 1.0)
        scale = min(
            wide / (x1 - x0) if x1 > x0 else math.inf, high / (y1 - y0) if y1 > y0 else math.inf
        )
        if not math.isfinite(scale):
            scale = 1.0
        left = (self.width() - scale * (x1 - x0)) / 2
        top = (self.height() - scale * (y1 - y0)) / 2
        self._origin = left - scale * x0
        return tuple(
            QPolygonF(
                [QPointF(left + scale * (x - x0), top + scale * (y1 - y)) for x, y in s.points]
            )
            for s in segments
        )

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802, D102
        lines = self.lines()
        outline = self.outline
        if outline is None or not any(line.size() for line in lines):
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colours = self.palette()
        text = colours.color(QPalette.ColorRole.WindowText)
        accent = colours.color(QPalette.ColorRole.Highlight)
        if self.axis:
            painter.setPen(QPen(text, 1, Qt.PenStyle.DashDotLine))
            painter.drawLine(QPointF(self._origin, 0), QPointF(self._origin, self.height()))
        if not outline.problem and outline.closed:
            inside = QPolygonF([point for line in lines for point in line.toList()])
            fill = accent.toRgb()
            fill.setAlpha(40)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawPolygon(inside)
            painter.setBrush(Qt.BrushStyle.NoBrush)
        fault = outline.at if outline.problem else None
        for number, line in enumerate(lines):
            if number == fault:
                pen = QPen(Qt.GlobalColor.red, 3, Qt.PenStyle.DashLine)
            elif number == self.chosen:
                pen = QPen(accent, 4)
            else:
                pen = QPen(text, 1.5)
            painter.setPen(pen)
            painter.drawPolyline(line)
        painter.setPen(QPen(text, 1))
        painter.setBrush(text)
        for line in lines:
            if line.size():
                painter.drawEllipse(line.at(0), 2.5, 2.5)
        self._write_names(painter, lines, outline)
        painter.end()

    def _write_names(
        self, painter: QPainter, lines: Sequence[QPolygonF], outline: Outline
    ) -> None:
        """Write the name of each segment beside its middle, away from the centre."""
        metrics = self.fontMetrics()
        middles = [_middle(line) for line in lines]
        seen = [m for m in middles if m is not None]
        centre = QPointF(
            sum(m.x() for m in seen) / len(seen), sum(m.y() for m in seen) / len(seen)
        )
        for number, (middle, segment) in enumerate(zip(middles, outline.segments, strict=True)):
            if middle is None or (len(lines) > _LABELS_UP_TO and number != self.chosen):
                continue
            away = middle - centre
            length = math.hypot(away.x(), away.y()) or 1.0
            wide = metrics.horizontalAdvance(segment.name)
            x = middle.x() + away.x() / length * (wide / 2 + 6) - wide / 2
            y = middle.y() + away.y() / length * metrics.height() + metrics.ascent() / 2
            x = min(max(x, 0.0), max(self.width() - wide, 0.0))
            painter.drawText(QPointF(x, y), segment.name)


def _middle(line: QPolygonF) -> QPointF | None:
    count = line.size()
    if not count:
        return None
    return (line.at(0) + line.at(1)) / 2 if count == 2 else line.at(count // 2)


class OutlineEditor(FieldEditor):
    """The corners of an outline, and their drawing.

    Each change is one edit of the document (:class:`DocumentEdit`), after which the editor
    shows what the model then holds.

    Parameters
    ----------
    spec : FieldSpec
        The field; its path is the shape's and a key that is not in the model.
    read : Callable
        Gives the model's value at a key path.
    """

    def __init__(
        self, spec: FieldSpec, read: Callable[[KeyPath], Any], parent: QWidget | None = None
    ) -> None:
        super().__init__(spec, parent)
        self._read = read
        self._shape: KeyPath = spec.path[:-1]
        self._corners: CornerTable | None = None
        self._findings: tuple[Finding, ...] = ()
        self._kind = str(read((*self._shape, "primitive")))
        space = str(read(("geometry", "space")))
        turned = self._kind == "revolve" or space == "2d_axisymmetric"
        x, y = ("r", "z") if turned else ("x", "y")
        self._turned = turned

        self.table = QTableWidget(0, len(COLUMNS), self)
        self.table.setAccessibleName(self.tr("Corners of the outline"))
        self.table.setTabKeyNavigation(False)  # Tab leaves it; the arrows go through the cells
        self.table.setHorizontalHeaderLabels([x, y, self.tr("Arc through"), self.tr("Side name")])
        for column, text in enumerate(
            (
                self.tr("Where the corner is, with a unit or a parameter: 2 cm, $w, $(w/2)"),
                self.tr("Where the corner is, with a unit or a parameter: 2 cm, $w, $(w/2)"),
                self.tr("A point of the arc to the next corner: 1 cm, 2 cm. Empty for a line."),
                self.tr("The name of the side to the next corner. Empty for side1, side2..."),
            )
        ):
            header = self.table.horizontalHeaderItem(column)
            if header is not None:
                header.setToolTip(text)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setMinimumSectionSize(40)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(  # its title is the longest
            len(COLUMNS) - 1, QHeaderView.ResizeMode.ResizeToContents
        )
        line = self.table.verticalHeader().defaultSectionSize()
        self.table.setFixedHeight(line * (_ROWS_SHOWN + 1) + 8)
        self._cells = _Cells(self.table)
        self._cells.typed.connect(self._typed)
        self._cells.closeEditor.connect(lambda *_: self._draw())
        self.table.setItemDelegate(self._cells)
        self.table.cellChanged.connect(self._cell_edited)
        self.table.currentCellChanged.connect(lambda *_: self._chosen())

        self.add_button = self._button(self.tr("Add corner"), self.add_corner)
        self.add_button.setToolTip(self.tr("Split the side that leaves the chosen corner in two"))
        self.remove_button = self._button(self.tr("Remove"), self.remove_corner)
        self.remove_button.setToolTip(self.tr("Take the chosen corner out"))
        self.close_button = self._button(self.tr("Close"), self.close_outline)
        self.close_button.setToolTip(self.tr("Add the line back to the first corner"))
        self.drawing = OutlineDrawing(self)
        self.message = QLabel(self)
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setAccessibleName(self.tr("Size or problem of the outline"))

        buttons = QHBoxLayout()
        buttons.setSpacing(2)
        for button in (self.add_button, self.remove_button, self.close_button):
            button.setMinimumWidth(button.fontMetrics().horizontalAdvance(button.text()) + 16)
            buttons.addWidget(button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        layout.addLayout(buttons)
        layout.addWidget(self.drawing)
        layout.addWidget(self.message)
        self.set_main(self.table)

    # ------------------------------------------------------------------ what it shows
    @property
    def row(self) -> int:
        """The chosen row (-1 for none)."""
        return self.table.currentRow()

    def choose(self, row: int, column: int = 0) -> None:
        """Choose a cell, as a click on it."""
        if 0 <= row < self.table.rowCount():
            self.table.setCurrentCell(row, column)

    def set_value(self, value: Any) -> None:  # noqa: D102
        super().set_value(value)
        self._corners = outline_edit.read_table(self._read(self._shape), self._parameters())
        self._fill()
        self._draw()

    def show_findings(self, findings: Sequence[Finding]) -> None:
        """Mark the rows the findings are about."""
        self._findings = tuple(findings)
        self._mark()

    def _parameters(self) -> Any:
        return self._read(("parameters",))

    def _fill(self) -> None:
        table = self._corners
        rows = table.corners if table is not None else ()
        with QSignalBlocker(self.table):
            row, column = max(self.table.currentRow(), 0), max(self.table.currentColumn(), 0)
            self.table.setRowCount(len(rows))
            for number, corner in enumerate(rows):
                leaves = table is not None and number < table.count
                for place, key in enumerate(COLUMNS):
                    item = QTableWidgetItem(getattr(corner, key))
                    if place == _NAME and leaves:
                        item.setData(Qt.ItemDataRole.UserRole, f"side{number + 1}")
                    if key in ("through", "name") and not leaves:
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    self.table.setItem(number, place, item)
            if rows:
                self.table.setCurrentCell(min(row, len(rows) - 1), column)
        self._mark()
        self._enable()

    def _mark(self) -> None:
        table = self._corners
        here: dict[int, list[Finding]] = {}
        for finding in self._findings:
            place = finding.path[len(self._shape) :]
            row = table.row_of(place) if table is not None else None
            if row is not None:
                here.setdefault(row, []).append(finding)
        for row in range(self.table.rowCount()):
            found = here.get(row, [])
            severity = worst(found)
            sign = f"{SEVERITY_MARKS[severity]} " if severity else ""
            item = QTableWidgetItem(f"{sign}{row + 1}")
            item.setToolTip("\n".join(f.said for f in found))
            self.table.setVerticalHeaderItem(row, item)

    def _enable(self) -> None:
        table, row = self._corners, self.row
        self.add_button.setEnabled(table is not None and 0 <= row < table.count)
        least = 2 if table is not None and table.segments else 3
        self.remove_button.setEnabled(row >= 0 and self.table.rowCount() > least)
        self.close_button.setVisible(table is not None and not table.closed)

    def _chosen(self) -> None:
        self._enable()
        self.drawing.chosen = self.row
        self.drawing.update()

    def _typed(self, row: int, column: int, text: str) -> None:
        if self._corners is not None and row < len(self._corners.corners):
            self._draw(self._corners.with_cell(row, COLUMNS[column], text.strip()))

    def _draw(self, table: CornerTable | None = None) -> None:
        """Draw a table: the model's, or the one being typed."""
        table = table or self._corners
        if table is None:
            self.drawing.show_outline(None, -1, axis=False)
            self.message.clear()
            return
        shape = outline_edit.as_shape(self._kind, table)
        outline = outline_edit.drawing(shape, self._parameters())
        self.drawing.show_outline(outline, self.row, axis=self._turned)
        if outline.problem:
            self.message.setText(f"✖ {outline.problem}")
        elif outline.area is not None:
            self.message.setText(self.tr("Area {0}").format(_area(outline.area)))

    # ------------------------------------------------------------------ edits
    def add_corner(self) -> None:
        """Split the segment that leaves the chosen corner in two."""
        table, row = self._corners, self.row
        if table is None:
            return
        parameters = self._parameters()
        if self._edit(
            lambda document: outline_edit.add_corner(document, self._shape, table, row, parameters)
        ):
            self.choose(row + 1)

    def remove_corner(self) -> None:
        """Take the chosen corner out."""
        table, row = self._corners, self.row
        if table is not None:
            self._edit(
                lambda document: outline_edit.remove_corner(document, self._shape, table, row)
            )

    def close_outline(self) -> None:
        """Take an open outline back to its first corner."""
        table = self._corners
        if table is not None:
            self._edit(lambda document: outline_edit.close(document, self._shape, table))

    def _cell_edited(self, row: int, column: int) -> None:
        table, item = self._corners, self.table.item(row, column)
        if table is None or item is None or row >= len(table.corners):
            return
        key, text = COLUMNS[column], item.text().strip()
        text = pointed(text) if key in ("x", "y") else text
        if text == getattr(table.corners[row], key) or (not text and key in ("x", "y")):
            self._fill()  # an empty coordinate is not one: the one before comes back
            return
        # An arc or a name makes a polygon a profile: the rest of the form is of another kind.
        reshapes = self._kind == "polygon" and key in ("through", "name")
        self._edit(
            lambda document: outline_edit.set_cell(document, self._shape, table, row, key, text),
            reshapes=reshapes,
        )

    def _edit(self, run: Callable[[ModelDocument], None], *, reshapes: bool = False) -> bool:
        done: list[bool] = []

        def attempt(document: ModelDocument) -> None:
            before = document.text
            try:
                run(document)
            except DocumentError:
                document.set_text(before)  # no half-made edit
                raise
            done.append(True)

        self.committed.emit(DocumentEdit(attempt, reshapes))
        self._kind = str(self._read((*self._shape, "primitive")))
        self.set_value(None)
        return bool(done)

    def _button(self, text: str, slot: Callable[[], None]) -> QPushButton:
        button = QPushButton(text, self)
        button.clicked.connect(lambda _checked=False: slot())
        return button


def _area(value: float) -> str:
    """Write an area in m², cm² or mm², whichever gives a number easy to read."""
    for unit, size in (("m²", 1.0), ("cm²", 1e-4)):
        if value >= size:
            return f"{value / size:.4g} {unit}"
    return f"{value / 1e-6:.4g} mm²"
