"""The dialog that names interfaces between the regions that touch (ADR 0020)."""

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

from omphys_gui.model.geometry import unused_name


class InterfacesDialog(QDialog):
    """Choose the interfaces to add and their names.

    Parameters
    ----------
    pairs : sequence of (str, str)
        The regions that touch.
    taken : sequence of str
        Names already used.
    marked : sequence of (str, str)
        The pairs marked at first.
    """

    def __init__(
        self,
        pairs: Sequence[tuple[str, str]],
        taken: Sequence[str],
        marked: Sequence[tuple[str, str]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Name interfaces"))
        self._pairs = list(pairs)
        text = QLabel(
            self.tr(
                "These regions touch. Mark the interfaces to add; double-click a name to change "
                "it. Without one, a field goes on through the faces the regions share. A flow "
                "through an interface counts from the first region to the second."
            ),
            self,
        )
        text.setWordWrap(True)
        self.table = QTableWidget(len(self._pairs), 3, self)
        self.table.setAccessibleName(self.tr("Regions that touch"))
        self.table.setTabKeyNavigation(False)  # Tab leaves it; the arrows go through the cells
        self.table.setHorizontalHeaderLabels([self.tr("Name"), self.tr("From"), self.tr("To")])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        used = list(taken)
        for row, pair in enumerate(self._pairs):
            name = unused_name(used, f"{pair[0]}_{pair[1]}")
            used.append(name)
            item = QTableWidgetItem(name)
            state = Qt.CheckState.Checked if pair in marked else Qt.CheckState.Unchecked
            item.setCheckState(state)
            self.table.setItem(row, 0, item)
            for column, region in enumerate(pair, start=1):
                cell = QTableWidgetItem(region)
                cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(row, column, cell)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(text)
        layout.addWidget(self.table)
        layout.addWidget(buttons)
        self.resize(480, 320)

    def interfaces(self) -> list[tuple[str, tuple[str, str]]]:
        """Return the marked ones: the name and the two regions."""
        found = []
        for row, pair in enumerate(self._pairs):
            item = self.table.item(row, 0)
            if item is not None and item.checkState() == Qt.CheckState.Checked:
                found.append((item.text().strip(), pair))
        return found
