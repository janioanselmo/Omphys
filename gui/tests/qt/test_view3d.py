"""The 3D view: the preview in the main window, picking by name and by click, new boundaries."""

from __future__ import annotations

import math
import subprocess
import sys
from dataclasses import replace
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QWidget
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.geometry import (
    Pick,
    Preview,
    PreviewOutcome,
    PreviewProblem,
    Proposal,
    declared,
    run_preview,
)
from omphys_gui.model.graphics import GraphicsCheck, check_graphics
from omphys_gui.qt.forms import NamesEditor
from omphys_gui.qt.interfaces import InterfacesDialog
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.view3d import widget
from omphys_gui.view3d.canvas import Canvas
from omphys_gui.view3d.paint import DARK, LIGHT
from omphys_gui.view3d.widget import KIND_ROLE, GeometryView

BOX = "source: {primitive: box, size: [10 cm, 10 cm, 1 cm], sides: {}}"
PREVIEW_TIMEOUT_MS = 180_000


@cache
def gmsh_loads() -> bool:
    """Whether Gmsh loads here (its wheel needs X and OpenGL libraries on Linux)."""
    done = subprocess.run(
        [sys.executable, "-c", "import gmsh"], capture_output=True, timeout=120, check=False
    )
    return done.returncode == 0


_RENDER_PROBE = """
from PySide6.QtWidgets import QApplication
app = QApplication([])
import pyvista
from pyvistaqt import QtInteractor
view = QtInteractor()
view.resize(200, 200)
view.show()
view.add_mesh(pyvista.Cube())
view.render()
import vtk
picker = vtk.vtkCellPicker()
assert picker.Pick(100, 100, 0, view.renderer)
view.close()
"""


@cache
def vtk_renders() -> bool:
    """Whether VTK draws inside Qt here (in a process of its own: a failure may crash it)."""
    try:
        done = subprocess.run(
            [sys.executable, "-c", _RENDER_PROBE], capture_output=True, timeout=120, check=False
        )
    except subprocess.TimeoutExpired:
        return False
    return done.returncode == 0


needs_gmsh = pytest.mark.skipif(not gmsh_loads(), reason="Gmsh does not load here")


def _square() -> Preview:
    return Preview.from_json(
        {
            "dimension": 2,
            "points": [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]],
            "cells": [[0, 1, 2], [0, 2, 3], [0, 1], [1, 2], [2, 3], [3, 0]],
            "cell_dimension": [2, 2, 1, 1, 1, 1],
            "entity": [1, 1, 1, 2, 3, 4],
            "region": [1, 1, 1, 1, 1, 1],
            "boundary": [0, 0, 1, 0, 2, 0],
            "interface": [0, 0, 0, 0, 0, 0],
            "region_tags": {"plate": 1},
            "boundary_tags": {"bottom": 1, "top": 2},
        }
    )


def test_the_list_shows_the_names_and_picks_them(qtbot: QtBot) -> None:
    view = GeometryView(render=False)
    qtbot.addWidget(view)
    picks: list[Pick] = []
    view.picked.connect(picks.append)
    view.show_preview(_square())
    tops = [view.names.topLevelItem(i).text(0) for i in range(view.names.topLevelItemCount())]
    assert tops == ["Regions (1)", "Boundaries (2)", "Interfaces (0)", "Unnamed edges (2)"]
    boundaries = view.names.topLevelItem(1)
    view.names.setCurrentItem(boundaries.child(1))  # selecting highlights
    assert boundaries.child(1).data(0, KIND_ROLE) == ("boundaries", "top")
    assert view.highlighted == (4,)
    assert not picks
    view.names.itemActivated.emit(boundaries.child(1), 0)  # Enter or double-click picks
    assert picks[-1].boundary == "top"
    unnamed = view.names.topLevelItem(3).child(0)
    view.names.itemActivated.emit(unnamed, 0)
    assert (picks[-1].entity, picks[-1].boundary) == (2, "")
    assert view.highlighted == (3,)
    assert "no boundary name" in view.status.text()
    view.highlight_names("regions", ("plate",))
    assert view.highlighted == (0, 1)


def test_too_old_an_opengl_keeps_the_view_off_and_the_list_picking(qtbot: QtBot) -> None:
    """A driver below OpenGL 3.2 (remote desktop, no GPU driver): no VTK window, no crash."""
    old = GraphicsCheck(
        ok=False, reason="the driver offers OpenGL 1.1, GDI Generic", version=(1, 1)
    )
    view = GeometryView(render=True, graphics=old)
    qtbot.addWidget(view)
    picks: list[Pick] = []
    view.picked.connect(picks.append)
    view.show_preview(_square())
    assert not view.rendering
    assert view.plotter is None
    assert view.graphics == old
    assert "OpenGL 1.1, GDI Generic" in view.placeholder.text()
    assert "needs OpenGL 3.2" in view.placeholder.text()
    assert view.status.text().startswith("3D view off:")
    view.names.itemActivated.emit(view.names.topLevelItem(1).child(1), 0)
    assert picks[-1].boundary == "top"
    view.show_preview(_square())  # asked once: the next preview does not ask again
    assert not view.rendering


def test_the_main_window_logs_the_opengl_found(
    qtbot: QtBot, complete_schema: dict[str, Any], examples: Path
) -> None:
    old = GraphicsCheck(ok=False, reason="turned off by OMPHYS_GUI_3D=off")
    main = MainWindow(schema=complete_schema, live_validation=False, graphics=old)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main._previewed(main._preview_generation, PreviewOutcome(_square(), (), 0.1))
    log = main.log.toPlainText()
    assert "No 3D view: turned off by OMPHYS_GUI_3D=off" in log
    assert not main.view.rendering


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any], examples: Path) -> MainWindow:
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    errors: list[str] = []
    main.report_error = errors.append  # type: ignore[method-assign]
    main.errors = errors  # type: ignore[attr-defined]
    return main


def _wait_preview(window: MainWindow, qtbot: QtBot) -> Preview:
    before = window.last_preview
    window.update_preview()
    qtbot.waitUntil(lambda: window.last_preview is not before, timeout=PREVIEW_TIMEOUT_MS)
    outcome = window.last_preview
    assert outcome is not None
    assert outcome.preview is not None, outcome.problems
    return outcome.preview


def test_the_empty_view_says_what_it_waits_for(window: MainWindow, examples: Path) -> None:
    asked: list[object] = []
    window._previewer.request = lambda *args, **more: asked.append(args)  # type: ignore[method-assign]
    text = window.view.placeholder.text
    assert "once the model has a geometry source" in text()
    window.update_preview()
    assert "no geometry yet" in text() and not asked
    assert window.open_file(examples / "bio" / "muscle_slab" / "model.yaml")
    window.update_preview()
    assert asked and text() == "Building the geometry preview..."
    problem = PreviewProblem("no such side", ("geometry",))
    window._previewed(window._preview_generation, PreviewOutcome(None, (problem,), 0.1))
    assert "no such side" in text() and text() == window.view.status.text()


def test_another_model_shows_nothing_of_the_one_before(
    window: MainWindow, examples: Path, qtbot: QtBot
) -> None:
    asked: list[object] = []
    window._previewer.request = lambda *args, **more: asked.append(args)  # type: ignore[method-assign]
    assert window.open_file(examples / "bio" / "muscle_slab" / "model.yaml")
    window.update_preview()
    late = window._preview_generation
    window._previewed(late, PreviewOutcome(_square(), (), 0.1))
    assert window.view.preview is not None

    window.document.set_value(("geometry", "source", "size"), ["4 cm"])  # the same model
    window._document_changed()
    window.update_preview()
    assert window.view.preview is not None, "the shape stays while its new preview is made"

    late = window._preview_generation
    window.auto_preview = True
    assert window.open_file(examples / "thermal" / "steel_wall" / "model.yaml")
    assert window.view.preview is None and window.last_preview is None
    assert window.view.names.topLevelItemCount() == 0
    assert window.view.placeholder.text() == "Building the geometry preview..."
    window._previewed(late, PreviewOutcome(_square(), (), 0.1))  # that of the other, late
    assert window.view.preview is None


def test_a_cleared_canvas_has_its_text_in_place_of_the_drawing(qtbot: QtBot) -> None:
    parent = QWidget()
    qtbot.addWidget(parent)
    canvas = Canvas(parent, name="view", hint="nothing yet", without="", render=False)
    canvas.plotter = QWidget(canvas)  # the window of VTK
    canvas.placeholder.hide()
    canvas.cover(on=True)
    assert not canvas.placeholder.isHidden() and canvas.plotter.isHidden()
    canvas.cover(on=False)
    assert canvas.placeholder.isHidden() and not canvas.plotter.isHidden()
    canvas.plotter = None


def test_a_view_that_cannot_draw_keeps_saying_why(qtbot: QtBot) -> None:
    view = GeometryView(render=True, graphics=GraphicsCheck(ok=False, reason="no driver"))
    qtbot.addWidget(view)
    view.show_preview(_square())
    view.show_state("Building the geometry preview...")
    assert "no driver" in view.placeholder.text()
    assert view.status.text() == "Building the geometry preview..."


def _names_editor(window: MainWindow, picks: str) -> NamesEditor:
    form = window.form
    assert form is not None
    editor = next(
        e for e in form.editors.values() if isinstance(e, NamesEditor) and e.spec.picks == picks
    )
    return editor


@needs_gmsh
def test_a_pick_fills_the_condition_and_an_unnamed_face_gets_a_boundary(
    window: MainWindow, qtbot: QtBot, examples: Path, tmp_path: Path
) -> None:
    """ADR 0036, PR 9: pick a face of an example's CAD file and get its boundary."""
    source = examples / "thermal" / "layered_plate"
    for name in ("model.yaml", "layers.step"):
        (tmp_path / name).write_bytes((source / name).read_bytes())
    assert window.open_file(tmp_path / "model.yaml")
    preview = _wait_preview(window, qtbot)
    assert window.view.names.topLevelItemCount() == 5  # and unnamed faces, regions that touch

    window.select_path(("physics", "heat", "boundary_conditions", 0))
    condition = ("physics", "heat", "boundary_conditions", 0, "boundaries")
    assert window.document.value(condition) == "heated"
    assert window.view.highlighted == preview.cells_named("boundaries", "heated")
    cooled = preview.cells_named("boundaries", "cooled")[0]
    window.view.pick_cell(cooled)
    assert list(window.document.value(condition)) == ["heated", "cooled"]
    window.view.pick_cell(cooled)  # a second pick takes it out
    assert window.document.value(condition) == "heated"

    side = next(e for e in preview.unnamed_facets() if e not in (6,))  # 6: the interface
    asked: list[tuple[str, Proposal]] = []

    def name_it(default: str, proposal: Proposal) -> str:
        asked.append((default, proposal))
        return "side"

    window.ask_boundary_name = name_it  # type: ignore[method-assign]
    window.view.pick_cell(preview.cells_of_entity(side, 2)[0])
    assert asked[0][0] == f"face_{side}"
    assert asked[0][1].ok
    assert "side" in window.document.value(("geometry", "boundaries"))
    assert window.document.value(("geometry", "source", "boundaries", "side")) is not None
    assert list(window.document.value(condition)) == ["heated", "side"]
    assert "side" in window.yaml_editor.toPlainText()
    again = _wait_preview(window, qtbot)
    assert {again.pick(c).boundary for c in again.cells_of_entity(side, 2)} == {"side"}

    window.select_path(("materials", "insulation"))
    regions = ("materials", "insulation", "regions")
    window.view.activate("regions", "plate")  # from the list: the region's name
    assert list(window.document.value(regions)) == ["insulation", "plate"]
    window.view.pick_cell(again.cells_named("boundaries", "cooled")[0])  # a face of insulation
    assert window.document.value(regions) == "plate"
    interface = again.cells_of_entity(6, 2)[0]
    window.select_path(("physics", "heat", "boundary_conditions", 0))
    window.view.pick_cell(interface)  # between two solids: no boundary is made
    assert list(window.document.value(condition)) == ["heated", "side"]


@needs_gmsh
def test_import_a_cad_file_and_build_another(
    window: MainWindow, qtbot: QtBot, examples: Path, tmp_path: Path
) -> None:
    source = examples / "thermal" / "layered_plate"
    (tmp_path / "parts").mkdir()
    (tmp_path / "parts" / "layers.step").write_bytes((source / "layers.step").read_bytes())
    (tmp_path / "model.yaml").write_bytes((source / "model.yaml").read_bytes())
    assert window.open_file(tmp_path / "model.yaml")
    window.ask_geometry_path = lambda: tmp_path / "parts" / "layers.step"  # type: ignore[method-assign]
    assert window.import_geometry()
    assert window.document.value(("geometry", "source", "cad")) == "parts/layers.step"
    # Another CAD file keeps the names' mapping (and its comments).
    assert window.document.value(("geometry", "source", "regions", "plate")) == "AluminiumPlate"
    assert "# CAD solid name" in window.document.text
    assert window.selected_path == ("geometry",)  # the node that holds the source
    preview = _wait_preview(window, qtbot)
    assert preview.source_kind == "cad"
    assert len(preview.inventory) == 13

    actions = {action.data(): action for action in window.geometry_bar.create_menu.actions()}
    assert window.geometry_bar.buttons["create"].isEnabled()
    assert window.import_action.isEnabled() and not actions["box"].isEnabled()
    before = window.document.text
    window.restart_action.trigger()
    assert window.document.value(("geometry", "source")) is None
    assert window.document.value(("geometry", "regions")) is not None
    assert window.restart_action not in window.geometry_bar.create_menu.actions()
    assert window.add_shape("box")
    assert window.document.value(("geometry", "source", "shapes", "box", "primitive")) == "box"
    window.undo()
    window.undo()
    assert window.document.text == before
    assert not window.import_geometry(tmp_path / "part.obj")


def test_without_a_source_the_view_says_what_to_do(window: MainWindow) -> None:
    window.set_document(ModelDocument("schema_version: 1\ngeometry: {space: 3d}\n"))
    window.update_preview()
    assert "no geometry yet" in window.view.status.text()


@needs_gmsh
def test_a_model_that_does_not_validate_says_why_there_is_no_preview(
    window: MainWindow, qtbot: QtBot
) -> None:
    window.set_document(ModelDocument(f"schema_version: 1\ngeometry: {{space: 3d, {BOX}}}\n"))
    before = window.last_preview
    window.update_preview()
    qtbot.waitUntil(lambda: window.last_preview is not before, timeout=PREVIEW_TIMEOUT_MS)
    assert window.last_preview is not None
    assert not window.last_preview.ok
    assert window.last_preview.geometry_only
    assert "geometry must validate" in window.view.status.text()
    assert "regions" in window.view.status.text()


@needs_gmsh
def test_a_model_that_does_not_validate_shows_its_geometry(
    window: MainWindow, qtbot: QtBot
) -> None:
    """ADR 0036, addendum of 2026-12-13: no physics or study yet, and the view shows the box."""
    window.set_document(
        ModelDocument(
            f"schema_version: 1\nname: draft\ngeometry: {{space: 3d, regions: [block], {BOX}}}\n"
        )
    )
    before = window.last_preview
    window.update_preview()
    qtbot.waitUntil(lambda: window.last_preview is not before, timeout=PREVIEW_TIMEOUT_MS)
    outcome = window.last_preview
    assert outcome is not None and outcome.ok, outcome.problems if outcome else None
    assert outcome.geometry_only
    assert "geometry only" in window.view.status.text()


@needs_gmsh
def test_a_problem_of_the_geometry_shows_among_the_problems(
    window: MainWindow, qtbot: QtBot
) -> None:
    text = (
        "schema_version: 1\nname: plate\ngeometry:\n  space: 2d\n  regions: [plate]\n"
        "  boundaries: [hot]\n  source:\n    primitive: rectangle\n    size: [1 m, 1 m]\n"
        "    sides:\n      hot: top\n"
    )
    window.set_document(ModelDocument(text))
    window.update_preview()
    qtbot.waitUntil(lambda: bool(window.problems.rows), timeout=PREVIEW_TIMEOUT_MS)
    row = next(r for r in window.problems.rows if "side top" in r.message)
    assert (row.severity, row.path, row.line) == (
        "error",
        ("geometry", "source", "sides", "hot"),
        11,
    )
    window.yaml_editor.setPlainText("# a comment\n" + text)  # the line moves with the text
    window.refresh()
    window._show_findings(())
    moved = next(r for r in window.problems.rows if "side top" in r.message)
    assert moved.line == 12
    window.go_to_problem(moved)
    assert window.selected_path == ("geometry",)
    assert window.yaml_editor.textCursor().blockNumber() == 11
    window.yaml_editor.setPlainText(text.replace("hot: top", "hot: ymax"))
    window.refresh()  # another geometry: what was wrong with the one before is gone
    window._show_findings(())
    assert not window.problems.rows


@needs_gmsh
def test_the_regions_that_touch_get_an_interface(
    window: MainWindow, qtbot: QtBot, examples: Path, tmp_path: Path
) -> None:
    window.name_interfaces()
    assert "F6" in window.errors[-1]  # type: ignore[attr-defined]
    source = examples / "thermal" / "layered_plate"
    for name in ("model.yaml", "layers.step"):
        (tmp_path / name).write_bytes((source / name).read_bytes())
    assert window.open_file(tmp_path / "model.yaml")
    preview = _wait_preview(window, qtbot)
    group = window.view.names.topLevelItem(4)
    assert group is not None
    item = group.child(0)
    assert item.text(0) == "plate | insulation"
    window.view.names.setCurrentItem(item)
    assert window.view.highlighted == preview.cells_of_entity(6, 2)

    def answer(
        pairs: list[tuple[str, str]], taken: list[str], marked: list[tuple[str, str]]
    ) -> list[tuple[str, tuple[str, str]]]:
        dialog = InterfacesDialog(pairs, taken, marked)
        qtbot.addWidget(dialog)
        name = dialog.table.item(0, 0)
        assert name is not None
        assert dialog.interfaces() == [("plate_insulation", ("plate", "insulation"))]
        name.setText("joint")
        return dialog.interfaces()

    window.ask_interfaces = answer  # type: ignore[method-assign, assignment]
    window.view.names.itemActivated.emit(item, 0)
    assert declared(window.document, "interfaces") == ("joint",)
    assert "joint: {between: [plate, insulation]}" in window.yaml_editor.toPlainText()
    assert not window.name_interfaces()  # named since, also before the next preview
    assert "No regions" in window.errors[-1]  # type: ignore[attr-defined]


@needs_gmsh
@pytest.mark.skipif(not vtk_renders(), reason="VTK cannot draw in Qt here (no OpenGL)")
def test_a_click_on_the_view_picks_the_face_under_the_mouse(
    qtbot: QtBot, complete_schema: dict[str, Any], examples: Path
) -> None:
    ok = GraphicsCheck(ok=True, reason="vtk_renders() drew in Qt")
    main = MainWindow(schema=complete_schema, live_validation=False, graphics=ok)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.resize(1200, 800)
    main.show()
    assert main.open_file(examples / "thermal" / "layered_plate" / "model.yaml")
    preview = _wait_preview(main, qtbot)
    assert main.view.rendering
    scene = main.view.scene
    cooled = preview.cells_named("boundaries", "cooled")  # the top face, seen from above
    corners = [preview.points[i] for i in preview.cells[cooled[len(cooled) // 2]]]
    centre = [sum(p[a] for p in corners) / 3 for a in range(3)]
    x, y = scene.display_point(centre)
    picked: list[Pick] = []
    main.view.picked.connect(picked.append)
    pick = main.view.pick_at(x, y)
    assert pick is not None
    assert pick.boundary == "cooled"
    assert picked == [pick]
    assert main.view.highlighted == preview.cells_of_entity(pick.entity, 2)
    main.view.color_box.setCurrentIndex(main.view.color_box.findData("boundaries"))
    assert scene.color_by == "boundaries"
    main.close()


@needs_gmsh
@pytest.mark.skipif(not vtk_renders(), reason="VTK cannot draw in Qt here (no OpenGL)")
def test_a_rectangle_adds_the_faces_seen_inside(
    qtbot: QtBot, complete_schema: dict[str, Any], examples: Path
) -> None:
    ok = GraphicsCheck(ok=True, reason="vtk_renders() drew in Qt")
    main = MainWindow(schema=complete_schema, live_validation=False, graphics=ok)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.show()
    assert main.open_file(examples / "thermal" / "layered_plate" / "model.yaml")
    _wait_preview(main, qtbot)
    if min(main.view.plotter.render_window.GetSize()) < 50:
        main.close()
        pytest.skip("the VTK window has no pixels on this Qt platform")
    # The button makes a drag draw one instead of turning the view.
    main.select_path(("physics", "heat", "boundary_conditions", 0))
    condition = ("physics", "heat", "boundary_conditions", 0, "boundaries")
    assert main.document.value(condition) == "heated"
    areas: list[tuple[Pick, ...]] = []
    main.view.area_picked.connect(areas.append)
    interactor = main.view.plotter.iren.interactor
    turning = interactor.GetInteractorStyle()
    camera = main.view.plotter.camera_position
    width, height = main.view.plotter.render_window.GetSize()

    def drag(start: tuple[int, int], end: tuple[int, int]) -> None:
        interactor.SetEventInformation(*start, 0, 0, chr(0), 0, None)
        interactor.InvokeEvent("LeftButtonPressEvent")
        interactor.SetEventInformation(*end, 0, 0, chr(0), 0, None)
        interactor.InvokeEvent("MouseMoveEvent")
        interactor.InvokeEvent("LeftButtonReleaseEvent")

    main.view.rectangle_button.setChecked(True)
    drag((2, 2), (width - 3, height - 3))
    assert main.view.plotter.camera_position == camera
    (area,) = areas
    names = {p.boundary for p in area}
    assert "cooled" in names  # seen from above
    assert "heated" not in names  # underneath: hidden
    assert 6 not in {p.entity for p in area}  # the face between the plates
    assert len(area) == 5  # the top and two sides of each plate
    assert list(main.document.value(condition)) == ["heated", "cooled"]
    drag((2, 2), (2 + width // 10, 2 + height // 10))  # nothing wholly inside
    assert len(areas) == 1
    main.view.rectangle_button.setChecked(False)
    assert interactor.GetInteractorStyle() is turning
    main.close()


@needs_gmsh
@pytest.mark.skipif(not vtk_renders(), reason="VTK cannot draw in Qt here (no OpenGL)")
def test_a_click_on_a_face_of_shapes_names_its_side(
    qtbot: QtBot, complete_schema: dict[str, Any]
) -> None:
    """ADR 0066: the top of a drilled block, seen from above, has no name until it is clicked."""
    ok = GraphicsCheck(ok=True, reason="vtk_renders() drew in Qt")
    main = MainWindow(schema=complete_schema, live_validation=False, graphics=ok)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.resize(1200, 800)
    main.show()
    main.set_document(
        ModelDocument(
            "schema_version: 1\nname: drilled\ngeometry:\n  space: 3d\n  regions: [body]\n"
            "  boundaries: []\n  source:\n    shapes:\n"
            "      block: {primitive: box, size: [4 cm, 4 cm, 1 cm]}\n"
            "      hole: {primitive: cylinder, radius: 5 mm, height: 1 cm,"
            " origin: [2 cm, 2 cm, 0 cm]}\n"
            "    regions: {body: {difference: [block, hole]}}\n    boundaries: {}\n"
        )
    )
    preview = _wait_preview(main, qtbot)
    main.select_path(("geometry",))
    asked: list[str] = []

    def name_it(default: str, _proposal: Proposal) -> str:
        asked.append(default)
        return "top"

    main.ask_boundary_name = name_it  # type: ignore[method-assign]
    [top] = [f for f in preview.faces if f.sides == ("block.zmax",)]
    cells = preview.cells_of_entity(top.entity, 2)
    corners = [preview.points[i] for i in preview.cells[cells[0]]]
    x, y = main.view.scene.display_point([sum(p[a] for p in corners) / 3 for a in range(3)])
    pick = main.view.pick_at(x, y)
    assert pick is not None and pick.sides == ("block.zmax",)
    assert asked == ["block_zmax"]
    where = ("geometry", "source", "boundaries", "top")
    assert main.document.value(where) == "block.zmax"
    main.close()


@pytest.mark.skipif(not vtk_renders(), reason="VTK cannot draw in Qt here (no OpenGL)")
def test_a_shape_in_no_region_is_drawn_and_picked_apart() -> None:
    """ADR 0066: a click takes the shape in front; a rectangle, the face it covers."""
    if not check_graphics().ok:
        pytest.skip("VTK cannot draw here (no OpenGL)")
    import pyvista as pv

    from omphys_gui.view3d.scene import UNUSED_ACTOR, Scene

    def square(z: float, low: float) -> list[list[float]]:
        return [[low, low, z], [4, low, z], [4, 4, z], [low, 4, z]]

    data = {
        "dimension": 3,
        "points": [*square(0, 0), *square(2, 0.5)],
        "cells": [[4, 5, 6], [0, 1, 2], [4, 6, 7], [0, 2, 3]],  # not in any order
        "cell_dimension": [2] * 4,
        "entity": [2, 1, 2, 1],
        "region": [0, 1, 0, 1],
        "boundary": [0] * 4,
        "interface": [0] * 4,
        "region_tags": {"body": 1},
        "unused": {"lid": [2]},
    }
    preview = Preview.from_json(data)
    plotter = pv.Plotter(off_screen=True, window_size=(300, 300))
    scene = Scene(plotter)
    scene.show(preview)
    plotter.view_xy()
    plotter.show(auto_close=False, interactive=False)
    assert UNUSED_ACTOR in plotter.actors
    lid, body = scene.display_point((3, 2, 2)), scene.display_point((0.1, 2, 0))
    assert scene.pick_at(*lid) == 0
    assert scene.pick_at(*body) == 3
    corners = scene.display_point((-1, -1, 0)), scene.display_point((5, 5, 0))
    assert scene.facets_in(*corners[0], *corners[1]) == (1,)
    scene.show(Preview.from_json({**data, "unused": {}}))
    assert UNUSED_ACTOR not in plotter.actors
    plotter.close()


@needs_gmsh
@pytest.mark.skipif(not vtk_renders(), reason="VTK cannot draw in Qt here (no OpenGL)")
def test_a_click_tells_the_copies_apart(tmp_path: Path) -> None:
    """Four pins standing on a plate, seen from above: each click gives the pin under it."""
    if not check_graphics().ok:
        pytest.skip("VTK cannot draw here (no OpenGL)")
    import pyvista as pv

    from omphys_gui.view3d.scene import Scene

    text = (
        "schema_version: 1\nname: pins\ngeometry:\n  space: 3d\n  regions: [plate]\n"
        "  boundaries: []\n  source:\n    shapes:\n"
        "      block: {primitive: box, size: [8 cm, 2 cm, 1 cm]}\n"
        "      pin: {primitive: cylinder, radius: 3 mm, height: 3 cm,"
        " origin: [1 cm, 1 cm, 0 cm], repeat: {count: 4, step: [2 cm, 0 cm, 0 cm]}}\n"
        "    regions: {plate: {union: [block, pin]}}\n    boundaries: {}\n"
    )
    outcome = run_preview(text, None, tmp_path, saved=False)
    preview = outcome.preview
    assert preview is not None, outcome.problems
    plotter = pv.Plotter(off_screen=True, window_size=(800, 400))
    scene = Scene(plotter)
    scene.show(preview)
    plotter.view_xy()
    plotter.show(auto_close=False, interactive=False)

    def click(x: float, y: float, z: float) -> tuple[str, ...]:
        cell = scene.pick_at(*scene.display_point((x, y, z)))
        assert cell is not None
        return preview.pick(cell).sides

    centres = (0.01, 0.03, 0.05, 0.07)
    tops = [click(x, 0.01, 0.03) for x in centres]
    assert tops == [(f"pin[{copy}].top",) for copy in (1, 2, 3, 4)]
    scene.hide(preview.cells_only_of(["block"]))
    assert [click(x, 0.01, 0.03) for x in centres] == tops
    assert scene.pick_at(*scene.display_point((0.02, 0.01, 0.01))) is None  # between two pins
    scene.hide(preview.cells_only_of(["pin"]))
    assert click(0.02, 0.01, 0.01) == ("block.zmax",)
    plotter.close()


@pytest.mark.skipif(not vtk_renders(), reason="VTK cannot draw in Qt here (no OpenGL)")
def test_hidden_cells_are_not_drawn_nor_picked() -> None:
    if not check_graphics().ok:
        pytest.skip("VTK cannot draw here (no OpenGL)")
    import pyvista as pv

    from omphys_gui.view3d.scene import MESH_ACTOR, UNUSED_ACTOR, Scene

    def square(z: float) -> list[list[float]]:
        return [[0, 0, z], [4, 0, z], [4, 4, z], [0, 4, z]]

    preview = Preview.from_json(
        {
            "dimension": 3,
            "points": [*square(0), *square(1), *square(2)],
            "cells": [[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7], [8, 9, 10], [8, 10, 11]],
            "cell_dimension": [2] * 6,
            "entity": [1, 1, 2, 2, 3, 3],
            "region": [1, 1, 1, 1, 0, 0],
            "boundary": [0] * 6,
            "interface": [0] * 6,
            "region_tags": {"body": 1},
            "faces": [
                {"entity": 1, "sides": ["low.zmin"], "regions": ["body"]},
                {"entity": 2, "sides": ["high.zmax"], "regions": ["body"]},
            ],
            "unused": {"lid": [3]},
        }
    )
    plotter = pv.Plotter(off_screen=True, window_size=(300, 300))
    scene = Scene(plotter)
    scene.show(preview)
    plotter.view_xy()
    plotter.show(auto_close=False, interactive=False)
    place = scene.display_point((3, 1, 0))
    corners = (*scene.display_point((-1, -1, 0)), *scene.display_point((5, 5, 0)))
    assert (scene.pick_at(*place), scene.facets_in(*corners)) == (4, (2,))
    scene.hide(preview.cells_only_of(["lid"]))
    assert UNUSED_ACTOR not in plotter.actors
    assert scene.pick_at(*place) == 2
    scene.hide(preview.cells_only_of(["lid", "high"]))
    assert (scene.pick_at(*place), scene.facets_in(*corners)) == (0, (1,))
    scene.hide(preview.cells_only_of(["low", "high"]))
    assert MESH_ACTOR not in plotter.actors
    assert (scene.pick_at(*place), scene.facets_in(*corners)) == (4, ())
    scene.hide(range(6))
    assert scene.pick_at(*place) is None
    scene.recolor("boundaries")
    scene.hide(())
    assert scene.pick_at(*place) == 4
    plotter.close()


def _fine_square(cells: int) -> Preview:
    """Return the face of a body, of two triangles for each of ``cells`` by ``cells`` squares."""
    side = cells + 1
    corners = [j * side + i for j in range(cells) for i in range(cells)]
    triangles = [
        triangle
        for c in corners
        for triangle in ([c, c + 1, c + side + 1], [c, c + side + 1, c + side])
    ]
    data = {
        "dimension": 3,
        "points": [[i, j, 0] for j in range(side) for i in range(side)],
        "cells": triangles,
        "cell_dimension": [2] * len(triangles),
        "entity": [1] * len(triangles),
        "region": [1] * len(triangles),
        "boundary": [0] * len(triangles),
        "interface": [0] * len(triangles),
        "region_tags": {"body": 1},
    }
    return Preview.from_json(data)


def test_a_fine_mesh_lets_the_colour_of_the_region_show() -> None:
    """With its thick solid lines a bar with a fine mesh was grey."""
    if not check_graphics().ok:
        pytest.skip("VTK cannot draw here (no OpenGL)")
    import pyvista as pv

    from omphys_gui.view3d.scene import MESH_ACTOR, Scene

    plotter = pv.Plotter(off_screen=True, window_size=(300, 300))
    scene = Scene(plotter)
    scene.show(_fine_square(40))
    plotter.view_xy()

    def blue() -> int:  # the pixels in the colour of the region
        pixels = plotter.screenshot(None, return_img=True)[..., :3].astype(int)
        return int((pixels[..., 2] - pixels[..., 0] > 50).sum())

    with_lines = blue()
    plotter.actors[MESH_ACTOR].prop.show_edges = False
    without = blue()
    plotter.close()
    assert with_lines > 0.9 * without > 0


def test_the_drawing_takes_the_colours_of_the_theme() -> None:
    if not check_graphics().ok:
        pytest.skip("VTK cannot draw here (no OpenGL)")
    import pyvista as pv

    from omphys_gui.view3d.scene import OUTLINE_ACTOR, Scene

    plotter = pv.Plotter(off_screen=True, window_size=(300, 300))
    scene = Scene(plotter)
    scene.show(_fine_square(2))
    assert plotter.background_color == "white"
    assert plotter.actors[OUTLINE_ACTOR].prop.color == "black"
    scene.repaint(DARK)
    assert plotter.background_color == DARK.paper
    assert plotter.actors[OUTLINE_ACTOR].prop.color == "white"
    plotter.close()


@pytest.mark.parametrize("dimension", [2, 3])
def test_a_region_has_the_colour_of_its_place_in_the_list(dimension: int) -> None:
    """Also seen from the side, where the light once left a dark red almost black."""
    if not check_graphics().ok:
        pytest.skip("VTK cannot draw here (no OpenGL)")
    import numpy as np
    import pyvista as pv

    from omphys_gui.view3d.scene import Scene

    data = {
        "dimension": dimension,
        "points": [[0, 0, 0], [4, 0, 0], [4, 4, 0], [0, 4, 0]],
        "cells": [[0, 1, 2], [0, 2, 3]],
        "cell_dimension": [2, 2],
        "entity": [1, 1],
        "region": [2, 2],
        "boundary": [0, 0],
        "interface": [0, 0],
        "region_tags": {"a": 1, "b": 2},
    }
    plotter = pv.Plotter(off_screen=True, window_size=(300, 300))
    Scene(plotter).show(Preview.from_json(data))
    if dimension == 3:
        plotter.view_vector((1, 0, 0.3))
    pixels = plotter.screenshot(None, return_img=True)[..., :3].reshape(-1, 3)
    plotter.close()
    named = np.array(pv.Color(LIGHT.names[1]).int_rgb[:3])
    kinds, counts = np.unique(pixels[(pixels < 250).any(axis=1)], axis=0, return_counts=True)
    seen = kinds[counts.argmax()]
    if dimension == 2:
        assert np.abs(seen - named).max() <= 2
    else:
        assert seen[0] > 0.5 * named[0] and seen[1:].max() < 0.3 * seen[0]


@pytest.mark.parametrize("dimension", [1, 2])
def test_the_cells_of_a_mesh_are_seen_in_a_flat_model(dimension: int) -> None:
    if not check_graphics().ok:
        pytest.skip("VTK cannot draw here (no OpenGL)")
    import numpy as np
    import pyvista as pv

    from omphys_gui.view3d.scene import CELLS_ACTOR, Scene

    drawn = _square()
    if dimension == 1:
        drawn = replace(
            drawn,
            dimension=1,
            points=((0, 0, 0), (1, 0, 0), (2, 0, 0)),
            cells=((0, 1), (1, 2)),
            cell_dimension=(1, 1),
            entity=(1, 1),
            region=(1, 1),
            boundary=(0, 0),
            interface=(0, 0),
        )
    plotter = pv.Plotter(off_screen=True, window_size=(120, 120))
    scene = Scene(plotter, LIGHT)
    scene.show(drawn)
    assert CELLS_ACTOR not in plotter.actors  # the coarse triangles of a preview are not the mesh
    scene.show(replace(drawn, is_mesh=True))
    assert CELLS_ACTOR in plotter.actors
    seen = np.asarray(plotter.screenshot(return_img=True))[..., :3]
    assert (seen.max(axis=2) < 90).any()  # ink over the colour of the region
    scene.show(drawn)
    assert CELLS_ACTOR not in plotter.actors
    plotter.close()


def test_a_face_chosen_is_coloured_whole_and_without_its_mesh() -> None:
    if not check_graphics().ok:
        pytest.skip("VTK cannot draw here (no OpenGL)")
    import pyvista as pv

    from omphys_gui.view3d.scene import HIGHLIGHT_ACTOR, HIGHLIGHT_LINE_ACTOR, MESH_ACTOR, Scene

    plotter = pv.Plotter(off_screen=True, window_size=(300, 300))
    scene = Scene(plotter, mesh_lines=False)
    preview = _fine_square(10)
    scene.show(preview)
    plotter.view_xy()
    assert not plotter.actors[MESH_ACTOR].prop.show_edges

    def reddish() -> int:
        pixels = plotter.screenshot(None, return_img=True)[..., :3].astype(int)
        return int((pixels[..., 0] - pixels[..., 1] > 60).sum())

    assert reddish() == 0
    scene.highlight(range(len(preview.cells)))
    drawn = plotter.screenshot(None, return_img=True)[..., :3]
    assert reddish() > 0.95 * (drawn.min(axis=2) < 250).sum()
    assert plotter.actors[HIGHLIGHT_LINE_ACTOR].mapper.dataset.n_cells == 40  # its four sides
    scene.show_mesh_lines(True)
    assert plotter.actors[MESH_ACTOR].prop.show_edges and HIGHLIGHT_ACTOR in plotter.actors
    scene.highlight(())
    assert not {HIGHLIGHT_ACTOR, HIGHLIGHT_LINE_ACTOR} & set(plotter.actors)
    plotter.close()


def test_the_axes_and_the_scale_follow_the_camera() -> None:
    if not check_graphics().ok:
        pytest.skip("VTK cannot draw here (no OpenGL)")
    import pyvista as pv

    from omphys_gui.view3d.compass import Compass
    from omphys_gui.view3d.scene import Scene

    plotter = pv.Plotter(off_screen=True, window_size=(500, 500))
    scene = Scene(plotter)
    scene.show(_fine_square(4))
    scene.plotter.view_xy()
    scene.frame()
    compass = Compass(plotter)
    before = plotter.screenshot(None, return_img=True).copy()
    compass.show(("x", "y", "z"), LIGHT, turns=True)
    plotter.render()
    after = plotter.screenshot(None, return_img=True)
    changed = (before != after).any(axis=2)
    assert changed[300:, :200].any() and changed[300:, 300:].any()
    assert not changed[:300].any()  # each in its corner of the foot

    (x, y), (_, over), _ = compass._tips
    assert compass.axis_at(x, y) == 0 and compass.axis_at(x, over) is None
    half = plotter.camera.distance * math.tan(math.radians(plotter.camera.view_angle / 2))
    size, unit = compass.length.split()
    long = float(size) * {"m": 1.0, "mm": 1e-3}[unit] / (2 * half / 500)  # in pixels
    pixel = compass._pixel()
    assert 0.35 * 110 * pixel < long <= 110 * pixel + 1e-6
    plotter.camera.zoom(10)
    plotter.render()
    assert compass.length != f"{size} {unit}"

    compass.look(0)
    assert plotter.camera.direction == pytest.approx((-1, 0, 0))
    compass.look(0)  # from the other end
    assert plotter.camera.direction == pytest.approx((1, 0, 0))
    scene.frame()
    assert plotter.camera.direction == pytest.approx((1, 0, 0))
    assert plotter.camera.view_angle == pytest.approx(30)
    compass.show(("r", "z"), LIGHT, turns=False)
    plotter.render()
    assert len(compass._tips) == 2 and compass.axis_at(*compass._tips[0]) is None
    compass.close()
    plotter.render()
    assert (plotter.screenshot(None, return_img=True)[340:, :100] == 255).all()
    plotter.close()


def test_the_keys_of_the_view_are_letters_elsewhere(window: MainWindow) -> None:
    for view in (window.view, window.results_view):
        assert [key.key().toString() for key in view.framing.keys] == ["F", "X", "Y", "Z"]
        assert {key.context() for key in view.framing.keys} == {
            Qt.ShortcutContext.WidgetWithChildrenShortcut
        }
        assert all(key.parent() is view.canvas for key in view.framing.keys)
        assert not view.framing.button.isEnabled()  # nothing is drawn
        view.framing.frame()
        view.framing.look(0)
    assert list(window.view.axis_names()) == ["x", "y", "z"]
    window.new_model("2d")
    assert list(window.view.axis_names()) == ["x", "y"]


def test_a_click_on_an_axis_looks_along_it_and_picks_nothing(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not check_graphics().ok:
        pytest.skip("VTK cannot draw here (no OpenGL)")
    import pyvista as pv

    def draw(canvas: Canvas) -> Any:
        if canvas.plotter is None:
            canvas.plotter = pv.Plotter(off_screen=True, window_size=(500, 400))
        return canvas.plotter

    monkeypatch.setattr(Canvas, "open", draw)
    view = GeometryView(graphics=GraphicsCheck(ok=True, reason="drawn in memory"))
    qtbot.addWidget(view)
    view.show_preview(_fine_square(4))
    view.plotter.screenshot(None, return_img=True)  # the first drawing in memory
    picked: list[object] = []
    view.picked.connect(picked.append)
    interactor = view.plotter.iren.interactor

    def click(x: float, y: float) -> None:
        interactor.SetEventInformation(round(x), round(y), 0, 0, chr(0), 0, None)
        for name in ("MouseMoveEvent", "LeftButtonPressEvent", "LeftButtonReleaseEvent"):
            interactor.InvokeEvent(name)
        assert interactor.GetInteractorStyle().GetState() == 0, "the camera is let go"

    assert view.framing.button.isEnabled()
    click(*view.framing.compass._tips[0])
    assert view.plotter.camera.direction == pytest.approx((-1, 0, 0)) and not picked
    view.framing.look(2)
    assert view.plotter.camera.direction == pytest.approx((0, 0, -1))
    click(250, 200)  # the body, in the middle
    assert len(picked) == 1
    view.plotter.camera.zoom(5)
    view.framing.button.click()
    assert view.plotter.camera.view_angle == pytest.approx(30)
    view.clear()
    assert not view.framing.button.isEnabled()
    view.close_view()


def test_the_names_fold_into_a_line_and_the_choice_stays(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    file = str(tmp_path / "view.ini")
    monkeypatch.setattr(widget, "QSettings", lambda: QSettings(file, QSettings.Format.IniFormat))
    view = GeometryView(render=False)
    qtbot.addWidget(view)
    assert view.names.isHidden() and not view.names_button.isChecked()
    view.names_button.click()
    assert not view.names.isHidden()
    again = GeometryView(render=False)
    qtbot.addWidget(again)
    assert not again.names.isHidden()
    again.names_button.click()
    assert again.names.isHidden()
