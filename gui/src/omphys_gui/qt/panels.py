"""The panels of the main window: settings, problems, log and the 3D view's place."""

from __future__ import annotations

import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import (
    QCoreApplication,
    QModelIndex,
    QPersistentModelIndex,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPainter, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QLabel,
    QPlainTextEdit,
    QScrollArea,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionComboBox,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)
from ruamel.yaml import YAML

from omphys_gui.model.document import KeyPath
from omphys_gui.model.outline import OutlineNode
from omphys_gui.qt.focus import follow_reading_order

SEVERITY_MARKS: Mapping[str, str] = {
    "error": "✖",
    "missing": "○",
    "warning": "⚠",
    "note": "ℹ",  # noqa: RUF001
}
"""The sign of each severity, shown with its word: never colour alone (ADR 0036 §8)."""


def letter_points(font: QFont) -> float:
    """Return the size of a font in points, also of one whose size is in pixels."""
    points = font.pointSizeF()
    if points > 0:
        return points
    return font.pixelSize() * 72.0 / QGuiApplication.primaryScreen().logicalDotsPerInchY()


def with_file_name(text: str, name: str) -> str:
    """Return a help text that ends with what the model file calls the thing, if it is given."""
    named = QCoreApplication.translate("FileName", "In the file: {0}").format(name) if name else ""
    return "\n".join(filter(None, (text, named)))


def monospace() -> QFont:
    """Return the system's fixed-width font, at the system's size (ADR 0036 §8)."""
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    font.setPointSizeF(letter_points(QApplication.font()))  # Windows gives another
    return font


def dark(palette: QPalette) -> bool:
    """Whether lists and texts have a dark background."""
    return palette.color(QPalette.ColorRole.Base).lightness() < 128


def severity_colour(severity: str, palette: QPalette) -> QColor | None:
    """Return the colour of a problem's text, to be read on the palette's background.

    ``None`` is the colour of any other text (a note). Beside it there is always a sign.
    """
    colours = {"error": ("#b00020", "#ff8a80"), "warning": ("#8a5a00", "#ffb74d")}
    colours["missing"] = colours["warning"]
    if severity not in colours:
        return None
    return QColor(colours[severity][dark(palette)])


ICON_INK, ICON_ACCENT = "#1d2a2a", "#008075"
"""The two colours the drawings of ``icons/actions`` are written in, for a light background."""


def icon_colours(palette: QPalette, *, selected: bool = False) -> tuple[str, str]:
    """Return the colours of the lines and of the accent of an icon, to be seen on the palette.

    On a selected row both are the colour of its text.
    """
    if selected:
        text = palette.color(QPalette.ColorRole.HighlightedText).name()
        return text, text
    return ("#e8eeee", "#3fc1b0") if dark(palette) else (ICON_INK, ICON_ACCENT)


class CompactBox(QComboBox):
    """A list that does not ask for the width of its longest entry; opened, it shows them whole.

    Parameters
    ----------
    parent : QWidget
        The owner.
    letters : int, optional
        The width it asks for, in characters.
    """

    def __init__(self, parent: QWidget | None = None, letters: int = 6) -> None:
        super().__init__(parent)
        self.setMinimumContentsLength(letters)
        self.setSizeAdjustPolicy(self.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)

    def showPopup(self) -> None:  # noqa: N802 (Qt's name)
        """Open the list, as wide as its longest entry."""
        bar = self.view().verticalScrollBar().sizeHint().width()
        self.view().setMinimumWidth(self.view().sizeHintForColumn(0) + bar)
        super().showPopup()


class UnitBox(CompactBox):
    """An editable list of units, wide enough for the one in it, whatever the font.

    Beyond :attr:`LONGEST` letters it stays as it is, showing the start of the text.
    """

    LONGEST = 16

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, 4)
        self.setEditable(True)
        line = self.lineEdit()
        assert line is not None
        line.textChanged.connect(self._text_changed)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt's name)
        """Return the smallest size, which shows the whole unit."""
        return self._wide_enough(super().minimumSizeHint())

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt's name)
        """Return the size it asks for."""
        return self._wide_enough(super().sizeHint())

    def _wide_enough(self, size: QSize) -> QSize:
        metrics = self.fontMetrics()
        unit = self.currentText()
        width = min(metrics.horizontalAdvance(unit), metrics.averageCharWidth() * self.LONGEST)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        style = self.style()
        field = style.subControlRect(
            QStyle.ComplexControl.CC_ComboBox,
            option,
            QStyle.SubControl.SC_ComboBoxEditField,
            self,
        )
        around = option.rect.width() - field.width()  # the frame and the arrow
        inside = metrics.averageCharWidth()  # the margins of the text and its cursor
        return size.expandedTo(QSize(width + inside + around, 0))

    def _text_changed(self, _text: str) -> None:
        self.updateGeometry()
        line = self.lineEdit()
        if line is not None and not line.hasFocus():
            line.setCursorPosition(0)


class SettingsPanel(QWidget):
    """What the selected node of the tree holds: its form, generated from the schema.

    Until the schema is loaded (a few seconds at start, in a worker) or for a node without
    a form, the node's YAML is shown, read only.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.title = QLabel(self)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        font = self.title.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.2)
        self.title.setFont(font)
        self.detail = QLabel(self)
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setWordWrap(True)
        self.fragment = QPlainTextEdit(self)
        self.fragment.setReadOnly(True)
        self.fragment.setTabChangesFocus(True)
        self.fragment.setFont(monospace())
        self.fragment.setAccessibleName(self.tr("Settings of the selected node (YAML)"))
        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # its fields take the keyboard
        self.scroll_area.setVisible(False)
        self.form: QWidget | None = None
        self.builder: QWidget | None = None
        layout = QVBoxLayout(self)
        layout.addWidget(self.title)
        layout.addWidget(self.detail)
        layout.addWidget(self.fragment, 1)
        layout.addWidget(self.scroll_area, 1)
        self.setAccessibleName(self.tr("Settings"))

    def add_builder(self, builder: QWidget) -> None:
        """Put the panel that builds the geometry above the form, hidden until it is needed."""
        self.builder = builder
        builder.setVisible(False)
        layout = self.layout()
        assert isinstance(layout, QVBoxLayout)
        layout.insertWidget(1, builder)

    def keep_in_sight(self, widget: QWidget) -> None:
        """Give a field of a form just built the keyboard, scrolling to it."""
        widget.setFocus(Qt.FocusReason.OtherFocusReason)
        self.scroll_area.ensureWidgetVisible(widget)

    def show_node(
        self,
        node: OutlineNode | None,
        value: Any,
        form: QWidget | None = None,
        help_text: str = "",
    ) -> None:
        """Show a node of the tree: its form when there is one, else its value as YAML."""
        old = self.scroll_area.takeWidget()
        if old is not None:
            old.hide()
            old.deleteLater()  # not now: one of its editors may be emitting
        self.form = form
        if node is None:
            self.title.setText(self.tr("No selection"))
            self.detail.setText("")
            self.fragment.setPlainText("")
            self.fragment.setVisible(True)
            self.scroll_area.setVisible(False)
            return
        self.title.setText(node.label)
        self.detail.setText(" - ".join(text for text in (node.detail, help_text) if text))
        if form is not None:
            self.scroll_area.setWidget(form)
            follow_reading_order(self)
            self.scroll_area.setVisible(True)
            self.fragment.setVisible(False)
            return
        if node.path == ():
            value = _scalars(value)
        self.fragment.setPlainText(yaml_fragment(value))
        self.fragment.setVisible(True)
        self.scroll_area.setVisible(False)


def yaml_fragment(value: Any) -> str:
    """Write a value as YAML (block style, comments kept), for display."""
    if value is None:
        return ""
    if not isinstance(value, Mapping | Sequence) or isinstance(value, str):
        return str(value)
    yaml = YAML(typ="rt")
    yaml.width = 4096
    yaml.indent(mapping=2, sequence=4, offset=2)
    stream = io.StringIO()
    yaml.dump(value, stream)
    return stream.getvalue()


def _scalars(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        return {}
    return {
        str(key): item
        for key, item in value.items()
        if not isinstance(item, Mapping | Sequence) or isinstance(item, str)
    }


@dataclass(frozen=True, slots=True)
class ProblemRow:
    """One line of the problems panel.

    Parameters
    ----------
    severity : str
        ``error``, ``missing``, ``warning`` or ``note``.
    message : str
        What is wrong.
    path : KeyPath, optional
        Where in the model (empty for the model as a whole).
    line : int or None, optional
        1-based line of the text.
    column : int or None, optional
        1-based column, when known.
    detail : str, optional
        What the check said, where ``message`` says it otherwise.
    """

    severity: str
    message: str
    path: KeyPath = ()
    line: int | None = None
    column: int | None = None
    detail: str = ""

    @property
    def where(self) -> str:
        """The key path as a dotted text, e.g. ``physics.heat.boundary_conditions[0]``."""
        text = ""
        for key in self.path:
            text += f"[{key}]" if isinstance(key, int) else (f".{key}" if text else str(key))
        return text


class ProblemsPanel(QTreeWidget):
    """The problems of the model: severity (icon and text, never colour alone), place, message.

    Signals
    -------
    activated_problem(ProblemRow)
        A problem was double-clicked or chosen with Enter: go to its place.
    """

    activated_problem = Signal(object)

    SEVERITY_ICONS: Mapping[str, str] = SEVERITY_MARKS

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setColumnCount(4)
        self.setHeaderLabels(
            [self.tr("Severity"), self.tr("Where"), self.tr("Line"), self.tr("Message")]
        )
        self.setRootIsDecorated(False)
        self.setAlternatingRowColors(True)
        self.setAccessibleName(self.tr("Problems"))
        self._rows: list[ProblemRow] = []
        self.itemActivated.connect(self._activated)

    @property
    def rows(self) -> tuple[ProblemRow, ...]:
        """The problems shown, in order."""
        return tuple(self._rows)

    def show_problems(self, rows: Sequence[ProblemRow]) -> None:
        """Replace the problems shown."""
        self.clear()
        self._rows = list(rows)
        for row in self._rows:
            icon = self.SEVERITY_ICONS.get(row.severity, "")
            item = QTreeWidgetItem(
                [
                    f"{icon} {row.severity}".strip(),
                    row.where,
                    "" if row.line is None else str(row.line),
                    row.message,
                ]
            )
            item.setToolTip(3, "\n".join(filter(None, (row.message, row.detail))))
            self.addTopLevelItem(item)
        for column in range(3):
            self.resizeColumnToContents(column)

    def _activated(self, item: QTreeWidgetItem, _column: int) -> None:
        index = self.indexOfTopLevelItem(item)
        if 0 <= index < len(self._rows):
            self.activated_problem.emit(self._rows[index])


class LogPanel(QPlainTextEdit):
    """Messages of the GUI and, from PR 10, the engine's output."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setTabChangesFocus(True)
        self.setFont(monospace())
        self.setMaximumBlockCount(20_000)
        self.setAccessibleName(self.tr("Log"))

    def write(self, line: str) -> None:
        """Add a line at the end."""
        self.appendPlainText(line)


BESIDE_ROLE = Qt.ItemDataRole.UserRole + 20
"""What a tree shows in grey after the text of a node."""


class BesideDelegate(QStyledItemDelegate):
    """Draw a node of a tree with a second text in grey after its own, where there is room."""

    GAP = 8

    def paint(  # noqa: D102
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        super().paint(painter, option, index)
        beside = index.data(BESIDE_ROLE)
        if not beside:
            return
        margin = option.widget.style().pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin) + 1
        icon = (
            0
            if index.data(Qt.ItemDataRole.DecorationRole) is None
            else (option.decorationSize.width() + 2 * margin)
        )
        start = margin + icon + self._width(option, index.data()) + self.GAP
        place = option.rect.adjusted(start, 0, -margin, 0)
        if place.width() <= 0:
            return
        chosen = bool(option.state & QStyle.StateFlag.State_Selected)
        role = QPalette.ColorRole.HighlightedText if chosen else QPalette.ColorRole.Text
        colour = option.palette.color(role)
        colour.setAlphaF(0.65)
        text = option.fontMetrics.elidedText(beside, Qt.TextElideMode.ElideRight, place.width())
        painter.save()
        painter.setPen(colour)
        painter.setFont(option.font)
        painter.drawText(place, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        painter.restore()

    def sizeHint(  # noqa: D102, N802
        self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> QSize:
        size = super().sizeHint(option, index)
        if beside := index.data(BESIDE_ROLE):
            size.setWidth(size.width() + self.GAP + self._width(option, beside))
        return size

    @staticmethod
    def _width(option: QStyleOptionViewItem, text: object) -> int:
        return option.fontMetrics.horizontalAdvance(str(text))
