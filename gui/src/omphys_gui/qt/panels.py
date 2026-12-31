"""The panels of the main window: settings, problems, log and the 3D view's place."""

from __future__ import annotations

import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, cast

from PySide6.QtCore import (
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    QRect,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QGuiApplication,
    QIcon,
    QImage,
    QPainter,
    QPaintEvent,
    QPalette,
    QPixmap,
    QStandardItemModel,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QCompleter,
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
from omphys_gui.model.language import tr
from omphys_gui.model.outline import OutlineNode
from omphys_gui.model.unit_table import note
from omphys_gui.model.units import Offer, unit_in_file, unit_sign
from omphys_gui.model.validation import SEVERITY_WORDS
from omphys_gui.qt.focus import follow_reading_order
from omphys_gui.view3d.paint import DARK, LIGHT, Paint

MISSING_DOT = "\N{BLACK CIRCLE}"
"""The sign of what is still missing, where only text can be written."""

SEVERITY_MARKS: Mapping[str, str] = {
    "error": "✖",
    "missing": MISSING_DOT,
    "warning": "⚠",
    "note": "ℹ",  # noqa: RUF001
}
"""The sign of each severity, shown with its word: never colour alone (ADR 0036 §8)."""


MARK_GAP = 4
"""Between the dot of what is still missing and the words beside it, in pixels."""


def letter_points(font: QFont) -> float:
    """Return the size of a font in points, also of one whose size is in pixels."""
    points = font.pointSizeF()
    if points > 0:
        return points
    return font.pixelSize() * 72.0 / QGuiApplication.primaryScreen().logicalDotsPerInchY()


def with_file_name(text: str, name: str) -> str:
    """Return a help text that ends with what the model file calls the thing, if it is given."""
    named = tr("In the file: {0}").format(name) if name else ""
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


def draw_missing(painter: QPainter, place: QRect, colour: QColor) -> None:
    """Draw the dot of what is still missing and its word at the left of a place."""
    side = missing_side(painter.fontMetrics())
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(colour)
    painter.drawEllipse(place.left(), place.center().y() - side // 2 + 1, side, side)
    painter.setPen(colour)
    painter.drawText(
        place.adjusted(side + MARK_GAP, 0, 0, 0),
        Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
        tr(SEVERITY_WORDS["missing"]),
    )
    painter.restore()


def missing_side(metrics: QFontMetrics) -> int:
    """Return how wide the dot of what is still missing is beside such letters."""
    return max(metrics.height() * 2 // 5, 5)


def missing_width(metrics: QFontMetrics) -> int:
    """Return the room that the dot and its word take."""
    return (
        missing_side(metrics) + MARK_GAP + metrics.horizontalAdvance(tr(SEVERITY_WORDS["missing"]))
    )


def missing_icon(widget: QWidget) -> QIcon:
    """Return the dot of what is still missing as an icon, to stand before its word."""
    side, ratio = missing_side(widget.fontMetrics()), widget.devicePixelRatioF()
    picture = QPixmap(QSize(side, side) * ratio)
    picture.setDevicePixelRatio(ratio)
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(severity_colour("missing", widget.palette()) or widget.palette().text())
    painter.drawEllipse(0, 0, side, side)
    painter.end()
    return QIcon(picture)


class FieldLabel(QLabel):
    """The label of a field: a sign before it for a problem, a dot and a word for what lacks."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(title, parent)
        self._title = title
        self.severity: str | None = None
        """The severity shown, ``None`` for a field with nothing to say."""

    def show_severity(self, severity: str | None) -> None:
        """Say how the field is."""
        self.severity = severity
        sign = f"{SEVERITY_MARKS[severity]} " if severity not in (None, "missing") else ""
        self.setText(sign + self._title)
        lacks = f"{self._title}, {tr(SEVERITY_WORDS['missing'])}" if severity == "missing" else ""
        self.setAccessibleName(lacks)
        self.updateGeometry()
        self.update()

    def _more(self) -> int:
        return (
            MARK_GAP * 2 + missing_width(self.fontMetrics()) if self.severity == "missing" else 0
        )

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt's name)
        """With room for the dot and its word."""
        return super().sizeHint() + QSize(self._more(), 0)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt's name)
        """With room for the dot and its word."""
        return super().minimumSizeHint() + QSize(self._more(), 0)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt's name)
        """Draw the dot and its word after the text."""
        super().paintEvent(event)
        if self.severity == "missing":
            start = self.fontMetrics().horizontalAdvance(self.text()) + 2 * MARK_GAP
            colour = severity_colour("missing", self.palette())
            assert colour is not None
            painter = QPainter(self)
            draw_missing(painter, self.contentsRect().adjusted(start, 0, 0, 0), colour)
            painter.end()


ICON_INK, ICON_ACCENT = "#1d2a2a", "#008075"
"""The two colours the drawings of ``icons/actions`` are written in, for a light background."""


def icon_colours(palette: QPalette, *, selected: bool = False) -> tuple[str, str]:
    """Return the colours of the lines and of the accent of an icon, to be seen on the palette.

    On a row painted with the highlight both are the colour of its text.
    """
    if selected:
        text = palette.color(QPalette.ColorRole.HighlightedText).name()
        return text, text
    return ("#e8eeee", "#3fc1b0") if dark(palette) else (ICON_INK, ICON_ACCENT)


def paint_of(palette: QPalette) -> Paint:
    """Return the colours of a 3D drawing beside the lists of a palette.

    A light background is white whatever the theme makes of it, as in the pictures that are saved.
    """
    if not dark(palette):
        return LIGHT
    return replace(DARK, paper=palette.color(QPalette.ColorRole.Base).name())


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


BESIDE = " \N{MIDDLE DOT} "
"""Between a unit of the list and what says which one it is."""


def _listed(unit: str) -> str:
    said = note(unit)
    return f"{unit_sign(unit)}{BESIDE}{said}" if said else unit_sign(unit)


MORE_ROLE = Qt.ItemDataRole.UserRole + 1
"""What the entry that shows the other units has."""


def _list_units(box: QComboBox, offer: Offer, *, whole: bool) -> None:
    """Fill a list with units: the everyday ones, and the others or an entry that shows them."""
    for unit in offer.first:
        box.addItem(_listed(unit), unit)
    if offer.more and not whole:
        box.insertSeparator(box.count())
        box.addItem(box.tr("More units..."))
        box.setItemData(box.count() - 1, True, MORE_ROLE)
    for title, units in offer.more if whole else ():
        box.addItem(tr(title))
        heading = cast("QStandardItemModel", box.model()).item(box.count() - 1)
        heading.setFlags(Qt.ItemFlag.NoItemFlags)
        for unit in units:
            box.addItem(_listed(unit), unit)


class ShownUnitBox(CompactBox):
    """The unit that a result is shown in; hidden for one that has no other.

    Signals
    -------
    chosen(str)
        A unit was chosen; empty to have the one that suits the size of the values.
    """

    chosen = Signal(str)
    AUTOMATIC_ROLE = Qt.ItemDataRole.UserRole + 2

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, 5)
        self.setAccessibleName(self.tr("Unit of the values"))
        self.setToolTip(self.tr("Unit of the values shown; the files stay in SI units"))
        self._offer = Offer(())
        self._now = ""
        self.activated.connect(self._activated)
        self.setVisible(False)

    def show_units(self, offer: Offer, now: str) -> None:
        """List the units of a quantity, at the one in use."""
        self._offer, self._now = offer, now
        self._fill(whole=False)
        self.setVisible(bool(offer.units))

    def _fill(self, *, whole: bool) -> None:
        offer = self._offer
        if not whole and self._now and self._now not in offer.first:
            offer = replace(offer, first=(self._now, *offer.first))
        with QSignalBlocker(self):
            self.clear()
            if not offer.units:
                return
            _list_units(self, offer, whole=whole)
            self.insertItem(len(offer.first), self.tr("Automatic"))
            self.setItemData(len(offer.first), True, self.AUTOMATIC_ROLE)
            self.setItemData(
                len(offer.first),
                self.tr("The unit that suits the size of the values"),
                Qt.ItemDataRole.ToolTipRole,
            )
            self.setCurrentIndex(self.findData(self._now))

    def _activated(self, index: int) -> None:
        if self.itemData(index, MORE_ROLE):
            self._fill(whole=True)
            QTimer.singleShot(0, self, self.showPopup)
        elif self.itemData(index, self.AUTOMATIC_ROLE):
            self.chosen.emit("")
        elif self.itemData(index):
            self.chosen.emit(str(self.itemData(index)))


class UnitBox(CompactBox):
    """An editable list of units, wide enough for the one in it, whatever the font.

    Beyond :attr:`LONGEST` letters it stays as it is, showing the start of the text.

    It lists the everyday units, and the others after *More units...*. A name that means more than
    one unit says which one it is. Any other unit can be typed; what is typed finds those of the
    list that have it.
    """

    LONGEST = 16

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, 4)
        self.setEditable(True)
        line = self.lineEdit()
        assert line is not None
        line.textChanged.connect(self._text_changed)
        self._offer = Offer(("",))
        self._before = ""
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.activated.connect(self._activated)

    def offer(self, offer: Offer) -> None:
        """List the units of a quantity."""
        self._offer = offer
        self._fill(whole=False)
        found = QCompleter([_listed(unit) for unit in offer.units], self)
        found.setFilterMode(Qt.MatchFlag.MatchContains)
        found.setCaseSensitivity(Qt.CaseSensitivity.CaseSensitive)  # mPa is not MPa
        found.activated.connect(self._found)
        self.setCompleter(found)

    def show_all(self) -> None:
        """List every unit, under headings."""
        self._fill(whole=True)

    def _fill(self, *, whole: bool) -> None:
        shown = self.currentText()
        with QSignalBlocker(self):
            self.clear()
            _list_units(self, self._offer, whole=whole)
            self.setCurrentText(shown)

    def _activated(self, index: int) -> None:
        if self.itemData(index, MORE_ROLE):
            self.set_unit(self._before)
            self.show_all()
            QTimer.singleShot(0, self, self.showPopup)
        elif self.itemData(index):
            self.set_unit(str(self.itemData(index)))

    def _found(self, text: str) -> None:
        self.set_unit(unit_in_file(text.split(BESIDE)[0]))

    def unit(self) -> str:
        """Return the unit, as a model file writes it: ``degC`` where the box reads °C."""
        return unit_in_file(self.currentText().split(BESIDE)[0].strip())

    def set_unit(self, unit: str) -> None:
        """Show a unit of a model file."""
        self._before = unit
        self.setCurrentText(unit_sign(unit))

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
        layout.addStretch()  # keeps the text at the top where neither is shown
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
            self.title.setText(self.tr("Nothing selected"))
            self.detail.setText(
                self.tr("Choose an item of the model on the left, or add one with its buttons.")
            )
            self.fragment.setPlainText("")
            self.fragment.setVisible(False)
            self.scroll_area.setVisible(False)
            return
        self.title.setText(node.label)
        self.detail.setText(help_text or node.detail)  # the tree has the detail too
        if form is not None:
            self.scroll_area.setWidget(form)
            follow_reading_order(self)
            self.scroll_area.setVisible(True)
            self.fragment.setVisible(False)
            layout = self.layout()
            if layout is not None:
                layout.activate()  # now: a text of more lines is never painted in the old height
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
    place : str, optional
        ``path`` in words, for the list.
    """

    severity: str
    message: str
    path: KeyPath = ()
    line: int | None = None
    column: int | None = None
    detail: str = ""
    place: str = ""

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
            missing = row.severity == "missing"  # its dot is drawn
            icon = "" if missing else self.SEVERITY_ICONS.get(row.severity, "")
            item = QTreeWidgetItem(
                [
                    f"{icon} {tr(SEVERITY_WORDS.get(row.severity, row.severity))}".strip(),
                    row.place or row.where,
                    "" if row.line is None else str(row.line),
                    row.message,
                ]
            )
            if missing:
                item.setIcon(0, missing_icon(self))
            item.setToolTip(1, row.where)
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

MISSING_ROLE = Qt.ItemDataRole.UserRole + 21
"""Whether a tree shows, after the text of a node, that something is missing in it."""


def contrast(one: QColor, other: QColor) -> float:
    """Return the contrast of two colours as WCAG 2 defines it, from 1 to 21."""
    lights = []
    for colour in (one, other):
        parts = [colour.redF(), colour.greenF(), colour.blueF()]
        linear = [p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
        lights.append(0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2])
    return (max(lights) + 0.05) / (min(lights) + 0.05)


SEEN = 3.0
"""The least contrast of a drawing with its background (WCAG 2, 1.4.11)."""


def _missing_colour(palette: QPalette) -> QColor:
    return severity_colour("missing", palette) or palette.color(QPalette.ColorRole.Text)


class RowDelegate(QStyledItemDelegate):
    """Draw the icon of a selected row in a colour that is seen on what the style paints there.

    Some styles paint a selected row with the highlight of the palette, others with a light grey
    of their own, and the same style may do both; so the row is painted apart and looked at.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rows: dict[tuple[object, ...], QColor | None] = {}

    def initStyleOption(  # noqa: D102, N802
        self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> None:
        super().initStyleOption(option, index)
        if not option.state & QStyle.StateFlag.State_Selected or option.icon.isNull():
            return
        ratio = option.widget.devicePixelRatioF() if option.widget is not None else 1.0
        drawn = option.icon.pixmap(option.decorationSize, ratio, QIcon.Mode.Normal)
        colour = self.colour_on(option)
        if colour is not None:
            painter = QPainter(drawn)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            painter.fillRect(drawn.rect(), colour)
            painter.end()
        option.icon = QIcon()
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected):
            option.icon.addPixmap(drawn, mode)

    def colour_on(self, option: QStyleOptionViewItem) -> QColor | None:
        """Return the colour seen on a selected row, ``None`` for those of any other row."""
        style = option.widget.style() if option.widget is not None else QApplication.style()
        palette = option.palette
        key = (
            *(style.name(), palette.cacheKey(), palette.currentColorGroup()),
            *(option.state, option.features, option.viewItemPosition),
        )
        if key not in self._rows:
            ground = self._painted(option, style)
            chosen: QColor | None = palette.color(QPalette.ColorRole.HighlightedText)
            if chosen is not None and contrast(chosen, ground) < SEEN:
                chosen = None
                if min(contrast(QColor(c), ground) for c in icon_colours(palette)) < SEEN:
                    chosen = max(
                        (QColor("black"), QColor("white")), key=lambda c: contrast(c, ground)
                    )
            self._rows[key] = chosen
        return self._rows[key]

    @staticmethod
    def _painted(option: QStyleOptionViewItem, style: QStyle) -> QColor:
        """Return the colour that a row has under its icon."""
        row = QStyleOptionViewItem(option)
        row.rect = QRect(QPoint(0, 0), option.rect.size())
        empty = QPixmap(option.decorationSize)
        empty.fill(Qt.GlobalColor.transparent)
        row.icon = QIcon(empty)
        image = QImage(row.rect.size(), QImage.Format.Format_RGB32)
        image.fill(option.palette.color(QPalette.ColorRole.Base))
        painter = QPainter(image)
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, row, painter, option.widget)
        painter.end()
        part = QStyle.SubElement.SE_ItemViewItemDecoration
        place = style.subElementRect(part, row, option.widget)
        return image.pixelColor(place.center()) if image.rect().contains(place) else QColor()


class BesideDelegate(RowDelegate):
    """Draw a node of a tree with a second text in grey after its own, where there is room."""

    GAP = 8

    def paint(  # noqa: D102
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        super().paint(painter, option, index)
        beside, missing = index.data(BESIDE_ROLE), index.data(MISSING_ROLE)
        if not beside and not missing:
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
        shown = QStyleOptionViewItem(option)
        self.initStyleOption(shown, index)
        chosen = shown.state & QStyle.StateFlag.State_Selected
        on_row = self.colour_on(shown) if chosen else None
        colour = QColor(on_row or shown.palette.color(QPalette.ColorRole.Text))
        if missing:
            painter.save()
            painter.setClipRect(place)
            painter.setFont(option.font)
            draw_missing(painter, place, on_row or _missing_colour(option.palette))
            painter.restore()
            place = place.adjusted(missing_width(option.fontMetrics) + self.GAP, 0, 0, 0)
        if not beside or place.width() <= 0:
            return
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
        if index.data(MISSING_ROLE):
            size.setWidth(size.width() + self.GAP + missing_width(option.fontMetrics))
        return size

    @staticmethod
    def _width(option: QStyleOptionViewItem, text: object) -> int:
        return option.fontMetrics.horizontalAdvance(str(text))
