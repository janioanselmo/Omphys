"""The dialog that names several faces at once: one boundary for all, or a numbered series."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.geometry import Proposal, unused_name


class FacesDialog(QDialog):
    """Choose the names of the faces selected.

    Parameters
    ----------
    faces : sequence of (int, Proposal)
        Each face and how a boundary of its own takes it.
    together : Proposal
        How one boundary takes them all.
    taken : sequence of str
        Names already used.
    """

    def __init__(
        self,
        faces: Sequence[tuple[int, Proposal]],
        together: Proposal,
        taken: Sequence[str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Name {0} faces").format(len(faces)))
        self._faces = list(faces)
        self._together = together
        self._taken = tuple(taken)
        self.one_button = QRadioButton(self.tr("&One boundary with all of them"), self)
        self.each_button = QRadioButton(self.tr("A &boundary for each, numbered"), self)
        self.reason = QLabel(self)
        self.reason.setWordWrap(True)
        self.reason.setTextFormat(Qt.TextFormat.PlainText)
        self.reason.setText(
            self.tr("Selector: {0}").format(together.message)
            if together.ok
            else self.tr("Not possible here: {0}").format(together.message)
        )
        self.name = QLineEdit(unused_name(taken, "faces" if together.ok else "face"), self)
        self.name.setAccessibleName(self.tr("Name"))
        self.name.textChanged.connect(lambda _text: self._number())
        self.table = QTableWidget(len(self._faces), 2, self)
        self.table.setAccessibleName(self.tr("Name of each face"))
        self.table.setTabKeyNavigation(False)  # Tab leaves it; the arrows go through the cells
        self.table.setHorizontalHeaderLabels([self.tr("Name"), self.tr("Selector")])
        self.table.setVerticalHeaderLabels([f"#{entity}" for entity, _ in self._faces])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for row, (_, proposal) in enumerate(self._faces):
            cell = QTableWidgetItem(proposal.message)
            cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
            cell.setToolTip(proposal.message)
            self.table.setItem(row, 1, cell)
            item = QTableWidgetItem()
            if proposal.ok:
                item.setCheckState(Qt.CheckState.Checked)
            else:
                item.setText(self.tr("(no selector)"))
                item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.table.setItem(row, 0, item)
        self.table.itemChanged.connect(lambda _item: self._enable())
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.problem = QLabel(self)
        self.problem.setWordWrap(True)
        self.problem.setTextFormat(Qt.TextFormat.PlainText)
        form = QFormLayout()
        form.addRow(self.tr("&Name"), self.name)
        layout = QVBoxLayout(self)
        layout.addWidget(self.one_button)
        layout.addWidget(self.reason)
        layout.addWidget(self.each_button)
        layout.addLayout(form)
        layout.addWidget(self.table)
        layout.addWidget(self.problem)
        layout.addWidget(self.buttons)
        self.one_button.setEnabled(together.ok)
        (self.one_button if together.ok else self.each_button).setChecked(True)
        self.one_button.toggled.connect(lambda _on: self._number())
        self.resize(520, 420)
        self._number()

    def boundaries(self) -> list[tuple[str, Proposal]]:
        """Return the boundaries to add: the name and the selector of each."""
        if self.one_button.isChecked():
            return [(self.name.text().strip(), self._together)]
        found = []
        for row, (_, proposal) in enumerate(self._faces):
            item = self.table.item(row, 0)
            if proposal.ok and item is not None and item.checkState() == Qt.CheckState.Checked:
                found.append((item.text().strip(), proposal))
        return found

    def _number(self) -> None:
        """Write the series after the name typed (``side_1``, ``side_2``...), past those taken."""
        base = self.name.text().strip()
        number = 0
        with QSignalBlocker(self.table):
            for row, (_, proposal) in enumerate(self._faces):
                item = self.table.item(row, 0)
                if item is None or not proposal.ok:
                    continue
                number += 1
                while f"{base}_{number}" in self._taken:
                    number += 1
                item.setText(f"{base}_{number}" if base else "")
        self.table.setEnabled(self.each_button.isChecked())
        self._enable()

    def _enable(self) -> None:
        """Say what is wrong with the names, if anything."""
        names = [name for name, _ in self.boundaries()]
        used = next((n for n in names if n in self._taken or names.count(n) > 1), None)
        text = ""
        if not names:
            text = self.tr("Mark a face to name.")
        elif "" in names:
            text = self.tr("Every boundary needs a name.")
        elif used is not None:
            text = self.tr("The name {0} is used twice.").format(used)
        self.problem.setText(text)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(not text)
