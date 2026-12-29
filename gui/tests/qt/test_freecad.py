"""A FreeCAD document in the main window: import, choose, fields, refusals, undo (ADR 0067)."""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.freecad import SOURCE, Choice, choices, read_report
from omphys_gui.qt.forms import NamesEditor, QuantityEditor
from omphys_gui.qt.freecad import DocumentDialog
from omphys_gui.qt.main_window import MainWindow

from .test_view3d import _wait_preview, needs_gmsh

DATA = Path(__file__).resolve().parents[3] / "core" / "tests" / "data" / "freecad"


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any], tmp_path: Path) -> MainWindow:
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    errors: list[str] = []
    main.report_error = errors.append  # type: ignore[method-assign]
    main.errors = errors  # type: ignore[attr-defined]

    def accept(solids: Sequence[Choice], faces: Sequence[Choice]) -> Any:
        dialog = DocumentDialog(solids, faces, main)
        return dialog.chosen()  # what is marked at first

    main.ask_from_document = accept  # type: ignore[method-assign]
    for name in ("part", "broken"):
        shutil.copy(DATA / f"{name}.FCStd", tmp_path)
    path = tmp_path / "model.yaml"
    path.write_text(ModelDocument().text, encoding="utf-8", newline="\n")
    assert main.open_file(path)
    return main


def _imported(window: MainWindow, qtbot: QtBot, folder: Path) -> None:
    window.ask_geometry_path = lambda: folder / "part.FCStd"  # type: ignore[method-assign]
    assert window.import_geometry()
    qtbot.waitUntil(lambda: bool(window.document.value((*SOURCE, "regions"))), timeout=60_000)


def test_import_a_document_and_take_what_it_has(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    before = window.document.text
    _imported(window, qtbot, tmp_path)
    document = window.document
    assert document.value((*SOURCE, "freecad")) == "part.FCStd"  # relative to the model
    assert document.value(("geometry", "regions")) == ["Plate", "Foam", "Pin"]
    assert document.value((*SOURCE, "boundaries", "Heated")) == "Heated"
    assert window.selected_path == ("geometry",) and window.form is not None
    plate = window.form.editor((*SOURCE, "regions", "Plate"))
    assert isinstance(plate, NamesEditor)
    assert {"Plate", "Stack"} <= set(plate.choices())
    plate.toggle("Block", on=True)
    assert document.value((*SOURCE, "regions", "Plate")) == ["Plate", "Block"]
    width = window.form.editor((*SOURCE, "cells", "width"))
    assert isinstance(width, QuantityEditor)
    assert (width.number.placeholderText(), width.unit.currentText()) == ("40 mm", "mm")
    width.number.setText("50")
    width.number.editingFinished.emit()
    assert document.value((*SOURCE, "cells", "width")) == "50 mm"
    for _ in range(3):  # the cell, the label and all that was chosen, one step each
        window.undo()
    assert document.value(SOURCE) == {"freecad": "part.FCStd"}
    window.undo()
    assert document.text == before
    assert window.errors == []  # type: ignore[attr-defined]


def test_the_refused_labels_are_listed_with_the_reason(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    solids, faces = choices(window.document, read_report(DATA / "broken.FCStd"))
    dialog = DocumentDialog(solids, faces)
    qtbot.addWidget(dialog)
    row = [choice.label for choice in solids].index("Stale")
    name, reason = dialog.solids.item(row, 0), dialog.solids.item(row, 2)
    assert "not recomputed" in reason.text()
    assert not name.flags() & Qt.ItemFlag.ItemIsUserCheckable
    assert name.checkState() == Qt.CheckState.Unchecked
    taken, named = dialog.chosen()
    assert "Stale" not in dict(taken).values() and named == [("Side", "Side")]
    window.ask_from_document = lambda _solids, _faces: ([], [])  # type: ignore[method-assign]
    assert window.import_geometry(tmp_path / "broken.FCStd")
    qtbot.waitUntil(lambda: "not recomputed" in window.log.toPlainText(), timeout=60_000)
    assert window.document.value(SOURCE) == {"freecad": "broken.FCStd"}  # nothing chosen


def test_a_file_that_is_no_document_says_why(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    (tmp_path / "bad.FCStd").write_text("nothing", encoding="utf-8")
    assert not window.choose_from_document()
    assert "is not a FreeCAD document" in window.errors.pop()  # type: ignore[attr-defined]
    assert window.import_geometry(tmp_path / "bad.FCStd")
    errors: list[str] = window.errors  # type: ignore[attr-defined]
    qtbot.waitUntil(lambda: bool(errors), timeout=60_000)
    assert "cannot be read" in errors[0] and "bad.FCStd" in errors[0]


@needs_gmsh
def test_the_view_shows_the_document(window: MainWindow, qtbot: QtBot, tmp_path: Path) -> None:
    window.ask_from_document = lambda _solids, _faces: (  # type: ignore[method-assign]
        [("plate", "Plate"), ("foam", "Foam")],
        [("Heated", "Heated"), ("Cooled", "Cooled")],
    )
    _imported(window, qtbot, tmp_path)
    window.document.set_value(("mesh",), {"max_size": "5 mm"})
    preview = _wait_preview(window, qtbot)
    assert preview.source_kind == "freecad"
    assert (set(preview.region_tags), set(preview.boundary_tags)) == (
        {"plate", "foam"},
        {"Heated", "Cooled"},
    )
    assert [pair.between for pair in preview.touching] == [("plate", "foam")]
    unnamed = next(
        e
        for e, d, b, i in zip(
            preview.entity,
            preview.cell_dimension,
            preview.boundary,
            preview.interface,
            strict=True,
        )
        if d == 2 and not b and not i
    )
    assert not window.name_faces([unnamed])
    assert "SubShapeBinder" in window.errors[-1]  # type: ignore[attr-defined]


def test_freecad_is_not_called_unasked(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _imported(window, qtbot, tmp_path)
    monkeypatch.setattr(MainWindow, "auto_preview", True)
    asked: list[bool] = []
    monkeypatch.setattr(window._previewer, "request", lambda *_a, **_k: asked.append(True))
    window.document.set_value(("mesh",), {"max_size": "5 mm"})
    window.refresh()
    assert window._preview_timer.isActive()  # nothing to recompute: as any other file
    window.document.set_value((*SOURCE, "cells"), {"width": "50 mm"})
    window.refresh()
    assert not window._preview_timer.isActive()
    assert "F6" in window.view.status.text() and not asked
    window.update_preview()
    assert asked == [True]
