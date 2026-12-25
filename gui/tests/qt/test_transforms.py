"""Transforming a shape in the window: its form, its copies in the view, hiding it (ADR 0066)."""

from __future__ import annotations

import subprocess
import sys
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from omphys_gui.model.builder import BOUNDARIES, REGIONS, SHAPES
from omphys_gui.model.document import KeyPath, ModelDocument
from omphys_gui.model.forms import REMOVE
from omphys_gui.model.geometry import Preview, Proposal
from omphys_gui.model.transforms import AROUND
from omphys_gui.qt.forms import (
    ChoiceEditor,
    DirectionEditor,
    ListEditor,
    NamesEditor,
    QuantityEditor,
    TextEditor,
)
from omphys_gui.qt.main_window import MainWindow

PREVIEW_TIMEOUT_MS = 180_000


@cache
def gmsh_loads() -> bool:
    done = subprocess.run(
        [sys.executable, "-c", "import gmsh"], capture_output=True, timeout=120, check=False
    )
    return done.returncode == 0


needs_gmsh = pytest.mark.skipif(not gmsh_loads(), reason="Gmsh does not load here")

PLATE = """\
schema_version: 1
name: plate   # with a hole
geometry:
  space: 3d
  regions: [plate]
  boundaries: []
  source:
    shapes:
      block: {primitive: box, size: [8 cm, 2 cm, 1 cm]}
      hole: {primitive: cylinder, radius: 3 mm, height: 1 cm, origin: [1 cm, 1 cm, 0 cm]}
    regions:
      plate: {difference: [block, hole]}
    boundaries: {}
"""
HOLE: KeyPath = (*SHAPES, "hole")
REPEATED = PLATE.replace(
    "origin: [1 cm, 1 cm, 0 cm]",
    "origin: [1 cm, 1 cm, 0 cm], repeat: {count: 4, step: [2 cm, 0 cm, 0 cm]}",
)


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any]) -> MainWindow:
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    return main


def _preview(window: MainWindow, qtbot: QtBot) -> Preview:
    before = window.last_preview
    window.update_preview()
    qtbot.waitUntil(lambda: window.last_preview is not before, timeout=PREVIEW_TIMEOUT_MS)
    outcome = window.last_preview
    assert outcome is not None and outcome.preview is not None, outcome
    return outcome.preview


def _switch(window: MainWindow, qtbot: QtBot, key: str, on: bool = True) -> None:
    """Turn a transformation of the hole on or off, as a click on its box does."""
    form = window.form
    assert form is not None
    form.switches[(*HOLE, key)].setChecked(on)
    qtbot.waitUntil(lambda: window.form is not form)


def _choose(window: MainWindow, qtbot: QtBot, path: KeyPath, value: Any) -> None:
    form = window.form
    assert form is not None
    editor = form.editor(path)
    assert isinstance(editor, ChoiceEditor)
    editor.choose(value)
    qtbot.waitUntil(lambda: window.form is not form)


def _type(window: MainWindow, path: KeyPath, text: str) -> None:
    assert window.form is not None
    editor = window.form.editor(path)
    if isinstance(editor, QuantityEditor):
        editor.number.setText(text)
        editor.number.editingFinished.emit()
        return
    assert isinstance(editor, ListEditor | TextEditor | DirectionEditor)
    editor.line.setText(text)
    editor.line.editingFinished.emit()


def _pick(window: MainWindow, side: str) -> None:
    preview = window.view.preview
    assert preview is not None
    face = next(f for f in preview.faces if side in f.names)
    window.view.pick_cell(preview.cells_of_entity(face.entity, preview.dimension - 1)[0])


def test_a_shape_is_transformed_in_its_form(window: MainWindow, qtbot: QtBot) -> None:
    window.set_document(ModelDocument(PLATE))
    window.select_path(HOLE)
    texts = [window.document.text]
    _switch(window, qtbot, "rotate")
    assert window.document.value((*HOLE, "rotate")) == {"angle": "0 deg"}
    texts.append(window.document.text)
    _type(window, (*HOLE, "rotate", "angle"), "90")
    assert window.document.value((*HOLE, "rotate", "angle")) == "90 deg"
    texts.append(window.document.text)
    _type(window, (*HOLE, "rotate", "axis"), "1, 1, 0")
    assert window.document.value((*HOLE, "rotate", "axis")) == [1, 1, 0]
    texts.append(window.document.text)
    _switch(window, qtbot, "mirror")
    texts.append(window.document.text)
    _type(window, (*HOLE, "mirror", "normal"), "z")
    assert window.document.value((*HOLE, "mirror")) == {"normal": "z"}
    texts.append(window.document.text)
    _type(window, (*HOLE, "move"), "1 cm, $d, 0 cm")
    assert window.document.value((*HOLE, "move")) == ["1 cm", "$d", "0 cm"]
    texts.append(window.document.text)
    _switch(window, qtbot, "repeat")
    texts.append(window.document.text)
    _type(window, (*HOLE, "repeat", "count"), "6")
    texts.append(window.document.text)
    _choose(window, qtbot, (*HOLE, "repeat", "way"), AROUND)
    assert window.document.value((*HOLE, "repeat")) == {"count": 6, "angle": "60 deg"}
    texts.append(window.document.text)
    _choose(window, qtbot, (*HOLE, "repeat", "directions"), 2)
    assert len(window.document.value((*HOLE, "repeat"))) == 2
    texts.append(window.document.text)
    _switch(window, qtbot, "rotate", on=False)
    assert window.document.value((*HOLE, "rotate")) is None
    texts.append(window.document.text)

    for text in reversed(texts[:-1]):  # each was one step
        window.undo()
        assert window.document.text == text
    assert window.document.text == PLATE and not window.undo_action.isEnabled()
    assert window.form is not None and not window.form.switches[(*HOLE, "rotate")].isChecked()
    for text in texts[1:]:
        window.redo()
        assert window.document.text == text


def test_the_form_of_a_grid_fits_a_small_screen(window: MainWindow, qtbot: QtBot) -> None:
    text = REPEATED.replace("3 mm,", "3 mm, rotate: {angle: 0 deg}, mirror: {normal: x},")
    window.set_document(ModelDocument(text))
    window.resize(1366, 720)
    window.show()
    window.select_path(HOLE)
    _choose(window, qtbot, (*HOLE, "repeat", "directions"), 2)
    qtbot.wait(50)
    form = window.form
    assert form is not None
    assert form.width() <= window.settings.scroll_area.viewport().width()


def test_the_axis_is_a_name_or_a_vector(qtbot: QtBot, window: MainWindow) -> None:
    window.set_document(
        ModelDocument(PLATE.replace("3 mm,", "3 mm, rotate: {angle: $a, axis: [0, 1, 1]},"))
    )
    window.select_path(HOLE)
    path = (*HOLE, "rotate", "axis")
    assert window.form is not None
    editor = window.form.editor(path)
    assert isinstance(editor, DirectionEditor) and editor.line.text() == "0, 1, 1"
    assert [editor.box.itemText(i) for i in range(editor.box.count())] == ["x", "y", "z"]
    editor.line.editingFinished.emit()  # looked at, not edited
    assert not window.undo_action.isEnabled()
    editor.box.setCurrentIndex(1)
    editor.box.activated.emit(1)
    assert window.document.value(path) == "y"
    with qtbot.waitSignal(editor.committed) as signal:
        _type(window, path, "")
    assert signal.args == [REMOVE]
    assert window.document.value((*HOLE, "rotate")) == {"angle": "$a"}


def test_a_model_with_copies_looked_at_and_saved_is_the_same_file(
    window: MainWindow, tmp_path: Path
) -> None:
    file = tmp_path / "model.yaml"
    named = 'boundaries: {a: ["hole[2].outer"]}'
    file.write_bytes(REPEATED.replace("boundaries: {}", named).encode())
    before = file.read_bytes()
    assert window.open_file(file)
    for path in (HOLE, (*SHAPES, "block"), (*REGIONS, "plate"), (*BOUNDARIES, "a")):
        window.select_path(path)
        assert window.form is not None
        for editor in window.form.editors.values():
            if isinstance(editor, TextEditor | NamesEditor | DirectionEditor):
                editor.line.editingFinished.emit()
    window.builder.hide_shapes(["hole"])
    assert not window.isWindowModified()
    assert window.save()
    assert file.read_bytes() == before


@needs_gmsh
def test_each_copy_is_seen_and_named_by_a_click(window: MainWindow, qtbot: QtBot) -> None:
    window.set_document(ModelDocument(PLATE))
    window.select_path(HOLE)
    assert len(_preview(window, qtbot).unnamed_facets()) == 7
    _switch(window, qtbot, "repeat")
    _type(window, (*HOLE, "repeat", "count"), "4")
    _type(window, (*HOLE, "repeat", "step"), "2 cm, 0 cm, 0 cm")
    preview = _preview(window, qtbot)
    assert len(preview.unnamed_facets()) == 10
    walls = preview.cells_on([f"hole[{i}].outer" for i in range(1, 5)])
    assert window.view.highlighted == walls  # the shape selected, every copy of it

    asked: list[str] = []

    def name_it(default: str, _proposal: Proposal) -> str:
        asked.append(default)
        return "inlet"

    window.ask_boundary_name = name_it  # type: ignore[method-assign]
    _pick(window, "hole[2].outer")
    inlet = (*BOUNDARIES, "inlet")
    assert asked == ["hole_2_outer"]
    assert window.document.value(inlet) == "hole[2].outer"
    window.select_path(inlet)
    _pick(window, "hole[4].outer")
    assert window.document.value(inlet) == ["hole[2].outer", "hole[4].outer"]
    _preview(window, qtbot)
    assert window.view.highlighted == preview.cells_on(["hole[2].outer", "hole[4].outer"])

    assert window.form is not None
    editor = window.form.editor(inlet)
    assert isinstance(editor, NamesEditor) and "hole.outer" in editor.choices()
    editor.replace(["hole.outer"])
    shown = _preview(window, qtbot)
    assert set(shown.cells_named("boundaries", "inlet")) == set(walls)
    before = window.document.text
    _pick(window, "hole[2].outer")  # out of them all: the others stay
    assert window.document.value(inlet) == ["hole[1].outer", "hole[3].outer", "hole[4].outer"]
    window.undo()
    assert window.document.text == before

    window.ask_new_name = lambda _old: "bore"  # type: ignore[method-assign]
    window.undo()
    assert window.rename_in_geometry(HOLE)
    assert window.document.value(inlet) == ["bore[2].outer", "bore[4].outer"]
    window.builder.hide_shapes(["bore"])
    assert len(_preview(window, qtbot).unnamed_facets()) == 8
    assert "hidden: bore" in window.view.status.text()


@needs_gmsh
def test_an_error_of_a_transformation_shows_in_the_form(window: MainWindow, qtbot: QtBot) -> None:
    window.set_document(ModelDocument(REPEATED.replace("step: [2 cm,", "step: [0 cm,")))
    window.select_path(HOLE)
    window.update_preview()
    qtbot.waitUntil(lambda: bool(window.findings), timeout=PREVIEW_TIMEOUT_MS)
    assert window.form is not None
    [finding] = window.form.marked[(*HOLE, "repeat", "step")]
    assert "coincide" in finding.message


def test_a_shape_is_hidden_from_the_list_and_not_from_the_file(
    window: MainWindow, qtbot: QtBot
) -> None:
    window.set_document(ModelDocument(PLATE))
    window.select_path(("geometry",))
    row = window.builder.item(HOLE)
    assert row is not None and row.checkState(0) == Qt.CheckState.Checked
    row.setCheckState(0, Qt.CheckState.Unchecked)
    assert window.view.hidden_shapes == ("hole",)
    assert window.document.text == PLATE and not window.undo_action.isEnabled()
    region = window.builder.item((*REGIONS, "plate"))
    assert region is not None and region.data(0, Qt.ItemDataRole.CheckStateRole) is None

    window.ask_new_name = lambda _old: "bore"  # type: ignore[method-assign]
    assert window.rename_in_geometry(HOLE)
    row = window.builder.item((*SHAPES, "bore"))
    assert row is not None and row.checkState(0) == Qt.CheckState.Unchecked
    assert window.view.hidden_shapes == ("bore",)
    assert window.remove_from_geometry([(*SHAPES, "bore")])
    assert window.view.hidden_shapes == ()  # a new shape of that name shows
    window.builder.hide_shapes(["block"])
    window.set_document(ModelDocument(PLATE))
    assert window.view.hidden_shapes == ()
