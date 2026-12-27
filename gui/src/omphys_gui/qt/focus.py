"""The order of the Tab key: that of reading, also for what is drawn later (ADR 0036 §8).

Qt puts a new widget at the end of the order, wherever it is on the screen. A form drawn for the
node selected would then come after the log.
"""

from __future__ import annotations

from collections.abc import Iterator
from itertools import pairwise

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QAbstractSpinBox,
    QComboBox,
    QLayout,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QWidget,
)


def reading_order(widget: QWidget) -> Iterator[QWidget]:
    """Give what takes the Tab key in a widget, itself included, as its layouts place it.

    Parameters
    ----------
    widget : QWidget
        Where to look. What is hidden counts: it may be shown later.
    """
    tabs = isinstance(widget, QTabWidget)  # it leads to its bar, from wherever Qt has put it
    if widget.focusPolicy() & Qt.FocusPolicy.TabFocus and (tabs or widget.focusProxy() is None):
        yield widget
    inside: list[QWidget | None] = []
    if isinstance(widget, QComboBox | QAbstractSpinBox):
        return  # their parts are theirs
    if isinstance(widget, QTabWidget):
        pages = [widget.widget(place) for place in range(widget.count())]
        inside = [widget.tabBar(), widget.cornerWidget(), *pages]
    elif isinstance(widget, QScrollArea):
        inside = [widget.widget()]
    elif isinstance(widget, QSplitter):
        inside = [widget.widget(place) for place in range(widget.count())]
    elif isinstance(widget, QAbstractScrollArea):  # the boxes in the cells of a table
        inside = [w for w in widget.viewport().children() if isinstance(w, QWidget)]
    elif (layout := widget.layout()) is not None:
        inside = list(_placed(layout))
    for each in inside:
        if each is not None:
            yield from reading_order(each)


def _placed(layout: QLayout) -> Iterator[QWidget]:
    for place in range(layout.count()):
        item = layout.itemAt(place)
        if item is None:
            continue
        inner, widget = item.layout(), item.widget()
        if widget is not None:
            yield widget
        elif inner is not None:
            yield from _placed(inner)


def follow_reading_order(*areas: QWidget) -> None:
    """Make the Tab key go through these widgets, and through each one's inside, in order.

    The first control keeps its place in the window's order, and the others follow it.
    """
    order = [widget for area in areas for widget in reading_order(area)]
    for one, other in pairwise(order):
        QWidget.setTabOrder(one, other)
