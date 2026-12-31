"""The controls and the words of a value read in the picture of the results, and what marks it.

A click on the picture, or a place that is typed, reads the field there; the place stays while the
instant, the field or the unit changes. None of it needs the picture.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import QObject, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QCheckBox, QLabel, QLineEdit, QPushButton, QWidget

from omphys_gui.model.language import tr
from omphys_gui.model.plots import parse_point
from omphys_gui.model.results import ResultField, ResultsError
from omphys_gui.view3d.reading import (
    Extreme,
    Reading,
    Spot,
    extremes,
    extremes_text,
    moved_by,
    place_text,
    read_at,
    reading_text,
    value_text,
)
from omphys_gui.view3d.results import DISPLACEMENT, Display, Pin, cut_of


class Readings(QObject):
    """What is read in the picture: one place, and the largest and the smallest value.

    Parameters
    ----------
    parent : QWidget
        The owner of the widgets, which it puts where it likes.

    Signals
    -------
    changed()
        Something else is to be read: :meth:`refresh`.
    """

    changed = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.extremes_box = QCheckBox(self.tr("Largest and smallest"), parent)
        self.extremes_box.setToolTip(
            self.tr("Mark where the field is largest and smallest in what is shown")
        )
        self.extremes_box.setAccessibleName(self.tr("Mark the largest and the smallest value"))
        self.extremes_box.toggled.connect(lambda _on: self.changed.emit())
        self.label = QLabel(self.tr("Point"), parent)
        self.point_edit = QLineEdit(parent)
        self.point_edit.setClearButtonEnabled(True)
        self.point_edit.setMinimumWidth(50)
        self.point_edit.setPlaceholderText(self.tr("click the picture"))
        self.point_edit.setToolTip(
            self.tr("Click the picture to read the value there, or type a place: 0, 50 mm")
        )
        self.point_edit.setAccessibleName(self.tr("Place to read the value at"))
        self.point_edit.returnPressed.connect(self._typed)
        self.point_edit.textChanged.connect(self._emptied)
        self.label.setBuddy(self.point_edit)
        self.text = QLabel(parent)
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.PlainText)
        self.text.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.text.setAccessibleName(self.tr("Values read"))
        self.text.hide()
        self.keep_button = QPushButton(self.tr("Keep as a probe"), parent)
        self.keep_button.setToolTip(
            self.tr(
                "Add this place to the probes of the model: from the next run on, its values "
                "there are saved at every step"
            )
        )
        self.keep_button.hide()
        self.spot: Spot | None = None
        """The place read."""
        self.reading: Reading | None = None
        """What was read there; ``None`` where the field is not."""
        self.found: tuple[Extreme, Extreme] | None = None
        """The largest and the smallest value, when they are asked for."""
        self._written = ""
        self._problem = ""

    def take(self, spot: Spot | None) -> None:
        """Read at a place from now on; ``None`` for none."""
        self.spot, self._problem, self._written = spot, "", ""
        if spot is None:
            with QSignalBlocker(self.point_edit):
                self.point_edit.clear()
        self.changed.emit()

    def _typed(self) -> None:
        text = self.point_edit.text().strip()
        if not text or (text == self._written and self.spot is not None):
            return  # what a click wrote is rounded: the place stays the one clicked
        try:
            point = parse_point(text)
        except ResultsError as error:
            self.spot, self._problem = None, str(error)
        else:
            self.spot, self._problem, self._written = Spot(point), "", text
        self.changed.emit()

    def _emptied(self, text: str) -> None:
        if not text and (self.spot is not None or self._problem):
            self.take(None)

    def forget(self) -> None:
        """Say nothing: there is nothing shown to read in."""
        self.reading = self.found = None
        self.text.clear()
        self.text.hide()
        self.keep_button.hide()

    def refresh(
        self, mesh: Any, field: ResultField, display: Display, manifest: Mapping[str, Any]
    ) -> tuple[Pin, ...]:
        """Read again, say it, and return what marks it in the picture.

        Parameters
        ----------
        mesh : pyvista.UnstructuredGrid
            The frame shown, neither cut nor deformed.
        field : ResultField
            The field it holds.
        display : Display
            How it is shown.
        manifest : mapping
            The run's.
        """
        self.reading = self.found = None
        texts, pins = [], []
        shown, bounds, degree = display.shown, mesh.bounds, degree_of(manifest, field)
        if self._problem:
            texts.append(self._problem)
        if self.spot is not None:
            self.reading = read_at(mesh, field, self.spot)
            if not self._written:
                self._written = place_text(self.spot.point, bounds, names=False)
                with QSignalBlocker(self.point_edit):
                    self.point_edit.setText(self._written)
                    self.point_edit.setCursorPosition(0)
            if self.reading is None:
                texts.append(
                    tr("{0}: this field has no value there.").format(
                        place_text(self.spot.point, bounds, axes=field.axes)
                    )
                )
            else:
                self.spot = self.reading.spot
                texts.append(
                    reading_text(
                        self.reading,
                        field,
                        display.component,
                        shown,
                        bounds,
                        degree,
                    )
                )
                value = self.reading.scalar(display.component)
                pins.append(
                    _pin(
                        mesh,
                        display,
                        self.reading.spot.point,
                        self.reading.cell,
                        value_text(value, field, shown, 4),
                        outlined=self.reading.own,
                    )
                )
        if self.extremes_box.isChecked() and self.extremes_box.isEnabled():
            cut = cut_of(mesh, display.section)
            self.found = extremes(mesh, cut, field, display.component)
            texts.append(
                extremes_text(
                    self.found,
                    field,
                    shown,
                    bounds,
                    cut=display.section.plane,
                    degree=degree,
                )
            )
            names = (tr("largest {0}"), tr("smallest {0}"))
            for one, name in zip(self.found or (), names, strict=False):
                text = name.format(value_text(one.value, field, shown, 4))
                pins.append(_pin(mesh, display, one.spot.point, one.cell, text, outlined=False))
        self.text.setText("\n".join(texts))
        self.text.setVisible(bool(texts))
        self.keep_button.setVisible(self.reading is not None and not field.modes)
        return tuple(pins)


def _pin(mesh: Any, display: Display, point: Any, cell: int, text: str, *, outlined: bool) -> Pin:
    """Return a mark at a place of the geometry as built, moved with it if it is deformed."""
    if display.warp is not None and DISPLACEMENT in mesh.point_data:
        by = moved_by(mesh, DISPLACEMENT, cell, point)
        point = tuple(p + display.warp * d for p, d in zip(point, by, strict=True))
    return Pin(text, point, cell if outlined else None)


def degree_of(manifest: Mapping[str, Any], field: ResultField) -> int:
    """Return the degree of the elements that a physics was solved with; 1 where it is not said."""
    known: Any = manifest
    for key in ("physics", field.physics, "discretization", "degree"):
        known = known.get(key) if isinstance(known, Mapping) else None
    if isinstance(known, Mapping):
        known = known.get(field.name) or max(
            (d for d in known.values() if isinstance(d, int)), default=1
        )
    return known if isinstance(known, int) else 1
