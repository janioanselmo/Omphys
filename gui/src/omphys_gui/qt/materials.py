"""The dialog of the material library: search, subjects, values and their references."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.library import LibraryMaterial, in_groups, search_materials
from omphys_gui.model.validation import Finding
from omphys_gui.qt.focus import follow_reading_order
from omphys_gui.qt.icon import icon
from omphys_gui.qt.panels import SEVERITY_MARKS
from omphys_gui.qt.search import LIST_KEYS

ID_ROLE = Qt.ItemDataRole.UserRole + 1


class MaterialHead(QWidget):
    """Which material of the library one of the model is, with the button that changes it.

    A value that the model cannot use is said here, with what can be done.

    Signals
    -------
    change_requested(str)
        Another material is wanted, one with this property as one value (empty: any).
    value_requested(object)
        A property is to be given a value: its key path.
    """

    change_requested = Signal(str)
    value_requested = Signal(object)

    def __init__(self, title: str, *, found: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._finding: Finding | None = None
        self.sign = QLabel(self)
        self.sign.setAccessibleName(self.tr("Material of the library"))
        self.name = QLabel(title, self)
        self.name.setTextFormat(Qt.TextFormat.PlainText)
        self.name.setWordWrap(True)
        self.change_button = QPushButton(self.tr("Change..."), self)
        self.change_button.setAccessibleName(self.tr("Change the material"))
        self.change_button.setToolTip(
            self.tr("Choose another material of the library; the regions stay")
        )
        self.change_button.clicked.connect(lambda _on=False: self.change_requested.emit(""))
        self.hint = QLabel(
            self.tr("In grey, the values of the library. Type over one to change it here.")
            if found
            else self.tr("This material is not in the library: choose another."),
            self,
        )
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        self.hint.setWordWrap(True)
        self.notice = QFrame(self)
        self.notice.setFrameShape(QFrame.Shape.StyledPanel)
        self.notice.setAccessibleName(self.tr("Value that does not serve"))
        self.message = QLabel(self.notice)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.value_button = QPushButton(self.tr("Give a value"), self.notice)
        self.value_button.clicked.connect(lambda _on=False: self._give_value())
        self.other_button = QPushButton(self.tr("Change material..."), self.notice)
        self.other_button.setToolTip(self.tr("Only those that serve are listed"))
        self.other_button.clicked.connect(lambda _on=False: self._change())
        actions = QHBoxLayout()
        actions.addWidget(self.value_button)
        actions.addWidget(self.other_button)
        actions.addStretch(1)
        inside = QVBoxLayout(self.notice)
        inside.addWidget(self.message)
        inside.addLayout(actions)
        self.notice.hide()
        first = QHBoxLayout()
        first.addWidget(self.sign)
        first.addWidget(self.name, 1)
        first.addWidget(self.change_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 6)
        layout.addLayout(first)
        layout.addWidget(self.hint)
        layout.addWidget(self.notice)
        self._draw_sign()

    def warn(self, finding: Finding | None) -> None:
        """Say that the model cannot use a value of the library; ``None`` when it can use all."""
        self._finding = finding
        text = f"{SEVERITY_MARKS[finding.severity]} {finding.said}" if finding else ""
        self.message.setText(text)
        self.notice.setAccessibleDescription(finding.said if finding else "")
        self.notice.setVisible(finding is not None)

    def _give_value(self) -> None:
        if self._finding is not None:
            self.value_requested.emit(self._finding.path)

    def _change(self) -> None:
        if self._finding is not None:
            self.change_requested.emit(str(self._finding.path[-1]))

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt's name)
        """Draw the icon in the colours of a new palette (light or dark)."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "sign"):
            self._draw_sign()

    def _draw_sign(self) -> None:
        side = round(1.4 * self.fontMetrics().height())
        self.sign.setPixmap(icon("material").pixmap(side, side))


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
