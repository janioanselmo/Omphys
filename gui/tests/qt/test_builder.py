"""Building the geometry in the window: shapes, operations, names by picking (ADR 0066)."""

from __future__ import annotations

import subprocess
import sys
from functools import cache
from pathlib import Path
from typing import Any

import pytest
import yaml
from PySide6.QtCore import QPoint, Qt
from pytestqt.qtbot import QtBot

from omphys_gui.model.builder import BOUNDARIES, REGIONS, SHAPES
from omphys_gui.model.document import KeyPath, ModelDocument
from omphys_gui.model.geometry import Preview, Proposal
from omphys_gui.model.validation import Severity
from omphys_gui.qt.builder import PATH_ROLE, path_of
from omphys_gui.qt.forms import ChoiceEditor, ListEditor, NamesEditor
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.panels import BESIDE_ROLE

PREVIEW_TIMEOUT_MS = 180_000

INCLUSION = """\
schema_version: 1
name: inclusion   # a pin in a plate
geometry:
  space: 2d
  regions: [plate, pin]
  boundaries: [left, right]
  source:
    shapes:
      block: {primitive: rectangle, size: [4 cm, 2 cm]}
      disk: {primitive: disk, radius: 5 mm, center: [2 cm, 1 cm]}
    regions:
      plate: {difference: [block, disk]}
      pin: disk
    boundaries:
      left: block.xmin
      right: block.xmax
"""


@cache
def gmsh_loads() -> bool:
    done = subprocess.run(
        [sys.executable, "-c", "import gmsh"], capture_output=True, timeout=120, check=False
    )
    return done.returncode == 0


needs_gmsh = pytest.mark.skipif(not gmsh_loads(), reason="Gmsh does not load here")


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any]) -> MainWindow:
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    errors: list[str] = []
    main.report_error = errors.append  # type: ignore[method-assign]
    main.errors = errors  # type: ignore[attr-defined]
    return main


def _preview(window: MainWindow, qtbot: QtBot, *, ok: bool = True) -> Preview:
    before = window.last_preview
    window.update_preview()
    qtbot.waitUntil(lambda: window.last_preview is not before, timeout=PREVIEW_TIMEOUT_MS)
    outcome = window.last_preview
    assert outcome is not None
    assert (outcome.preview is not None) is ok, outcome.problems
    return outcome.preview  # type: ignore[return-value]


def _click(window: MainWindow, qtbot: QtBot, path: KeyPath, *, more: bool = False) -> None:
    """Click a row of the list, with Ctrl to add it to the selection."""
    rows = window.tree
    item = window.builder.item(path)
    assert item is not None, path
    rows.scrollTo(item.index())
    place = rows.visualRect(item.index()).center()
    modifier = Qt.KeyboardModifier.ControlModifier if more else Qt.KeyboardModifier.NoModifier
    qtbot.mouseClick(
        rows.viewport(), Qt.MouseButton.LeftButton, modifier, QPoint(5 + place.x(), place.y())
    )


def _pick(window: MainWindow, side: str) -> None:
    """Click the face that a side holds."""
    preview = window.view.preview
    assert preview is not None
    face = next(f for f in preview.faces if side in f.names)
    window.view.pick_cell(preview.cells_of_entity(face.entity, preview.dimension - 1)[0])


def _geometry(window: MainWindow) -> Any:
    return yaml.safe_load(window.document.text)["geometry"]


@needs_gmsh
def test_a_drilled_plate_from_nothing_and_back(window: MainWindow, qtbot: QtBot) -> None:
    window.show()
    window.select_path(("geometry",))
    start = window.document.text
    box, cylinder, *_others = window.geometry_bar.create_menu.actions()
    box.trigger()
    assert window.selected_path == (*SHAPES, "box")
    assert window.form is not None
    size = window.form.editor((*SHAPES, "box", "size"))
    assert isinstance(size, ListEditor) and size.line.text() == "10 cm, 10 cm, 1 cm"
    size.line.setText("4 cm, $(2*w), 1 cm")
    size.line.editingFinished.emit()
    assert _geometry(window)["source"]["shapes"]["box"]["size"] == ["4 cm", "$(2*w)", "1 cm"]
    size.line.setText("4 cm, 2 cm, 1 cm")
    size.line.editingFinished.emit()
    cylinder.trigger()
    form = window.form
    assert form is not None
    for key, text in (("radius", "5 mm"), ("height", "1 cm"), ("origin", "2 cm, 1 cm, 0 cm")):
        editor = form.editor((*SHAPES, "cylinder", key))
        assert editor is not None
        editor.line.setText(text)  # type: ignore[attr-defined]
        editor.line.editingFinished.emit()  # type: ignore[attr-defined]

    _click(window, qtbot, (*SHAPES, "box"))
    _click(window, qtbot, (*SHAPES, "cylinder"), more=True)
    assert window.builder.selection == ((*SHAPES, "box"), (*SHAPES, "cylinder"))
    window.geometry_bar.buttons["difference"].click()
    assert window.selected_path == (*REGIONS, "box")  # the result keeps the name
    window.ask_new_name = lambda _old: "plate"  # type: ignore[method-assign]
    window.model_panel.rename_button.click()
    assert _geometry(window)["source"]["regions"] == {"plate": {"difference": ["box", "cylinder"]}}
    assert window.selected_path == (*REGIONS, "plate")

    preview = _preview(window, qtbot)
    assert len(preview.unnamed_facets()) == 7
    names: list[tuple[str, Proposal]] = []

    def name_it(default: str, proposal: Proposal) -> str:
        names.append((default, proposal))
        return "sleeve"

    window.ask_boundary_name = name_it  # type: ignore[method-assign]
    before = window.document.text
    _pick(window, "cylinder.outer")
    assert names[0][0] == "cylinder_outer" and names[0][1].selector == "cylinder.outer"
    assert _geometry(window)["boundaries"] == ["sleeve"]
    _pick(window, "box.zmax")  # another face, to the same boundary
    named = window.document.text
    assert _geometry(window)["source"]["boundaries"] == {"sleeve": ["cylinder.outer", "box.zmax"]}
    shown = _preview(window, qtbot)
    assert len(shown.unnamed_facets()) == 5
    assert window.errors == []  # type: ignore[attr-defined]

    window.undo()
    assert _geometry(window)["source"]["boundaries"] == {"sleeve": "cylinder.outer"}
    window.undo()
    assert window.document.text == before
    window.redo()
    window.redo()
    assert window.document.text == named
    while window.undo_action.isEnabled():
        window.undo()
    assert window.document.text == start


@needs_gmsh
def test_the_faces_clicked_go_to_the_boundary_shown(window: MainWindow, qtbot: QtBot) -> None:
    window.set_document(ModelDocument(INCLUSION))
    _preview(window, qtbot)
    path = (*BOUNDARIES, "left")
    window.select_path(path)
    form = window.form
    assert form is not None
    editor = form.editor(path)
    assert isinstance(editor, NamesEditor)
    assert "block.ymax" in editor.choices()
    _pick(window, "block.ymax")
    assert window.document.value(path) == ["block.xmin", "block.ymax"]
    _pick(window, "block.ymax")  # a second click takes it out
    assert window.document.value(path) == "block.xmin"
    text = window.document.text
    _pick(window, "block.xmin")  # its only side
    assert "no other side" in window.log.toPlainText()
    _pick(window, "block.xmax")  # of another boundary
    assert "in boundary right" in window.log.toPlainText()
    _pick(window, "disk.outer")  # between the two regions
    assert "between plate and pin: an interface" in window.log.toPlainText()
    assert window.document.text == text
    preview = window.view.preview
    assert preview is not None
    picks = [preview.pick(preview.cells_on([s])[0]) for s in ("block.ymin", "block.ymax")]
    window.view.area_picked.emit(tuple(picks))
    assert window.document.value(path) == ["block.xmin", "block.ymin", "block.ymax"]


@needs_gmsh
def test_what_the_core_finds_shows_where_it_is(window: MainWindow, qtbot: QtBot) -> None:
    window.set_document(ModelDocument(INCLUSION))
    window.select_path(("geometry",))
    assert window.add_shape("annulus")
    preview = _preview(window, qtbot)
    spare = (*SHAPES, "annulus")
    assert [f.path for f in window.findings] == [spare]
    assert "not used by any region" in window.findings[0].message
    assert window.marks[spare] is Severity.WARNING
    row = window.builder.item(spare)
    assert row is not None and "\N{HEAVY MULTIPLICATION X}" not in row.text()
    assert "not used" in row.toolTip()
    assert window.form is not None and "not used" in window.form.banner.text()

    # The view shows it, apart from the regions: there is nothing to name on it.
    cells = preview.cells_named("shapes", "annulus")
    assert cells and window.view.highlighted == cells
    assert len(preview.unnamed_facets()) == 2  # the top and the bottom of the block
    text = window.document.text
    window.select_path(("geometry",))
    assert window.view.pick_cell(cells[0]).shape == "annulus"
    assert "shape annulus, in no region" in window.log.toPlainText()
    assert window.document.text == text

    assert window.remove_from_geometry([spare])
    window.document.set_value((*REGIONS, "plate"), "block")  # now over the pin
    window._document_changed()
    _preview(window, qtbot, ok=False)
    assert "overlap" in window.findings[0].message
    assert window.findings[0].path[:-1] == REGIONS

    window.set_document(ModelDocument(INCLUSION.replace("block.xmax", "[block.xmax, disk.outer]")))
    window.document.set_value((*REGIONS, "plate"), {"intersection": ["block", "disk"]})
    window.document.set_value((*REGIONS, "pin"), {"difference": ["disk", "block"]})
    window._document_changed()
    _preview(window, qtbot, ok=False)
    assert window.findings[0].path[: len(REGIONS)] == REGIONS  # nothing is left of the pin


@needs_gmsh
def test_a_side_that_is_gone_is_told_at_its_boundary(window: MainWindow, qtbot: QtBot) -> None:
    text = INCLUSION.replace("left: block.xmin", "left: [block.xmin, disk.outer]").replace(
        "      pin: disk\n", ""
    )
    text = text.replace("[plate, pin]", "[plate]").replace("center: [2 cm", "center: [9 cm")
    window.set_document(ModelDocument(text))
    _preview(window, qtbot, ok=False)
    assert window.findings[0].path == (*BOUNDARIES, "left")
    assert "disk.outer" in window.findings[0].message
    window.select_path((*BOUNDARIES, "left"))
    assert window.form is not None and (*BOUNDARIES, "left") in window.form.marked


def test_rename_and_remove_from_the_list(window: MainWindow, qtbot: QtBot) -> None:
    window.set_document(ModelDocument(INCLUSION))
    window.show()
    window.select_path(("geometry",))
    _click(window, qtbot, (*SHAPES, "block"))
    assert window.selected_path == (*SHAPES, "block")
    window.ask_new_name = lambda _old: "slab"  # type: ignore[method-assign]
    window.activateWindow()
    window.tree.setFocus()
    qtbot.waitUntil(window.tree.hasFocus)
    qtbot.keyClick(window.tree, Qt.Key.Key_F2)
    assert _geometry(window)["source"]["boundaries"] == {"left": "slab.xmin", "right": "slab.xmax"}
    assert window.builder.selection == ((*SHAPES, "slab"),)
    window.undo()
    assert window.document.text == INCLUSION  # a single step
    window.remove_from_geometry([(*SHAPES, "disk")])
    assert _geometry(window)["regions"] == ["plate"]
    assert "Removed with it: region pin" in window.log.toPlainText()
    window.undo()
    assert window.document.text == INCLUSION


def test_the_order_of_the_selection_is_that_of_the_operands(
    window: MainWindow, qtbot: QtBot
) -> None:
    window.set_document(ModelDocument(INCLUSION))
    window.show()
    window.select_path(("geometry",))
    _click(window, qtbot, (*SHAPES, "disk"))
    _click(window, qtbot, (*SHAPES, "block"), more=True)
    assert window.builder.selection == ((*SHAPES, "disk"), (*SHAPES, "block"))
    union = window.geometry_bar.buttons["union"]
    assert union.isEnabled() and "disk + block" in union.toolTip()
    _click(window, qtbot, (*BOUNDARIES, "left"), more=True)
    assert not union.isEnabled() and "not boundaries" in union.toolTip()


def test_a_refused_operation_changes_nothing(window: MainWindow) -> None:
    spare = "      spare: {primitive: disk, radius: 5 mm}\n    regions:\n"
    text = INCLUSION.replace("    regions:\n", spare)
    window.set_document(ModelDocument(text))
    window.ask_region_name = lambda _default, _op: "pin"  # type: ignore[method-assign]
    assert not window.combine_shapes("difference", [(*SHAPES, "spare"), (*SHAPES, "block")])
    assert "a region pin already" in window.errors[0]  # type: ignore[attr-defined]
    window.ask_new_name = lambda _old: "a.b"  # type: ignore[method-assign]
    assert not window.rename_in_geometry((*SHAPES, "disk"))
    assert window.document.text == text
    assert not window.undo_action.isEnabled()


def test_another_primitive_changes_the_form(window: MainWindow, qtbot: QtBot) -> None:
    window.set_document(ModelDocument(INCLUSION))
    shape = (*SHAPES, "disk")
    window.select_path(shape)
    form = window.form
    assert form is not None
    choice = form.editor((*shape, "primitive"))
    assert isinstance(choice, ChoiceEditor)
    assert choice.items == ("rectangle", "disk", "annulus", "polygon", "profile")
    choice.choose("rectangle")
    qtbot.waitUntil(lambda: window.form is not form)
    assert window.form is not None
    own = {path[len(shape)] for path in window.form.editors}
    assert own - {"rotate", "mirror", "move", "repeat"} == {"primitive", "size", "origin"}
    window.undo()
    assert window.document.text == INCLUSION


def test_several_rows_only_among_the_parts_of_the_geometry(
    window: MainWindow, qtbot: QtBot
) -> None:
    window.set_document(ModelDocument(INCLUSION))
    window.show()
    block, disk, pin = (*SHAPES, "block"), (*SHAPES, "disk"), (*REGIONS, "pin")
    _click(window, qtbot, block)
    _click(window, qtbot, disk, more=True)
    _click(window, qtbot, pin, more=True)
    assert window.builder.selection == (block, disk, pin)
    assert window.selected_path == pin  # the form is of the last one
    assert not window.model_panel.rename_button.isEnabled()
    _click(window, qtbot, pin, more=True)
    _click(window, qtbot, disk, more=True)
    assert window.builder.selection == (block,) and window.selected_path == block
    assert window.model_panel.rename_button.isEnabled()
    _click(window, qtbot, disk, more=True)
    geometry = window.tree.model().index(1, 0)
    assert path_of(geometry.data(PATH_ROLE)) == ("geometry",)
    window.tree.scrollTo(geometry)
    qtbot.mouseClick(
        window.tree.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.ControlModifier,
        window.tree.visualRect(geometry).center(),
    )
    assert window.builder.selection == () and window.selected_path == ("geometry",)
    assert len(window.tree.selectionModel().selectedRows()) == 1
    window.builder.select([disk, block])
    window.select_path(block)
    assert window.builder.selection == (block,)


def test_the_parts_selected_go_together(window: MainWindow, qtbot: QtBot) -> None:
    window.set_document(ModelDocument(INCLUSION))
    window.show()
    _click(window, qtbot, (*BOUNDARIES, "left"))
    _click(window, qtbot, (*BOUNDARIES, "right"), more=True)
    window._fill_tree()  # as after a change: what is selected stays
    assert window.builder.selection == ((*BOUNDARIES, "left"), (*BOUNDARIES, "right"))
    window.model_panel.remove_button.click()
    assert not window.document.value(BOUNDARIES)
    window.undo()
    assert window.document.text == INCLUSION  # a single step


def test_what_a_part_is_made_of_shows_beside_its_name(window: MainWindow) -> None:
    window.set_document(ModelDocument(INCLUSION))

    def beside(path: KeyPath) -> str:
        item = window.builder.item(path)
        assert item is not None
        return str(item.data(BESIDE_ROLE))

    assert beside((*SHAPES, "block")) == "Rectangle"
    assert "disk" in beside((*REGIONS, "plate"))
    assert beside((*BOUNDARIES, "left")) == "block.xmin"


def test_a_geometry_from_a_file_takes_no_shape(window: MainWindow, examples: Path) -> None:
    assert window.open_file(examples / "thermal" / "layered_plate" / "model.yaml")
    window.select_path(("geometry",))
    text = window.document.text
    assert not window.add_shape("box")
    assert "comes from a file" in window.errors[0]  # type: ignore[attr-defined]
    assert window.document.text == text


def test_a_model_looked_at_and_saved_is_the_same_file(
    window: MainWindow, examples: Path, tmp_path: Path
) -> None:
    source = examples / "thermal" / "circuit_board" / "model.yaml"
    file = tmp_path / "model.yaml"
    file.write_bytes(source.read_bytes())
    assert window.open_file(file)
    for node in window.nodes[1].walk() if window.nodes[1].label == "Geometry" else ():
        window.select_path(node.path)
    window.select_path((*SHAPES, "column"))
    assert window.save()
    assert file.read_bytes() == source.read_bytes()
