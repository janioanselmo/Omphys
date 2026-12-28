"""The dialog that chooses regions and boundaries from a FreeCAD document (ADR 0067, §4)."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.freecad import Choice
from omphys_gui.qt.panels import SEVERITY_MARKS


class DocumentDialog(QDialog):
    """Choose the solids that make regions and the named faces that make boundaries.

    Parameters
    ----------
    solids, faces : sequence of Choice
        What the document has that the model does not use yet; the refused ones are shown with
        the reason and cannot be marked.
    """

    def __init__(
        self, solids: Sequence[Choice], faces: Sequence[Choice], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Choose from the FreeCAD document"))
        self._choices = (list(solids), list(faces))
        layout = QVBoxLayout(self)
        layout.addWidget(
            self._text(
                self.tr(
                    "Mark what the model uses; double-click a name to change it. The same name in "
                    "two rows puts them together. A solid goes in one region only: either itself "
                    "or its group."
                )
            )
        )
        self.solids = self._table(self.tr("Solids and groups, for regions"), solids)
        self.faces = self._table(self.tr("Named faces, for boundaries"), faces)
        layout.addWidget(self._heading(self.tr("&Regions"), self.solids))
        layout.addWidget(self.solids)
        layout.addWidget(self._heading(self.tr("&Boundaries"), self.faces))
        layout.addWidget(self.faces)
        layout.addWidget(
            self._text(
                self.tr(
                    "The faces are the SubShapeBinders of the document. For faces between two "
                    "regions, name the interface first (Edit > Geometry > Name interfaces...), "
                    "and give its name to the faces."
                )
            )
        )
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(640, 520)

    def _text(self, text: str) -> QLabel:
        label = QLabel(text, self)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        return label

    def _heading(self, text: str, table: QTableWidget) -> QLabel:
        label = QLabel(text, self)
        label.setBuddy(table)
        return label

    def _table(self, title: str, choices: Sequence[Choice]) -> QTableWidget:
        table = QTableWidget(len(choices), 3, self)
        table.setAccessibleName(title)
        table.setTabKeyNavigation(False)  # Tab leaves it; the arrows go through the cells
        table.setHorizontalHeaderLabels(
            [self.tr("Name in the model"), self.tr("Label in FreeCAD"), self.tr("What it is")]
        )
        table.verticalHeader().hide()
        header = table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        table.setColumnWidth(0, 170)
        table.setColumnWidth(1, 140)
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        for row, choice in enumerate(choices):
            name = QTableWidgetItem(choice.name)
            name.setCheckState(Qt.CheckState.Checked if choice.marked else Qt.CheckState.Unchecked)
            what = choice.what
            if choice.problem:
                what = f"{SEVERITY_MARKS['error']} {choice.problem}"
                name.setText("")
                name.setCheckState(Qt.CheckState.Unchecked)
                name.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
            table.setItem(row, 0, name)
            for column, text in ((1, choice.label), (2, what)):
                cell = QTableWidgetItem(text)
                cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                cell.setToolTip(text)
                table.setItem(row, column, cell)
        return table

    def chosen(self) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
        """Return the rows marked, of the solids and of the faces: the name and the label."""
        found: list[list[tuple[str, str]]] = []
        for table, choices in zip((self.solids, self.faces), self._choices, strict=True):
            rows = []
            for row, choice in enumerate(choices):
                item = table.item(row, 0)
                if item is not None and item.checkState() == Qt.CheckState.Checked:
                    rows.append((item.text().strip(), choice.label))
            found.append(rows)
        return found[0], found[1]
