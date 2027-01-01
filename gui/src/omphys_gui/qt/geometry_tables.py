"""The tables of the form of the geometry: the sides of a primitive and the interfaces.

Each row has its lists, open to a click or to the keyboard, and a button that takes it out
(:mod:`omphys_gui.model.geometry_tables` reads and writes them).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import partial
from typing import Any

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model import geometry_tables
from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.forms import DocumentEdit, FieldSpec, known_names
from omphys_gui.model.geometry import source_kind
from omphys_gui.model.geometry_tables import (
    BOUNDARIES,
    InterfaceRow,
    SideRow,
    free_pair,
    free_side,
    read_interfaces,
    read_sides,
    say_side,
    sides_of,
)
from omphys_gui.model.validation import Finding, worst
from omphys_gui.qt.focus import follow_reading_order
from omphys_gui.qt.forms import FieldEditor
from omphys_gui.qt.panels import SEVERITY_MARKS, CompactBox

_ROWS_SHOWN = 8
"""Rows beyond which the table scrolls."""


class RowsEditor(FieldEditor):
    """A table with lists in its cells, a button in each row and one that adds a row.

    Each change is one edit of the document (:class:`DocumentEdit`), after which the table shows
    what the model then holds.

    Parameters
    ----------
    spec : FieldSpec
        The field.
    read : Callable
        Gives the model's value at a key path.
    """

    def __init__(
        self,
        spec: FieldSpec,
        read: Callable[[KeyPath], Any],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(spec, parent)
        self._read = read
        self._findings: tuple[Finding, ...] = ()
        self._changes: tuple[KeyPath, ...] = (BOUNDARIES,)
        self._rows: tuple[Any, ...] = ()
        self.table = QTableWidget(self)
        self.table.setAccessibleName(spec.title)
        self.table.setTabKeyNavigation(False)  # Tab goes on to the lists; the arrows, to the cells
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sample = CompactBox()
        self._line = max(
            self.table.verticalHeader().defaultSectionSize(), sample.sizeHint().height()
        )
        self.table.verticalHeader().setDefaultSectionSize(self._line)
        self.add_button = QPushButton(self)
        self.add_button.clicked.connect(lambda _checked=False: self.add_row())
        self.message = QLabel(self)
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        layout.addWidget(self.add_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.message)
        self.set_main(self.table)

    def _name_columns(self, *names: str) -> None:
        """Make the columns, and the narrow one of the buttons after them."""
        self.table.setColumnCount(len(names) + 1)
        self.table.setHorizontalHeaderLabels([*names, ""])
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(24)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(len(names), QHeaderView.ResizeMode.Fixed)
        header.resizeSection(len(names), self._line)
        header.setHighlightSections(False)

    # ------------------------------------------------------------------ what it shows
    @property
    def rows(self) -> tuple[Any, ...]:
        """The rows shown."""
        return self._rows

    def box(self, row: int, column: int) -> CompactBox:
        """Return the list in a cell."""
        box = self.table.cellWidget(row, column)
        assert isinstance(box, CompactBox)
        return box

    def set_value(self, value: Any) -> None:
        """Show what the model holds now."""
        super().set_value(value)
        self._show()

    def show_findings(self, findings: Sequence[Finding]) -> None:
        """Mark the rows the findings are about; the lists may have changed with the form."""
        self._findings = tuple(findings)
        self._show()

    def _show(self) -> None:
        rows = self._model_rows()
        count = len(rows)
        changed = self.table.rowCount() != count
        self._rows = rows
        self.table.setRowCount(count)
        for number, row in enumerate(rows):
            self._show_row(number, row)
            self._mark(number, row)
        self.table.setVisible(count > 0)
        shown = min(count, _ROWS_SHOWN)
        head = max(self.table.horizontalHeader().sizeHint().height(), 1)
        self.table.setFixedHeight(self._line * shown + head + 2 * self.table.frameWidth())
        refusal = self._cannot_add()
        self.add_button.setEnabled(not refusal)
        self.message.setText(refusal)
        self.message.setVisible(bool(refusal) and not count)
        self.add_button.setToolTip(refusal)
        self.set_main(self.table if count else self.add_button)
        if changed:
            follow_reading_order(self)

    def _mark(self, number: int, row: Any) -> None:
        path = row.path
        here = [f for f in self._findings if f.path[: len(path)] == path]
        severity = worst(here)
        sign = f"{SEVERITY_MARKS[severity]} " if severity else ""
        item = QTableWidgetItem(f"{sign}{number + 1}")
        item.setToolTip("\n".join(f.said for f in here))
        self.table.setVerticalHeaderItem(number, item)

    def _list(
        self,
        cell: tuple[int, int],
        name: str,
        choices: Sequence[tuple[str, str]],
        now: str,
        chosen: Callable[[int, str], None],
        *,
        typed: bool = False,
    ) -> None:
        """Show a list in a cell, each choice with what the file calls it."""
        box = self.table.cellWidget(*cell)
        if not isinstance(box, CompactBox):
            box = CompactBox(self.table, 4)
            box.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # not by the wheel
            box.installEventFilter(self)
            if typed:
                box.setEditable(True)
                box.setInsertPolicy(CompactBox.InsertPolicy.NoInsert)
                # With one, "hot" would become the "hot_face" of the list.
                box.setCompleter(None)  # type: ignore[arg-type]
                line = box.lineEdit()
                assert line is not None
                line.editingFinished.connect(partial(self._typed, box, cell[0], chosen))
            box.activated.connect(partial(self._chosen, box, cell[0], chosen))
            self.table.setCellWidget(*cell, box)
        choices = [*choices, *([(now, now)] if now not in dict(choices) else [])]
        there = [(str(box.itemData(i)), box.itemText(i)) for i in range(box.count())]
        with QSignalBlocker(box):
            if there != choices:
                text = box.currentText()
                box.clear()
                for data, words in choices:
                    box.addItem(words, data)
                if typed:
                    box.setEditText(text)
            line = box.lineEdit()
            if line is None:
                box.setCurrentIndex(box.findData(now))
            elif not (line.hasFocus() and line.isModified()):  # what is being typed stays
                box.setCurrentIndex(box.findData(now))
                box.setEditText(now)
                line.setCursorPosition(0)  # a long text shows from its start
        box.setAccessibleName(name)

    def _remover(self, number: int, name: str) -> None:
        """Show the button that takes a row out."""
        column = self.table.columnCount() - 1
        button = self.table.cellWidget(number, column)
        if not isinstance(button, QToolButton):
            button = QToolButton(self.table)
            button.setText("✕")
            button.setAutoRaise(True)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.clicked.connect(lambda _checked=False: self.remove_row(number))
            self.table.setCellWidget(number, column, button)
        button.setAccessibleName(name)
        button.setToolTip(name)

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 (Qt's name)
        """Leave the wheel to the form: over a closed list it would change the model."""
        if event.type() == event.Type.Wheel and isinstance(watched, CompactBox):
            event.ignore()
            return True
        return super().eventFilter(watched, event)

    # ------------------------------------------------------------------ edits
    def add_row(self) -> None:
        """Add a row and leave the keyboard on its name."""
        added: list[int] = []
        self._edit(lambda document: added.append(self._add(document)))
        if added and added[0] < self.table.rowCount():
            box = self.box(added[0], 0)
            box.setFocus(Qt.FocusReason.OtherFocusReason)
            line = box.lineEdit()
            if line is not None:
                line.selectAll()

    def remove_row(self, number: int) -> None:
        """Take a row out; the keyboard goes to the next one, or to the button that adds."""
        row = self._rows[number]
        self._edit(lambda document: self._remove(document, row))
        left = self.table.rowCount()
        place = min(number, left - 1)
        after = self.table.cellWidget(place, self.table.columnCount() - 1) if left else None
        (after or self.add_button).setFocus(Qt.FocusReason.OtherFocusReason)

    def _chosen(
        self, box: CompactBox, row: int, chosen: Callable[[int, str], None], index: int
    ) -> None:
        chosen(row, str(box.itemData(index)))

    def _typed(self, box: CompactBox, row: int, chosen: Callable[[int, str], None]) -> None:
        line = box.lineEdit()
        if isinstance(line, QLineEdit):
            line.setModified(False)
            chosen(row, line.text().strip())

    def _rename(self, number: int, name: str) -> None:
        if number >= len(self._rows) or name == self._rows[number].name:
            return
        row, rename = self._rows[number], self.spec.rename
        if not name or rename is None:
            self._show()  # no name is not one: the one before comes back
            return
        self._edit(lambda document: rename(document, row, name))

    def _edit(self, run: Callable[[ModelDocument], None]) -> None:
        def attempt(document: ModelDocument) -> None:
            before = document.text
            try:
                run(document)
            except DocumentError:
                document.set_text(before)  # no half-made edit
                raise

        kind = source_kind(self._read(("geometry", "source")))
        reshapes = bool(self._changes) and kind == "freecad"  # its names have fields
        self.committed.emit(DocumentEdit(attempt, reshapes, self._changes))
        self._show()

    # ------------------------------------------------------------------ of each table
    def _model_rows(self) -> tuple[Any, ...]:
        raise NotImplementedError

    def _show_row(self, number: int, row: Any) -> None:
        raise NotImplementedError

    def _cannot_add(self) -> str:
        """Say why no row can be added, or nothing."""
        raise NotImplementedError

    def _add(self, document: ModelDocument) -> int:
        raise NotImplementedError

    def _remove(self, document: ModelDocument, row: Any) -> None:
        raise NotImplementedError


class SidesEditor(RowsEditor):
    """The sides of a primitive: a boundary, of the model or new, and the side it takes."""

    def __init__(
        self, spec: FieldSpec, read: Callable[[KeyPath], Any], parent: QWidget | None = None
    ) -> None:
        super().__init__(spec, read, parent)
        self._name_columns(self.tr("Boundary"), self.tr("Side"))
        self.add_button.setText(self.tr("Add side"))

    def _model_rows(self) -> tuple[SideRow, ...]:
        return read_sides(self._read(geometry_tables.SIDES)) or ()

    @property
    def sides(self) -> tuple[str, ...]:
        """The sides that the primitive has."""
        return sides_of(self._read(("geometry", "source")), self._read(("geometry", "space")))

    def _show_row(self, number: int, row: SideRow) -> None:
        geometry = {"geometry": self._read(("geometry",))}
        names = dict.fromkeys(
            (*known_names(geometry, "boundaries"), *(r.name for r in self._rows))
        )
        name = self.tr("Boundary of row {0}").format(number + 1)
        self._list((number, 0), name, [(n, n) for n in names], row.name, self._rename, typed=True)
        space = self._read(("geometry", "space"))
        sides = [(side, say_side(side, space)) for side in self.sides]
        self._list(
            (number, 1), self.tr("Side of {0}").format(row.name), sides, row.side, self._set_side
        )
        self._remover(number, self.tr("Remove {0} from {1}").format(row.side, row.name))

    def _set_side(self, number: int, side: str) -> None:
        row = self._rows[number]
        if side != row.side:
            self._edit(lambda document: geometry_tables.set_side(document, row, side))

    def _cannot_add(self) -> str:
        return "" if free_side(self._rows, self.sides) else self.tr("Every side has a boundary.")

    def _add(self, document: ModelDocument) -> int:
        return geometry_tables.add_side(document, self.sides)

    def _remove(self, document: ModelDocument, row: SideRow) -> None:
        geometry_tables.remove_side(document, row)


class InterfacesEditor(RowsEditor):
    """The interfaces: a name and the two regions, in the order that a flow counts."""

    def __init__(
        self, spec: FieldSpec, read: Callable[[KeyPath], Any], parent: QWidget | None = None
    ) -> None:
        super().__init__(spec, read, parent)
        self._name_columns(self.tr("Name"), self.tr("From"), self.tr("To"))
        self.add_button.setText(self.tr("Add interface"))

    def _model_rows(self) -> tuple[InterfaceRow, ...]:
        return read_interfaces(self._read(geometry_tables.INTERFACES)) or ()

    @property
    def regions(self) -> tuple[str, ...]:
        """The regions of the model."""
        return known_names({"geometry": self._read(("geometry",))}, "regions")

    def _show_row(self, number: int, row: InterfaceRow) -> None:
        name = self.tr("Interface of row {0}").format(number + 1)
        self._list((number, 0), name, [(row.name, row.name)], row.name, self._rename, typed=True)
        regions = [(region, region) for region in self.regions]
        for place, (region, words) in enumerate(
            (
                (row.first, self.tr("First region of {0}")),
                (row.second, self.tr("Second region of {0}")),
            )
        ):
            chosen = partial(self._set_region, place)
            self._list((number, place + 1), words.format(row.name), regions, region, chosen)
        self._remover(number, self.tr("Remove {0}").format(row.name))

    def _set_region(self, place: int, number: int, region: str) -> None:
        row = self._rows[number]
        if region != (row.first, row.second)[place]:
            self._edit(lambda document: geometry_tables.set_region(document, row, place, region))

    def _cannot_add(self) -> str:
        if len(self.regions) < 2:
            return self.tr("An interface needs two regions, and the model has one.")
        if free_pair(self._rows, self.regions) is None:
            return self.tr("Every two regions have an interface.")
        return ""

    def _add(self, document: ModelDocument) -> int:
        return geometry_tables.add_interface(document)

    def _remove(self, document: ModelDocument, row: InterfaceRow) -> None:
        geometry_tables.remove_interface(document, row)
