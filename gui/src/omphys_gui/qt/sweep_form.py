"""The table that edits the swept parameters of a model (``sweep.parameters``, ADR 0031).

Above, a row per parameter; below, the values of the chosen one: a list, or a range. Every
value is written with its unit, as in the file (``50 W/(m*K)``), and may be a reference to
another parameter (``$(L/10)``).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model import sweep_edit
from omphys_gui.model.document import KeyPath, ModelDocument
from omphys_gui.model.forms import SWEEP_PATH, DocumentEdit, FieldSpec
from omphys_gui.model.language import tr
from omphys_gui.model.sweep_edit import Axis, AxisForm
from omphys_gui.model.units import pointed
from omphys_gui.model.validation import Finding, worst
from omphys_gui.qt.forms import FieldEditor
from omphys_gui.qt.panels import SEVERITY_MARKS, CompactBox

_ROWS_SHOWN = 4


class SweepEditor(FieldEditor):
    """The swept parameters and their values.

    Each change is one edit of the document (:class:`DocumentEdit`), after which the editor
    shows what the model then holds.

    Parameters
    ----------
    spec : FieldSpec
        The field.
    read : Callable
        Gives the model's value at a key path.
    """

    def __init__(
        self, spec: FieldSpec, read: Callable[[KeyPath], Any], parent: QWidget | None = None
    ) -> None:
        super().__init__(spec, parent)
        self._read = read
        self._axes: tuple[Axis, ...] = ()
        self._known: Mapping[str, tuple[str, ...]] = {}
        self._findings: tuple[Finding, ...] = ()

        self.table = _table(
            self,
            self.tr("Swept parameters"),
            (self.tr("Parameter"), self.tr("Values"), self.tr("Number")),
        )
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.currentCellChanged.connect(lambda *_: self._show_axis())
        self.add_button = QPushButton(self.tr("Add"), self)
        self.menu = QMenu(self)
        self.menu.aboutToShow.connect(self._fill_menu)
        self.add_button.setMenu(self.menu)
        self.remove_button = self._button(self.tr("Remove"), self.remove_parameter)
        self.up_button = self._button("↑", lambda: self.move_parameter(-1))
        self.down_button = self._button("↓", lambda: self.move_parameter(1))
        for button, name in (
            (self.add_button, self.tr("Add a swept parameter")),
            (self.remove_button, self.tr("Remove the parameter from the sweep")),
            (self.up_button, self.tr("Move the parameter up")),
            (self.down_button, self.tr("Move the parameter down (the last varies fastest)")),
        ):
            button.setAccessibleName(name)
            button.setToolTip(name)

        self.values_label = QLabel(self)
        self.values_label.setTextFormat(Qt.TextFormat.PlainText)
        self.form_box = CompactBox(self)
        self.form_box.setAccessibleName(self.tr("How the values are written"))
        for text, form in (
            (self.tr("List of values"), AxisForm.LIST),
            (self.tr("Range, by the number of values"), AxisForm.NUMBER),
            (self.tr("Range, by the step"), AxisForm.STEP),
        ):
            self.form_box.addItem(text, form)
        self.form_box.activated.connect(self._form_chosen)

        self.items = _table(self, self.tr("Values of the parameter"), (self.tr("Value"),))
        self.items.cellChanged.connect(self._item_edited)
        self.items.currentCellChanged.connect(lambda *_: self._enable())
        self.add_value_button = self._button(self.tr("Add"), self.add_value)
        self.remove_value_button = self._button(self.tr("Remove"), self.remove_value)
        self.value_up_button = self._button("↑", lambda: self.move_value(-1))
        self.value_down_button = self._button("↓", lambda: self.move_value(1))
        for button, name in (
            (self.add_value_button, self.tr("Add a value")),
            (self.remove_value_button, self.tr("Remove the value")),
            (self.value_up_button, self.tr("Move the value up")),
            (self.value_down_button, self.tr("Move the value down")),
        ):
            button.setAccessibleName(name)
            button.setToolTip(name)

        self.ends: dict[str, QLineEdit] = {}
        self.scale_box = CompactBox(self)
        self.scale_box.setAccessibleName(self.tr("Spacing of the values"))
        self.scale_box.addItem(self.tr("equal steps"), "linear")
        self.scale_box.addItem(self.tr("equal ratios (log)"), "log")
        self.scale_box.activated.connect(
            lambda _index: self._end_edited("scale", str(self.scale_box.currentData()))
        )
        range_page = QWidget(self)
        self._range_form = QFormLayout(range_page)
        self._range_form.setContentsMargins(0, 0, 0, 0)
        for key, title in (
            ("start", self.tr("First")),
            ("stop", self.tr("Last")),
            ("count", self.tr("Number")),
        ):
            line = QLineEdit(range_page)
            line.setAccessibleName(title)
            line.editingFinished.connect(
                lambda key=key, line=line: self._end_edited(key, line.text().strip())
            )
            self.ends[key] = line
            self._range_form.addRow(title, line)
        self._range_form.addRow(self.tr("Spacing"), self.scale_box)

        self.size_label = QLabel(self)
        self.size_label.setWordWrap(True)
        self.size_label.setTextFormat(Qt.TextFormat.PlainText)
        self.size_label.setAccessibleName(self.tr("Size of the sweep"))

        list_page = QWidget(self)
        _with_buttons(
            list_page,
            self.items,
            (
                self.add_value_button,
                self.remove_value_button,
                self.value_up_button,
                self.value_down_button,
            ),
        )
        self.pages = QStackedWidget(self)
        self.pages.addWidget(list_page)
        self.pages.addWidget(range_page)
        upper = QWidget(self)
        _with_buttons(
            upper,
            self.table,
            (self.add_button, self.remove_button, self.up_button, self.down_button),
        )
        self.values_area = QWidget(self)
        lower = QVBoxLayout(self.values_area)
        lower.setContentsMargins(0, 0, 0, 0)
        heading = QHBoxLayout()
        heading.addWidget(self.values_label)
        heading.addWidget(self.form_box, 1)
        lower.addLayout(heading)
        lower.addWidget(self.pages)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(upper)
        layout.addWidget(self.values_area)
        layout.addWidget(self.size_label)
        self.set_main(self.table)
        self._refresh()

    # ------------------------------------------------------------------ what it shows
    @property
    def axis(self) -> Axis | None:
        """The chosen parameter."""
        row = self.table.currentRow()
        return self._axes[row] if 0 <= row < len(self._axes) else None

    def set_value(self, value: Any) -> None:  # noqa: D102
        super().set_value(value)
        self._axes = sweep_edit.read_axes(value)
        self._refresh()

    def show_size(self, text: str, known: Mapping[str, tuple[str, ...]]) -> None:
        """Show the size of a valid sweep and take the values its parameters have, in SI."""
        self.size_label.setText(text)
        self._known = known
        self._fill_table()

    def show_findings(self, findings: Sequence[Finding]) -> None:
        """Mark the parameters and the values the findings are about."""
        self._findings = tuple(findings)
        self._fill_table()
        self._mark_items()

    def choose(self, name: str) -> None:
        """Choose a parameter, as a click on its row."""
        row = next((i for i, axis in enumerate(self._axes) if axis.name == name), -1)
        if row >= 0:
            self.table.setCurrentCell(row, 0)

    def _refresh(self) -> None:
        self._fill_table()
        self._show_axis()

    def _fill_table(self) -> None:
        with QSignalBlocker(self.table):
            row = max(self.table.currentRow(), 0)
            self.table.setRowCount(len(self._axes))
            for number, axis in enumerate(self._axes):
                values = self._known.get(axis.name, ())
                count = len(axis.values) if axis.form is AxisForm.LIST else len(values)
                cells = (axis.name, _summary(axis), str(count or ""))
                here = self._about(axis.name)
                for column, text in enumerate(cells):
                    self.table.setItem(number, column, _cell(text, here if column == 0 else ()))
            if self._axes:
                self.table.setCurrentCell(min(row, len(self._axes) - 1), 0)

    def _show_axis(self) -> None:
        axis = self.axis
        self.values_area.setVisible(axis is not None)
        if axis is not None:
            self.values_label.setText(self.tr("Values of {0}:").format(axis.name))
            self.form_box.setCurrentIndex(self.form_box.findData(axis.form))
            if axis.form is AxisForm.LIST:
                self.pages.setCurrentIndex(0)
                with QSignalBlocker(self.items):
                    row = max(self.items.currentRow(), 0)
                    self.items.setRowCount(len(axis.values))
                    for number, text in enumerate(axis.values):
                        self.items.setItem(number, 0, QTableWidgetItem(text))
                    if axis.values:
                        self.items.setCurrentCell(min(row, len(axis.values) - 1), 0)
                self._mark_items()
            else:
                self.pages.setCurrentIndex(1)
                step = axis.form is AxisForm.STEP
                self.ends["start"].setText(axis.start)
                self.ends["stop"].setText(axis.stop)
                self.ends["count"].setText(axis.count)
                title = self.tr("Step") if step else self.tr("Number")
                self.ends["count"].setAccessibleName(title)
                label = self._range_form.labelForField(self.ends["count"])
                if isinstance(label, QLabel):
                    label.setText(title)
                self._range_form.setRowVisible(self.scale_box, not step)
                self.scale_box.setCurrentIndex(max(self.scale_box.findData(axis.scale), 0))
        self._enable()

    def _enable(self) -> None:
        axis, row = self.axis, self.table.currentRow()
        self.remove_button.setEnabled(axis is not None)
        self.up_button.setEnabled(axis is not None and row > 0)
        self.down_button.setEnabled(axis is not None and row < len(self._axes) - 1)
        count = len(axis.values) if axis is not None else 0
        value = self.items.currentRow()
        self.remove_value_button.setEnabled(count > 1 and value >= 0)
        self.value_up_button.setEnabled(0 < value < count)
        self.value_down_button.setEnabled(0 <= value < count - 1)

    def _about(self, name: str, *rest: int) -> tuple[Finding, ...]:
        path = (*SWEEP_PATH, name, *rest)
        return tuple(f for f in self._findings if f.path[: len(path)] == path)

    def _mark_items(self) -> None:
        axis = self.axis
        if axis is None or axis.form is not AxisForm.LIST:
            return
        with QSignalBlocker(self.items):  # the text is the value: the sign goes to the header
            for row in range(self.items.rowCount()):
                here = self._about(axis.name, row)
                severity = worst(here)
                sign = f"{SEVERITY_MARKS[severity]} " if severity else ""
                self.items.setVerticalHeaderItem(row, _cell(f"{sign}{row + 1}", here, mark=False))
                item = self.items.item(row, 0)
                if item is not None:
                    item.setToolTip("\n".join(f.message for f in here))

    # ------------------------------------------------------------------ edits
    def add_parameter(self, name: str) -> None:
        """Sweep a declared parameter, starting with its value."""
        self._edit(lambda document: sweep_edit.add_axis(document, name))
        self.choose(name)

    def new_parameter(self) -> None:
        """Declare a parameter, asking for its name and value, and sweep it."""
        text = self.ask_parameter()
        if text is None:
            return
        names: list[str] = []

        def run(document: ModelDocument) -> None:
            names.append(sweep_edit.declare(document, text))
            sweep_edit.add_axis(document, names[0])

        self._edit(run)
        if names:
            self.choose(names[0])

    def ask_parameter(self) -> str | None:
        """Ask for a new parameter (a dialog; tests replace it)."""
        return ask_parameter(self)

    def remove_parameter(self) -> None:
        """Take the chosen parameter out of the sweep."""
        axis = self.axis
        if axis is not None:
            self._edit(lambda document: sweep_edit.remove_axis(document, axis.name))

    def move_parameter(self, offset: int) -> None:
        """Move the chosen parameter up or down."""
        axis = self.axis
        if axis is not None:
            self._edit(lambda document: sweep_edit.move_axis(document, axis.name, offset))
            self.choose(axis.name)

    def choose_form(self, form: AxisForm) -> None:
        """Write the chosen parameter's values as a list or as a range."""
        axis = self.axis
        if axis is not None and form is not axis.form:
            known = self._known.get(axis.name, ())
            self._edit(lambda document: sweep_edit.set_form(document, axis, form, known))

    def add_value(self) -> None:
        """Add a value to the list and start editing it."""
        axis = self.axis
        if axis is None:
            return
        self._edit(lambda document: sweep_edit.add_item(document, axis.name))
        self.items.setCurrentCell(self.items.rowCount() - 1, 0)
        self.items.editItem(self.items.currentItem())

    def remove_value(self) -> None:
        """Take the chosen value out of the list."""
        axis, row = self.axis, self.items.currentRow()
        if axis is not None and row >= 0:
            self._edit(lambda document: sweep_edit.remove_item(document, axis.name, row))

    def move_value(self, offset: int) -> None:
        """Move the chosen value up or down."""
        axis, row = self.axis, self.items.currentRow()
        if axis is not None and 0 <= row + offset < len(axis.values):
            self._edit(lambda document: sweep_edit.move_item(document, axis.name, row, offset))
            self.items.setCurrentCell(row + offset, 0)

    def _form_chosen(self, index: int) -> None:
        self.choose_form(AxisForm(self.form_box.itemData(index)))

    def _item_edited(self, row: int, _column: int) -> None:
        axis, item = self.axis, self.items.item(row, 0)
        if axis is None or item is None or row >= len(axis.values):
            return
        text = pointed(item.text().strip())
        if not text or text == axis.values[row]:
            self._show_axis()  # an empty cell is not a value: the one before comes back
            return
        self._edit(lambda document: sweep_edit.set_item(document, axis.name, row, text))

    def _end_edited(self, key: str, text: str) -> None:
        axis, text = self.axis, pointed(text)
        if axis is None or axis.form is AxisForm.LIST:
            return
        if text == getattr(axis, key):
            self._show_axis()  # 1,5 typed over 1.5: the point again
            return
        if not text:
            self._show_axis()
            return
        self._edit(lambda document: sweep_edit.set_end(document, axis, key, text))

    def _edit(self, run: Callable[[ModelDocument], None]) -> None:
        self._known = {}  # of the sweep before; the next check tells them again
        self.size_label.setText("")
        self.committed.emit(DocumentEdit(run))
        self.set_value(self._read(SWEEP_PATH))

    # ------------------------------------------------------------------ parts
    def _button(self, text: str, slot: Callable[[], None]) -> QPushButton:
        button = QPushButton(text, self)
        button.clicked.connect(lambda _checked=False: slot())
        return button

    def _fill_menu(self) -> None:
        self.menu.clear()
        declared = self._read(("parameters",))
        names = declared if isinstance(declared, Mapping) else {}
        for name in sweep_edit.parameters_left(names, self._axes):
            action = self.menu.addAction(f"{name} ({names[name]})")
            action.triggered.connect(lambda _checked=False, name=name: self.add_parameter(name))
        self.menu.addSeparator()
        self.menu.addAction(self.tr("New parameter...")).triggered.connect(
            lambda _checked=False: self.new_parameter()
        )


def _summary(axis: Axis) -> str:
    """One line for a parameter's values."""
    if axis.form is AxisForm.LIST:
        return ", ".join(axis.values)
    line = tr("{0} to {1}, {2} values")
    if axis.form is AxisForm.STEP:
        line = tr("{0} to {1}, step {2}")
    return line.format(axis.start, axis.stop, axis.count) + (
        ", log" if axis.scale == "log" else ""
    )


def _cell(text: str, findings: Sequence[Finding], *, mark: bool = True) -> QTableWidgetItem:
    severity = worst(findings)
    item = QTableWidgetItem(f"{SEVERITY_MARKS[severity]} {text}" if severity and mark else text)
    item.setToolTip("\n".join(f.said for f in findings) or text)
    return item


def ask_parameter(parent: QWidget) -> str | None:
    """Ask for the name and the value of a new parameter of the model."""
    text, ok = QInputDialog.getText(
        parent,
        parent.tr("New parameter"),
        parent.tr("Name and value, as in k = 14.9 W/(m*K).\nUse it in the model as $k:"),
    )
    return text.strip() or None if ok else None


def _table(parent: QWidget, name: str, header: Sequence[str]) -> QTableWidget:
    table = QTableWidget(0, len(header), parent)
    table.setAccessibleName(name)
    table.setTabKeyNavigation(False)  # Tab leaves it; the arrows go through the cells
    table.setHorizontalHeaderLabels(list(header))
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    stretched = 1 if len(header) > 1 else 0
    for column in range(len(header)):
        table.horizontalHeader().setSectionResizeMode(
            column, QHeaderView.ResizeMode.ResizeToContents
        )
    table.horizontalHeader().setSectionResizeMode(stretched, QHeaderView.ResizeMode.Stretch)
    line = table.verticalHeader().defaultSectionSize()
    table.setFixedHeight(line * (_ROWS_SHOWN + 1) + 8)
    return table


def _with_buttons(owner: QWidget, table: QWidget, buttons: Sequence[QPushButton]) -> None:
    layout = QVBoxLayout(owner)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(table, 1)
    row = QHBoxLayout()
    row.setSpacing(2)
    for button in buttons:
        button.setMinimumWidth(
            button.fontMetrics().horizontalAdvance(button.text())
            + (36 if button.menu() is not None else 16)
        )
        row.addWidget(button)
    layout.addLayout(row)
