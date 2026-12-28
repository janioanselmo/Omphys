"""The dialog that finds what to add by typing."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QSize, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.icons import BLOCK_ICONS, area_icon
from omphys_gui.model.search import Entry, search
from omphys_gui.qt.focus import follow_reading_order
from omphys_gui.qt.icon import icon
from omphys_gui.qt.panels import RowDelegate, with_file_name

_LIST_KEYS = (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown)


class SearchDialog(QDialog):
    """Type what to add; the arrows choose in the list and Enter adds.

    What the model cannot take stays in the list, with the reason, and cannot be added.

    Parameters
    ----------
    entries : sequence of Entry
        What there is, from :func:`~omphys_gui.model.search.everything`.
    """

    def __init__(self, entries: Sequence[Entry], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Add to the model"))
        self._entries = tuple(entries)
        self._found: tuple[Entry, ...] = ()
        self.line = QLineEdit(self)
        self.line.setAccessibleName(self.tr("Search what to add"))
        self.line.setPlaceholderText(self.tr("Search: heat, convection, potential..."))
        self.line.setClearButtonEnabled(True)
        self.line.installEventFilter(self)
        self.list = QListWidget(self)
        self.list.setAccessibleName(self.tr("What can be added"))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setAlternatingRowColors(True)
        self.list.setItemDelegate(RowDelegate(self.list))
        self.count = QLabel(self)
        self.details = QLabel(self)
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setWordWrap(True)
        self.details.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.details.setMinimumHeight(self.details.fontMetrics().lineSpacing() * 4)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.add_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.add_button.setText(self.tr("&Add"))
        self.buttons.accepted.connect(self._add)
        self.buttons.rejected.connect(self.reject)
        self.line.textChanged.connect(self._search)
        self.list.itemActivated.connect(lambda _item: self._add())
        self.list.currentRowChanged.connect(self._show)
        layout = QVBoxLayout(self)
        layout.addWidget(self.line)
        layout.addWidget(self.count)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.details)
        layout.addWidget(self.buttons)
        follow_reading_order(self)
        self._search("")
        self.line.setFocus()
        self.resize(self.sizeHint())

    def chosen(self) -> Entry | None:
        """Return the entry selected."""
        row = self.list.currentRow()
        return self._found[row] if 0 <= row < len(self._found) else None

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt's name)
        """Give the list the keys that move in it, while the text has the keyboard."""
        if watched is self.line and isinstance(event, QKeyEvent) and event.key() in _LIST_KEYS:
            if event.type() == QEvent.Type.KeyPress:
                QCoreApplication.sendEvent(self.list, event)
            return True
        return super().eventFilter(watched, event)

    def _search(self, text: str) -> None:
        self._found = search(self._entries, text)
        self.list.clear()
        for entry in self._found:
            drawing = area_icon(entry.area) if entry.block == "physics" else ""
            item = QListWidgetItem(
                icon(drawing or BLOCK_ICONS[entry.block]), f"{entry.title}\n{entry.about}"
            )
            item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{entry.title}. {entry.about}")
            if not entry.available:
                font = item.font()
                font.setItalic(True)
                item.setFont(font)
            self.list.addItem(item)
        self.count.setText(
            self.tr("{0} of {1}").format(len(self._found), len(self._entries))
            if self._found
            else self.tr("Nothing found: try another word, or fewer")
        )
        self.list.setCurrentRow(0 if self._found else -1)
        self._show()

    def _show(self, _row: int = -1) -> None:
        entry = self.chosen()
        self.add_button.setEnabled(entry is not None and entry.available)
        if entry is None:
            self.details.clear()
            return
        offer = entry.offer
        name = offer.name if offer is not None and offer.written else ""
        self.details.setText(with_file_name(entry.about, name))

    def _add(self) -> None:
        entry = self.chosen()
        if entry is not None and entry.available:
            self.accept()

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt's name)
        """Return a size with room for some lines of the list, whatever the font."""
        letters = self.fontMetrics()
        return QSize(letters.averageCharWidth() * 80, letters.lineSpacing() * 30)
