"""The dialog of the material library: search, subjects, values and their references."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.library import LibraryMaterial, in_groups, search_materials
from omphys_gui.qt.focus import follow_reading_order
from omphys_gui.qt.search import LIST_KEYS

ID_ROLE = Qt.ItemDataRole.UserRole + 1


class MaterialDialog(QDialog):
    """Choose a material of the library, seeing its values and their references.

    The materials are listed by subject. The text on top finds one by its name, in English or in
    the language of the window; the arrows move in the list while it is typed.

    Parameters
    ----------
    materials : sequence of LibraryMaterial
        What there is.
    question : str, optional
        What the material is for, said on top.
    """

    def __init__(
        self,
        materials: Sequence[LibraryMaterial],
        parent: QWidget | None = None,
        question: str = "",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Material of the library"))
        self._all = in_groups(materials)
        self._materials = {material.id: material for material in materials}
        self.question = QLabel(question, self)
        self.question.setTextFormat(Qt.TextFormat.PlainText)
        self.question.setWordWrap(True)
        self.question.setVisible(bool(question))
        self.line = QLineEdit(self)
        self.line.setAccessibleName(self.tr("Search a material"))
        self.line.setPlaceholderText(self.tr("Search: copper, glass, insulation..."))
        self.line.setClearButtonEnabled(True)
        self.line.installEventFilter(self)
        self.count = QLabel(self)
        self.list = QListWidget(self)
        self.list.setAccessibleName(self.tr("Materials"))
        self.details = QPlainTextEdit(self)
        self.details.setReadOnly(True)
        self.details.setTabChangesFocus(True)
        self.details.setAccessibleName(self.tr("Values and references"))
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self._accept_chosen)
        self.buttons.rejected.connect(self.reject)
        self.line.textChanged.connect(self._search)
        self.list.itemActivated.connect(lambda _item: self._accept_chosen())
        self.list.currentItemChanged.connect(lambda _now, _before: self._show())
        splitter = QSplitter(self)
        splitter.addWidget(self.list)
        splitter.addWidget(self.details)
        splitter.setSizes([340, 440])
        layout = QVBoxLayout(self)
        layout.addWidget(self.question)
        layout.addWidget(self.line)
        layout.addWidget(self.count)
        layout.addWidget(splitter, 1)
        layout.addWidget(self.buttons)
        follow_reading_order(self)
        self._search("")
        self.line.setFocus()
        self.resize(780, 520)

    def chosen(self) -> str:
        """Return the id of the material selected."""
        item = self.list.currentItem()
        return str(item.data(ID_ROLE) or "") if item is not None else ""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt's name)
        """Give the list the keys that move in it, while the text has the keyboard."""
        if watched is self.line and isinstance(event, QKeyEvent) and event.key() in LIST_KEYS:
            if event.type() == QEvent.Type.KeyPress:
                QCoreApplication.sendEvent(self.list, event)
            return True
        return super().eventFilter(watched, event)

    def _search(self, text: str) -> None:
        found = search_materials(self._all, text)
        self.list.clear()
        group = None
        for material in found:
            if material.group != group:
                group = material.group
                self._add_title(group)
            item = QListWidgetItem(material.title)
            item.setData(ID_ROLE, material.id)
            item.setToolTip(" \N{EN DASH} ".join(filter(None, (material.id, material.uses))))
            self.list.addItem(item)
        self.count.setText(
            self.tr("{0} of {1}").format(len(found), len(self._all))
            if found
            else self.tr("No material found: try another word, or fewer")
        )
        self.list.setCurrentRow(1 if found else -1)  # the first row is the title of a subject
        self.list.scrollToTop()
        self._show()

    def _add_title(self, group: str) -> None:
        """Add the title of a subject: the arrows skip it and it cannot be chosen."""
        title = QListWidgetItem(group)
        title.setFlags(Qt.ItemFlag.NoItemFlags)
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        title.setForeground(self.palette().text())  # not the grey of what is disabled
        self.list.addItem(title)

    def _accept_chosen(self) -> None:
        if self.chosen():
            self.accept()

    def _show(self) -> None:
        material = self._materials.get(self.chosen())
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setEnabled(material is not None)
        self.details.setPlainText(material.details() if material is not None else "")
