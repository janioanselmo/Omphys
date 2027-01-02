"""The line over the geometry that says what the symbols of the conditions are, and hides them."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from html import escape

from PySide6.QtCore import QBuffer, QByteArray, QEvent, QIODevice, QPointF, QSettings, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap, QPolygonF
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QSizePolicy, QWidget

from omphys_gui.model.conditions import Shown
from omphys_gui.model.symbols import SYMBOLS, family
from omphys_gui.qt.panels import paint_of
from omphys_gui.view3d.paint import Paint
from omphys_gui.view3d.scene import UNNAMED_COLOR, material_order

SHOW_KEY = "view/conditions"
"""Key of the choice to see the conditions on the geometry (on by default)."""

MOST = 6
"""Types of condition in the line; the tip has every condition."""

_SIDE = 18
_SHARP = 3  # the picture is made this much larger, for screens that enlarge


def symbol_picture(symbol: str, paint: Paint, side: int = _SIDE * _SHARP) -> QPixmap:
    """Draw a symbol as the geometry view does: on a disc of the background, in its colour."""
    picture = QPixmap(side, side)
    picture.fill(Qt.GlobalColor.transparent)
    colour = QColor(paint.marks[family(symbol)])
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(side / 2, side / 2)
    painter.scale(side / 2.1, -side / 2.1)  # y upwards
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(colour)
    painter.drawEllipse(QPointF(0, 0), 1, 1)
    painter.setBrush(QColor(paint.paper))
    painter.drawEllipse(QPointF(0, 0), 0.86, 0.86)
    painter.setBrush(colour)
    for shape in SYMBOLS[symbol]:
        painter.drawPolygon(QPolygonF([QPointF(0.62 * x, 0.62 * y) for x, y in shape]))
    painter.end()
    return picture


def symbol_icon(symbol: str, paint: Paint) -> QIcon:
    """Return the symbol of a condition as the icon of a command."""
    return QIcon(symbol_picture(symbol, paint))


class Legend(QWidget):
    """What each symbol is, beside the box that shows or hides them all.

    Signals
    -------
    toggled(bool)
        Show the conditions on the geometry, or not.
    """

    toggled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._conditions: tuple[Shown, ...] = ()
        self.box = QCheckBox(self.tr("&Conditions"), self)
        self.box.setToolTip(self.tr("Show on the geometry where each condition is"))
        self.box.setChecked(str(QSettings().value(SHOW_KEY, "true")).lower() == "true")
        self.box.toggled.connect(self._changed)
        self.words = QLabel(self)
        self.words.setTextFormat(Qt.TextFormat.RichText)
        self.words.setWordWrap(True)
        self.words.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.addWidget(self.box)
        line.addWidget(self.words, 1)
        self.setVisible(False)

    def show_conditions(self, conditions: Sequence[Shown]) -> None:
        """Say what the symbols of some conditions are; without any there is no line."""
        self._conditions = tuple(conditions)
        self.setVisible(bool(conditions))
        self._write()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt's name)
        """Draw the symbols again in the colours of a new palette."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "words"):
            self._write()

    def _changed(self, on: bool) -> None:
        QSettings().setValue(SHOW_KEY, "true" if on else "false")
        self._write()
        self.toggled.emit(on)

    def _write(self) -> None:
        paint = paint_of(self.palette())
        kinds = list(dict.fromkeys((each.symbol, each.title) for each in self._conditions))
        parts = [
            f"{_image(symbol_picture(symbol, paint))}&nbsp;{escape(title).replace(' ', '&nbsp;')}"
            for symbol, title in kinds[:MOST]
        ]
        if len(kinds) > MOST:
            parts.append(f"+&nbsp;{len(kinds) - MOST}")
        every = [f"{each.title}: {', '.join(each.names)}" for each in self._conditions]
        self.words.setText(" &nbsp; ".join(parts))
        self.words.setToolTip("\n".join(every))
        self.words.setAccessibleName("; ".join(every))
        self.words.setVisible(self.box.isChecked())


class MaterialsLegend(QLabel):
    """What material each colour of the geometry is, and the regions that have none."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._materials: Mapping[str, str] = {}
        self._without: tuple[str, ...] = ()
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setVisible(False)

    def show_materials(self, materials: Mapping[str, str], regions: Sequence[str]) -> None:
        """Say what each region is made of.

        Parameters
        ----------
        materials : Mapping
            The name of the material of each region that has one.
        regions : sequence of str
            Every region.
        """
        self._materials = dict(materials)
        self._without = tuple(region for region in regions if region not in materials)
        self._write()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt's name)
        """Draw the colours of a new palette."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "_without"):
            self._write()

    def _write(self) -> None:
        paint = paint_of(self.palette())
        rows = [
            (
                paint.names[place % len(paint.names)],
                name,
                [region for region, of in self._materials.items() if of == name],
            )
            for name, place in material_order(self._materials).items()
        ]
        if self._without:
            rows.append((UNNAMED_COLOR, self.tr("no material"), list(self._without)))
        every = [f"{name}: {', '.join(regions)}" for _, name, regions in rows]
        self.setText(
            " &nbsp; ".join(
                f"{_image(_swatch(colour))}&nbsp;{escape(text).replace(' ', '&nbsp;')}"
                for (colour, _, _), text in zip(rows, every, strict=True)
            )
        )
        self.setToolTip("\n".join(every))
        self.setAccessibleName("; ".join(every))


def _swatch(colour: str) -> QPixmap:
    """Draw a square of a colour."""
    side = _SIDE * _SHARP
    picture = QPixmap(side, side)
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    painter.fillRect(side // 6, side // 6, side * 2 // 3, side * 2 // 3, QColor(colour))
    painter.end()
    return picture


def _image(picture: QPixmap) -> str:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    picture.save(buffer, "PNG")
    text = bytes(data.toBase64().data()).decode("ascii")
    return (
        f'<img src="data:image/png;base64,{text}" width="{_SIDE}" height="{_SIDE}" '
        'style="vertical-align: middle"/>'
    )
