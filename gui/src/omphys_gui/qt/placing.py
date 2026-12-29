"""The values of the handles of a shape, in a row over the view: seen, and typed (ADR 0066)."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QWidget

from omphys_gui.model.placing import AXES, TURN, Handle


class PlacingRow(QWidget):
    """One field for each handle: how far the shape is moved along each axis, and how much turned.

    Signals
    -------
    typed(str, str)
        A value was typed: the name of the handle, and the text.
    """

    typed = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAccessibleName(self.tr("Place of the shape"))
        self.fields: dict[str, QLineEdit] = {}
        self._labels: dict[str, QLabel] = {}
        self._shown: dict[str, str] = {}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for name in (*AXES, TURN):
            says = (
                self.tr("Turned by") if name == TURN else self.tr("Moved along {0}").format(name)
            )
            words = {"x": self.tr("Moved x"), TURN: self.tr("Turned")}
            label = QLabel(words.get(name, name), self)
            field = QLineEdit(self)
            field.setAccessibleName(says)
            field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            field.setMinimumWidth(50)
            field.setMaximumWidth(110)
            field.editingFinished.connect(lambda n=name: self._finished(n))
            label.setBuddy(field)
            layout.addWidget(label)
            layout.addWidget(field)
            self._labels[name], self.fields[name] = label, field
        layout.addStretch(1)
        self.setVisible(False)

    def show_handles(self, handles: Sequence[Handle]) -> None:
        """Show the values of these handles; with none, the row goes away."""
        given = {handle.name: handle for handle in handles}
        for name, field in self.fields.items():
            handle = given.get(name)
            for widget in (field, self._labels[name]):
                widget.setVisible(handle is not None)
            if handle is None:
                continue
            field.setEnabled(not handle.locked)
            why = handle.locked or handle.hidden
            field.setToolTip(why or self.tr("Drag the handle in the view, or type the value"))
            field.setAccessibleDescription(why)
            self.follow(name, handle.text)
        self.setVisible(bool(given))

    def follow(self, name: str, text: str) -> None:
        """Show the value that a handle has now."""
        self._shown[name] = text
        field = self.fields[name]
        with QSignalBlocker(field):
            field.setText(text)
            field.setCursorPosition(0)

    def _finished(self, name: str) -> None:
        text = self.fields[name].text().strip()
        if not text:
            self.follow(name, self._shown[name])
        elif text != self._shown[name]:
            self._shown[name] = text
            self.typed.emit(name, text)
