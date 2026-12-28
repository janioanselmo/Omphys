"""Say how an icon is seen where a style paints it: run by ``test_icon.py`` in a process.

Nothing is shown on the screen: the windows are drawn, with the real style, and looked at.
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication,
    QListView,
    QMenu,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.qt.icon import icon
from omphys_gui.qt.panels import BesideDelegate, RowDelegate, contrast

style, theme = sys.argv[1:]
app = QApplication([])
app.setStyle(style)
if app.platformName() != "offscreen":
    dark = theme == "dark"
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
app.processEvents()


def seen(widget, place, what):
    """Say the contrast of the pixel of a place that is farthest from its background."""
    image = widget.grab().toImage()
    ratio = image.devicePixelRatio()
    spot = [
        QColor(image.pixel(round(x * ratio), round(y * ratio)))
        for x in range(place.left(), place.right() + 1)
        for y in range(place.top(), place.bottom() + 1)
    ]
    ground = max(spot, key=lambda c: sum(c == other for other in spot))
    print(what, round(max(contrast(c, ground) for c in spot), 2))


for view_type, delegate, text in (
    (QTreeView, BesideDelegate, "MM"),
    (QListView, RowDelegate, "MM"),
    (QListView, RowDelegate, "MM\nMM"),
):
    window = QWidget()
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    view = view_type()
    view.setAlternatingRowColors("\n" in text)
    other = QToolButton()
    QVBoxLayout(window).addWidget(view)
    window.layout().addWidget(other)
    model = QStandardItemModel()
    for _ in range(3):
        model.appendRow(QStandardItem(icon("mesh"), text))
    view.setModel(model)
    view.setItemDelegate(delegate(view))
    view.setCurrentIndex(model.index(1, 0))
    window.show()
    window.activateWindow()
    for focused in (view, other):
        focused.setFocus()
        app.processEvents()
        row = view.visualRect(model.index(1, 0))
        row.adjust(6, 2, 0, -2)
        row.setWidth(14)
        seen(view.viewport(), row, f"{view_type.__name__} {focused is view} {text!r}")
    window.close()

menu = QMenu()
for _ in range(3):
    menu.addAction(icon("condition"), "MMMMMMMM")
menu.resize(menu.sizeHint())  # never opened: it would be on the screen
menu.setActiveAction(menu.actions()[1])
app.processEvents()
place = menu.actionGeometry(menu.actions()[1])
place.adjust(4, 4, 0, -4)
place.setWidth(20)
seen(menu, place, "menu")
button = QToolButton()
button.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
button.setIcon(icon("condition"))
button.setIconSize(QSize(20, 20))
button.setDown(True)
button.show()
app.processEvents()
middle = button.rect().adjusted(5, 5, -5, -5)
seen(button, middle, "button")
