"""The table of values of a field: typed, pasted from a spreadsheet or read from a file."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QKeyEvent, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.forms import FieldSpec
from omphys_gui.model.units import (
    convert,
    fits,
    is_difference,
    offered,
    pointed,
    starting_unit,
    unit_sign,
)
from omphys_gui.model.value_table import (
    VALUE,
    Pasted,
    TableError,
    ValueTable,
    Variable,
    is_number,
    problem_of,
    read_file,
    read_table,
    read_text,
    write_table,
)
from omphys_gui.qt.panels import CompactBox, UnitBox

_ROWS_SHOWN = 8
"""Rows beyond which the table scrolls."""

Cells = tuple[tuple[str, str], ...]


class ValuesTable(QWidget):
    """The rows of a table of the model, with what it is against and a unit for each column.

    What is not a table yet stays here, with a line that says what is missing: the model has the
    last one that was whole.

    Parameters
    ----------
    spec : FieldSpec
        The field.
    variables : sequence of Variable
        What the table can be against.

    Signals
    -------
    committed(object)
        The value of the model for the rows shown.
    """

    committed = Signal(object)

    def __init__(
        self, spec: FieldSpec, variables: Sequence[Variable], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._spec = spec
        self._variables = {each.key: each for each in variables}
        self._value: Any = None
        self._rows: Cells = ()
        self.pending = False
        """Whether what is shown is not in the model."""
        self.ask_file: Callable[[], Path | None] = self._ask_file
        """Asks which file to read (tests replace it)."""
        self.variable = CompactBox(self)
        self.variable.setAccessibleName(self.tr("{0}: against").format(spec.title))
        for each in variables:
            self.variable.addItem(each.title, each.key)
        self.units = (UnitBox(self), UnitBox(self))
        self.title = QLabel(spec.title, self)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.units[1].setAccessibleName(self.tr("{0}: unit").format(spec.title))
        self.units[1].offer(offered(spec.unit))
        self.units[1].set_unit(starting_unit(spec.key, spec.unit))
        self.table = QTableWidget(0, 2, self)
        self.table.setAccessibleName(self.tr("{0}: table").format(spec.title))
        self.table.setTabKeyNavigation(False)  # Tab goes on in the form; the arrows, to the cells
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setVisible(False)  # the boxes over it say what each is
        self.table.installEventFilter(self)
        self.paste_button = QPushButton(self.tr("&Paste"), self)
        self.paste_button.setToolTip(
            self.tr(
                "Put in the table two columns copied from a spreadsheet, with or without a line "
                "of names and units above them (Ctrl+V in the table)"
            )
        )
        self.file_button = QPushButton(self.tr("&Read file..."), self)
        self.file_button.setToolTip(self.tr("Put in the table two columns of a CSV or text file"))
        self.message = QLabel(self)
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setVisible(False)
        head = QGridLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.addWidget(self.variable, 0, 0)
        head.addWidget(self.title, 0, 1)
        head.addWidget(self.units[0], 1, 0)
        head.addWidget(self.units[1], 1, 1)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.addWidget(self.paste_button)
        buttons.addWidget(self.file_button)
        buttons.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(head)
        layout.addWidget(self.table)
        layout.addLayout(buttons)
        layout.addWidget(self.message)
        self._before = self._offer_units()
        self._fill(())
        self.variable.activated.connect(lambda _index: self._variable_changed())
        for place, box in enumerate(self.units):
            box.currentTextChanged.connect(lambda _text, place=place: self._unit_changed(place))
        self.table.itemChanged.connect(self._typed)
        self.paste_button.clicked.connect(lambda _checked=False: self.paste())
        self.file_button.clicked.connect(lambda _checked=False: self.read_file())

    # ------------------------------------------------------------------ what it shows
    @property
    def rows(self) -> Cells:
        """The rows shown, without those that are empty."""
        return self._rows

    def set_value(self, value: Any) -> bool:
        """Show a table of the model; return whether it is one that fits here."""
        if value is not None and value == self._value:
            return True  # what is being written stays, and what was said of it
        found = read_table(value)
        if found is None:
            return False
        if found.variable not in self._variables:  # the check of the model says what is wrong
            self._variables[found.variable] = Variable(found.variable, found.variable, "")
            self.variable.addItem(found.variable, found.variable)
        self._value, self.pending = value, False
        with QSignalBlocker(self.variable):
            self.variable.setCurrentIndex(self.variable.findData(found.variable))
        self._offer_units()
        for place, unit in enumerate((found.unit, found.value_unit)):
            if unit is not None:
                self._set_unit(place, unit)
        self._before = self._unit_texts()
        self._fill(found.rows)
        self._say("")
        return True

    def forget(self) -> None:
        """Leave what is being written: the next value is shown whatever it is."""
        self._value, self.pending = None, False

    def start(self, value: Any, unit: str = "") -> None:
        """Start a table in the place of another form of the value."""
        self._value, self.pending = value, True
        if unit and fits(unit, self._spec.unit):
            self._set_unit(1, unit)
        self._before = self._unit_texts()
        self._fill(())
        self._say("")

    def _columns(self) -> tuple[Variable, Variable]:
        first = self._variables[str(self.variable.currentData())]
        return first, Variable(VALUE, self._spec.title, self._spec.unit)

    def _offer_units(self) -> tuple[str, str]:
        """Offer the units of what the table is against."""
        first = self._columns()[0]
        box = self.units[0]
        box.setAccessibleName(self.tr("{0}: unit").format(first.title))
        with QSignalBlocker(box):
            box.offer(offered(first.unit))
        self._set_unit(0, starting_unit(first.key, first.unit))
        self._name_columns()
        return self._unit_texts()

    def _name_columns(self) -> None:
        first, second = self._columns()
        self.table.setHorizontalHeaderLabels([first.title, second.title])

    def _set_unit(self, place: int, unit: str) -> None:
        with QSignalBlocker(self.units[place]):
            self.units[place].set_unit(unit)

    def _unit_texts(self) -> tuple[str, str]:
        return self.units[0].unit(), self.units[1].unit()

    def _fill(self, rows: Cells) -> None:
        """Show rows, and an empty one after them to go on writing."""
        self._rows = tuple(rows)
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(rows) + 1)
            for number, row in enumerate((*rows, ("", ""))):
                for column, text in enumerate(row):
                    item = self.table.item(number, column)
                    if item is None:
                        item = QTableWidgetItem()
                        item.setTextAlignment(
                            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                        )
                        self.table.setItem(number, column, item)
                    item.setText(text)
        shown = min(max(len(rows) + 1, 3), _ROWS_SHOWN)
        line = self.table.verticalHeader().defaultSectionSize()
        self.table.setFixedHeight(line * shown + 2 * self.table.frameWidth())

    def _say(self, text: str, mark: str = "") -> None:
        self.message.setText(mark + text if text else "")
        self.message.setVisible(bool(text))
        self.table.setAccessibleDescription(text)

    # ------------------------------------------------------------------ edits
    def _typed(self, item: QTableWidgetItem) -> None:
        """Take a cell that was written; a row with both cells empty goes away."""
        cells = [
            tuple(self._cell(row, column) for column in (0, 1))
            for row in range(self.table.rowCount())
        ]
        rows = tuple((a, b) for a, b in cells if a or b)
        last = item.row() == self.table.rowCount() - 1
        if last or len(rows) != len(self._rows) or rows != tuple(cells[:-1]):
            where = (self.table.currentRow(), self.table.currentColumn())
            self._fill(rows)
            self.table.setCurrentCell(min(where[0], self.table.rowCount() - 1), where[1])
        else:
            with QSignalBlocker(self.table):
                item.setText(self._cell(item.row(), item.column()))
        self._take(rows)

    def _cell(self, row: int, column: int) -> str:
        item = self.table.item(row, column)
        return pointed(item.text().strip()) if item is not None else ""

    def _take(self, rows: Cells, note: str = "") -> None:
        """Write the rows in the model if they are a whole table; else say what is missing."""
        self._rows = tuple(rows)
        problem = problem_of(rows) if rows else self.tr("A table needs two rows or more.")
        units = self._unit_texts()
        for unit, column in zip(units, self._columns(), strict=True):
            if not problem and column.unit and not fits(unit, column.unit):
                problem = self.tr("{0} is not a unit of {1}.").format(unit or "?", column.title)
        if problem:
            self.pending = True
            self._say(problem, "✖ ")
            return
        self.pending = False
        self._say(note)
        table = ValueTable(self._columns()[0].key, units[0], units[1], tuple(rows))
        value = write_table(table, self._value)
        if value != self._value:
            self._value = value
            self.committed.emit(value)

    def _variable_changed(self) -> None:
        """Keep the numbers: they are of something else now, in its own unit."""
        self._before = self._offer_units()
        if self._rows:
            self._take(self._rows)

    def _unit_changed(self, place: int) -> None:
        """Convert the column to another unit, as a field does with its number."""
        before, now = self._before[place], self.units[place].unit()
        column = self._columns()[place]
        if now == before or not fits(now, column.unit):
            return  # being typed
        self._before = (now, self._before[1]) if place == 0 else (self._before[0], now)
        difference = column.unit == "K" and is_difference(self._spec.key if place else column.key)
        rows = [list(row) for row in self._rows]
        for row in rows:
            if is_number(row[place]):
                row[place] = convert(row[place], before, now, difference=difference) or row[place]
        if rows:
            self._fill(tuple((a, b) for a, b in rows))
            self._take(self._rows)

    # ------------------------------------------------------------------ from a text
    def paste(self) -> bool:
        """Put in the table what the clipboard has; return whether it was read."""
        text = QApplication.clipboard().text()
        return self._read(lambda: read_text(text, *self._columns()))

    def read_file(self) -> bool:
        """Put in the table what a file has, asking which; return whether it was read."""
        path = self.ask_file()
        return path is not None and self._read(lambda: read_file(path, *self._columns()))

    def _ask_file(self) -> Path | None:
        name, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Read a table"),
            "",
            self.tr("Tables in text (*.csv *.txt *.tsv *.dat);;All files (*)"),
        )
        return Path(name) if name else None

    def _read(self, read: Callable[[], Pasted]) -> bool:
        """Take the rows of a text in the place of those shown, which stay if it is refused."""
        try:
            found = read()
        except TableError as problem:
            self._say(str(problem), "✖ ")
            return False
        for place, unit in enumerate(found.units):
            if unit is not None:
                self._set_unit(place, unit)
        self._before = self._unit_texts()
        self._fill(found.rows)
        said = self.tr("{0} rows read.").format(len(found.rows))
        unsaid = [
            self.tr("{0} in {1}").format(column.title, unit_sign(unit))
            for column, unit, given in zip(self._columns(), self._before, found.units, strict=True)
            if given is None and column.unit
        ]
        if unsaid:
            said += " " + self.tr(
                "They do not say their units, so they were taken as above: {0}. If they are in "
                "others, choose them and read the rows again."
            ).format(", ".join(unsaid))
        self._take(found.rows, said)
        return True

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt's name)
        """Paste two columns in the table, and empty the cells selected."""
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            if event.matches(QKeySequence.StandardKey.Paste):
                self._paste_here()
                return True
            if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                self._empty()
                return True
        return super().eventFilter(watched, event)

    def _paste_here(self) -> None:
        """Paste a table; or one number, in the cell where the keyboard is."""
        text = QApplication.clipboard().text().strip()
        item = self.table.currentItem()
        if item is not None and text and not any(c in text for c in "\t\n;"):
            item.setText(text)
        else:
            self.paste()

    def _empty(self) -> None:
        items = self.table.selectedItems()
        if not items:
            return
        with QSignalBlocker(self.table):
            for item in items[1:]:
                item.setText("")
        if items[0].text():
            items[0].setText("")
        else:
            self._typed(items[0])
