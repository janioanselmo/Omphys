"""The table of the zones with smaller cells, in the form of the mesh.

:mod:`omphys_gui.model.refinement_table` reads and writes it.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLineEdit, QWidget

from omphys_gui.model import refinement_table
from omphys_gui.model.document import KeyPath, ModelDocument
from omphys_gui.model.forms import FieldSpec
from omphys_gui.model.refinement_table import (
    REFINEMENTS,
    RefinementRow,
    places,
    read_refinements,
    say_where,
)
from omphys_gui.qt.geometry_tables import RowsEditor
from omphys_gui.qt.panels import with_file_name


class RefinementsEditor(RowsEditor):
    """Where the cells are smaller, how small, and over what length they grow."""

    def __init__(
        self, spec: FieldSpec, read: Callable[[KeyPath], Any], parent: QWidget | None = None
    ) -> None:
        super().__init__(spec, read, parent)
        self._changes = ()
        self._name_columns(self.tr("Where"), self.tr("Cell size"), self.tr("Transition"))
        self._where_help = self.tr(
            "Regions, or boundaries and interfaces, separated by commas; or two opposite corners "
            "of a box: [0 mm, 0 mm], [5 mm, 2 mm]"
        )
        self._size_help = self.tr("The size of the cells there")
        self._grow_help = self.tr(
            "Over what length the cells grow to the size of the others; left empty, the engine "
            "chooses it"
        )
        for column, text in enumerate((self._where_help, self._size_help, self._grow_help)):
            head = self.table.horizontalHeaderItem(column)
            assert head is not None
            head.setToolTip(text)
        self.add_button.setText(self.tr("Add smaller cells"))

    def _model_rows(self) -> tuple[RefinementRow, ...]:
        return read_refinements(self._read(REFINEMENTS)) or ()

    def _show_row(self, number: int, row: RefinementRow) -> None:
        known = places(self._read(("geometry",)))
        where = say_where(row, known)
        self._list(
            (number, 0),
            self.tr("Where, in row {0}").format(number + 1),
            [(text, text) for text in known],
            where,
            self._set_where,
            typed=True,
        )
        help_text = with_file_name(self._where_help, row.name)
        self.box(number, 0).setToolTip(f"{where}\n{help_text}")
        for column, key, now, name, text in (
            (1, "size", row.size, self.tr("Cell size of {0}"), self._size_help),
            (2, "transition", row.transition, self.tr("Transition of {0}"), self._grow_help),
        ):
            self._length((number, column), name.format(where), now, key).setToolTip(text)
        self._remover(number, self.tr("Remove {0}").format(where or row.name))

    def line(self, row: int, column: int) -> QLineEdit:
        """Return the text in a cell."""
        line = self.table.cellWidget(row, column)
        assert isinstance(line, QLineEdit)
        return line

    def _length(self, cell: tuple[int, int], name: str, now: str, key: str) -> QLineEdit:
        """Show a length in a cell."""
        line = self.table.cellWidget(*cell)
        if not isinstance(line, QLineEdit):
            line = QLineEdit(self.table)
            line.setFrame(False)
            line.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            line.editingFinished.connect(partial(self._measured, cell, key))
            self.table.setCellWidget(*cell, line)
        if not (line.hasFocus() and line.isModified()):  # what is being typed stays
            line.setText(now)
        if key == "transition":
            line.setPlaceholderText(self.tr("automatic"))
        line.setAccessibleName(name)
        return line

    def _set_where(self, number: int, text: str) -> None:
        row = self._rows[number]
        if text and text != say_where(row, places(self._read(("geometry",)))):
            self._edit(lambda document: refinement_table.set_where(document, row, text))
        else:
            self._show()

    def _measured(self, cell: tuple[int, int], key: str) -> None:
        line = self.line(*cell)
        line.setModified(False)
        row, text = self._rows[cell[0]], line.text().strip()
        if text == getattr(row, key) or (not text and key == "size"):
            self._show()  # no size is not one: the one before comes back
            return
        self._edit(lambda document: refinement_table.set_length(document, row, key, text))

    def _cannot_add(self) -> str:
        if places(self._read(("geometry",))):
            return ""
        return self.tr("The geometry has no region and no boundary yet.")

    def _add(self, document: ModelDocument) -> int:
        return refinement_table.add_refinement(document)

    def _remove(self, document: ModelDocument, row: RefinementRow) -> None:
        refinement_table.remove_refinement(document, row)
