"""The Omphys icon on the windows and in the taskbar, and the icons of what the program does."""

from __future__ import annotations

import sys
from functools import cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QIconEngine, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QPushButton, QWidget

from omphys_gui.qt.panels import ICON_ACCENT, ICON_INK, icon_colours

ICON_FILE = Path(__file__).resolve().parent.parent / "icons" / "omphys.ico"
"""The icon in every size; ``scripts/make_icons.py`` makes it from ``omphys.svg``."""

ACTIONS = ICON_FILE.parent / "actions"
"""The drawings of the actions and of the parts of a model, 16 units wide, in two colours."""

APP_USER_MODEL_ID = "Omphys.GUI"
"""What the taskbar of Windows groups windows by; the installer's shortcut carries the same.

Without the version, so that an icon pinned to the taskbar is still of the program after an
update (ADR 0074).
"""


def app_icon() -> QIcon:
    """Return the icon of the application."""
    return QIcon(str(ICON_FILE))


class _Drawing(QIconEngine):
    """Draw an icon from its SVG when it is shown: sharp at any scale, in the colours of the theme.

    The colours are those of the palette at that moment, so a change of theme needs nothing else.
    """

    def __init__(self, name: str) -> None:
        super().__init__()
        self._name = name

    def paint(self, painter: QPainter, rect: QRect, mode: QIcon.Mode, _state: QIcon.State) -> None:
        colours = icon_colours(QGuiApplication.palette(), selected=mode == QIcon.Mode.Selected)
        if mode == QIcon.Mode.Active:  # under the mouse, a menu may have the highlight
            colours = (colours[0], colours[0])
        side = min(rect.width(), rect.height())
        place = QRectF(0, 0, side, side)
        place.moveCenter(QRectF(rect).center())
        painter.save()
        if mode == QIcon.Mode.Disabled:
            painter.setOpacity(0.4)
        QSvgRenderer(QByteArray(_coloured(self._name, *colours))).render(painter, place)
        painter.restore()

    def pixmap(self, size: QSize, mode: QIcon.Mode, state: QIcon.State) -> QPixmap:
        drawn = QPixmap(size)
        drawn.fill(Qt.GlobalColor.transparent)  # Qt's own leaves what the memory had
        painter = QPainter(drawn)
        self.paint(painter, QRect(QPoint(0, 0), size), mode, state)
        painter.end()
        return drawn

    def clone(self) -> QIconEngine:
        return _Drawing(self._name)


@cache
def _coloured(name: str, ink: str, accent: str) -> bytes:
    text = (ACTIONS / f"{name}.svg").read_text(encoding="utf-8")
    return text.replace(ICON_INK, ink).replace(ICON_ACCENT, accent).encode()


@cache
def icon(name: str) -> QIcon:
    """Return the icon of an action or of a part of a model: a drawing of ``icons/actions``."""
    if not (ACTIONS / f"{name}.svg").is_file():
        raise ValueError(f"no icon {name!r}")
    return QIcon(_Drawing(name))


class _IconButton(QPushButton):
    """A button as high as one with words, in the letters of the system."""

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt's name)
        hint = super().sizeHint()
        return QSize(hint.width(), max(hint.height(), self.fontMetrics().height() + 8))

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt's name)
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._fit()

    def _fit(self) -> None:
        side = max(16, self.fontMetrics().height())
        self.setIconSize(QSize(side, side))


def icon_button(parent: QWidget, drawing: str, name: str, tip: str) -> QPushButton:
    """Return a button with an icon alone: its name goes to the tip, and to a screen reader."""
    button = _IconButton(icon(drawing), "", parent)
    button._fit()
    button.setAccessibleName(name)
    button.setToolTip(f"{name}: {tip}")
    return button


def identify_to_windows() -> None:
    """Tell Windows that this process is Omphys; before the first window.

    Without it the taskbar takes the program to be ``pythonw.exe``, and shows Python's icon.
    """
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
