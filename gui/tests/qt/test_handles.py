"""Moving and turning a shape with the mouse, by the events of the VTK window (ADR 0066)."""

from __future__ import annotations

from typing import Any

import pytest
from pytestqt.qtbot import QtBot

from omphys_gui.model.builder import SHAPES
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.geometry import Pick, Preview
from omphys_gui.model.graphics import GraphicsCheck, check_graphics
from omphys_gui.model.placing import TURN
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.view3d.canvas import Canvas

from .test_view3d import needs_gmsh, vtk_renders

PREVIEW_TIMEOUT_MS = 180_000
HOLE = (*SHAPES, "hole")

PLATE = """\
schema_version: 2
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
FLAT = """\
schema_version: 2
name: flat
geometry:
  space: 2d
  regions: [plate]
  boundaries: []
  source:
    shapes:
      block: {primitive: rectangle, size: [8 cm, 4 cm]}
      slot: {primitive: rectangle, size: [2 cm, 1 cm], origin: [3 cm, 1 cm]}
    regions:
      plate: {difference: [block, slot]}
    boundaries: {}
"""

pytestmark = [
    needs_gmsh,
    pytest.mark.skipif(not vtk_renders(), reason="VTK cannot draw in Qt here (no OpenGL)"),
]


class Mouse:
    """The mouse and the keyboard on the VTK window of the geometry."""

    def __init__(self, window: MainWindow) -> None:
        self.view = window.view
        self.interactor = window.view.plotter.iren.interactor

    def _event(self, name: str, x: float, y: float, key: str = "") -> None:
        self.interactor.SetEventInformation(round(x), round(y), 0, 0, chr(0), 0, key or None)
        self.interactor.InvokeEvent(name)

    def press(self, x: float, y: float) -> None:
        self._event("LeftButtonPressEvent", x, y)

    def move(self, x: float, y: float) -> None:
        self._event("MouseMoveEvent", x, y)

    def release(self, x: float, y: float) -> None:
        self._event("LeftButtonReleaseEvent", x, y)

    def escape(self) -> None:
        self._event("KeyPressEvent", 0, 0, "Escape")

    def on(self, name: str) -> tuple[float, float]:
        """Return a point of the window over a handle."""
        line = self.view.handles._on_screen(name)
        return line[len(line) // 2]

    def towards(self, name: str, metres: float) -> tuple[float, float]:
        """Return where an arrow taken by its middle has to go to move this much."""
        handles = self.view.handles
        line = handles._on_screen(name)
        length = 0.82 * 75 * handles.per_pixel(handles._places[name])
        x, y = self.on(name)
        far = metres / length
        return x + far * (line[-1][0] - line[0][0]), y + far * (line[-1][1] - line[0][1])


@pytest.fixture
def window(
    qtbot: QtBot, complete_schema: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> MainWindow:
    """Return a window whose view draws in memory: Qt's offscreen platform gives VTK no pixels."""
    if not check_graphics().ok:
        pytest.skip("VTK cannot draw here (no OpenGL)")
    import pyvista as pv

    def draw(canvas: Canvas) -> Any:
        if canvas.plotter is None:
            canvas.plotter = pv.Plotter(off_screen=True, window_size=(700, 400))
        return canvas.plotter

    monkeypatch.setattr(Canvas, "open", draw)
    ok = GraphicsCheck(ok=True, reason="drawn in memory")
    main = MainWindow(schema=complete_schema, live_validation=False, graphics=ok)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.ask_boundary_name = lambda *_: pytest.fail("a click")  # type: ignore[method-assign]
    main.resize(1200, 800)
    main.show()
    return main


def _preview(window: MainWindow, qtbot: QtBot) -> Preview:
    before = window.last_preview
    window.update_preview()
    qtbot.waitUntil(lambda: window.last_preview is not before, timeout=PREVIEW_TIMEOUT_MS)
    outcome = window.last_preview
    assert outcome is not None and outcome.preview is not None, outcome
    return outcome.preview


def _open(window: MainWindow, qtbot: QtBot, text: str, name: str) -> Mouse:
    window.set_document(ModelDocument(text))
    window.select_path((*SHAPES, name))
    _preview(window, qtbot)
    window.view.plotter.camera.parallel_projection = True
    window.view.plotter.render()
    return Mouse(window)


def test_a_hole_is_dragged_and_a_single_undo_takes_it_back(
    window: MainWindow, qtbot: QtBot
) -> None:
    mouse = _open(window, qtbot, PLATE, "hole")
    view = window.view
    assert [handle.name for handle in view.handles.shown] == ["x", "y", "z", TURN]
    camera = view.plotter.camera_position
    start, end = mouse.on("x"), mouse.towards("x", 0.02)
    mouse.press(*start)
    assert view.dragging
    mouse.move(*mouse.towards("x", 0.01))
    mouse.move(*end)
    assert view.row.fields["x"].text() == "20 mm"  # seen before anything is written
    assert window.document.text == PLATE
    assert view.handles.carrying
    window.validate_now()
    window._show_tools()  # what comes meanwhile does not take the handle away
    assert view.dragging
    mouse.release(*end)
    assert not view.dragging
    assert window.document.value((*HOLE, "move")) == ["20 mm", "0 mm", "0 mm"]
    assert window.selected_path == HOLE
    assert "# with a hole" in window.document.text
    assert view.plotter.camera_position == camera
    assert view.handles.carrying  # until the view has it there

    moved = _preview(window, qtbot)
    low, high = moved.box(moved.cells_of_copy("hole"))
    assert (low[0] + high[0]) / 2 == pytest.approx(0.03, abs=1e-4)
    assert not view.handles.carrying
    assert view.plotter.camera_position == camera  # the zoom stays
    window.undo()
    assert window.document.text == PLATE


def test_escape_and_a_drag_back_change_nothing(window: MainWindow, qtbot: QtBot) -> None:
    mouse = _open(window, qtbot, PLATE, "hole")
    start, end = mouse.on("x"), mouse.towards("x", 0.02)
    mouse.press(*start)
    mouse.move(*end)
    mouse.escape()
    assert not window.view.dragging
    assert window.view.row.fields["x"].text() == "0 mm"
    mouse.release(*end)
    mouse.press(*start)
    mouse.move(*end)
    mouse.move(*start)
    mouse.release(*start)
    assert window.document.text == PLATE and not window.undo_action.isEnabled()


def test_a_short_click_picks_and_a_drag_elsewhere_turns_the_camera(
    window: MainWindow, qtbot: QtBot
) -> None:
    mouse = _open(window, qtbot, PLATE, "hole")
    view = window.view
    window.ask_boundary_name = lambda _default, _proposal: None  # type: ignore[method-assign]
    picks: list[Pick] = []
    view.picked.connect(picks.append)
    x, y = mouse.on("x")
    mouse.press(x, y)
    mouse.move(x + 1, y)
    mouse.release(x + 1, y)
    assert len(picks) == 1  # the face behind the handle
    face = view.scene.display_point((0.07, 0.01, 0.01))
    mouse.press(*face)
    mouse.release(*face)
    assert picks[-1].sides == ("block.zmax",)
    camera = view.plotter.camera_position
    mouse.press(*face)
    mouse.move(face[0] + 60, face[1] + 30)
    assert not view.dragging
    mouse.release(face[0] + 60, face[1] + 30)
    assert view.plotter.camera_position != camera
    assert len(picks) == 2 and window.document.text == PLATE


def test_the_arc_turns_a_shape_about_its_middle_in_the_plane(
    window: MainWindow, qtbot: QtBot
) -> None:
    mouse = _open(window, qtbot, FLAT, "slot")
    view = window.view
    assert [handle.name for handle in view.handles.shown] == ["x", "y", TURN]
    line = view.handles._on_screen(TURN)
    mouse.press(*line[4])
    mouse.move(*line[12])
    mouse.move(*line[20])  # 60 of its 90 degrees
    mouse.release(*line[20])
    slot = (*SHAPES, "slot")
    assert window.document.value((*slot, "rotate")) == {
        "angle": "60 deg",
        "center": ["4 cm", "1.5 cm"],
    }
    turned = _preview(window, qtbot)
    low, high = turned.box(turned.cells_of_copy("slot"))
    assert ((low[0] + high[0]) / 2, (low[1] + high[1]) / 2) == pytest.approx((0.04, 0.015))
    assert high[0] - low[0] == pytest.approx(0.02 * 0.5 + 0.01 * 0.8660254, abs=1e-6)


def test_the_values_are_typed_and_a_parameter_is_left_alone(
    window: MainWindow, qtbot: QtBot
) -> None:
    text = PLATE.replace("origin: [1 cm, 1 cm, 0 cm]", "move: [1 cm, $d, 0 cm]")
    mouse = _open(window, qtbot, text + "parameters: {d: 1 cm}\n", "hole")
    fields = window.view.row.fields
    assert fields["y"].text() == "$d" and not fields["y"].isEnabled()
    assert "$d" in fields["y"].toolTip()
    before = window.document.text
    start = mouse.on("y")
    mouse.press(*start)
    mouse.move(start[0] + 80, start[1])
    mouse.release(start[0] + 80, start[1])
    assert window.document.text == before
    fields["x"].setText("2.5")
    fields["x"].editingFinished.emit()
    assert window.document.value((*HOLE, "move")) == ["2.5 cm", "$d", "0 cm"]
    window.undo()
    assert window.document.text == before


def test_the_handles_are_of_a_shape_selected_in_the_step(window: MainWindow, qtbot: QtBot) -> None:
    _open(window, qtbot, PLATE, "hole")
    view = window.view
    window.select_path(("geometry",))
    assert not view.handles.shown and not view.row.isVisible()
    window.select_path(HOLE)
    assert view.handles.shown and view.row.isVisible()
    window._hide_shapes(["hole"])
    assert not view.handles.shown
    window._hide_shapes([])
    window.select_path(("mesh",))
    assert not view.handles.shown and not view.row.isVisible()


def test_a_handle_is_seen_in_its_colour_with_a_light_edge(
    window: MainWindow, qtbot: QtBot
) -> None:
    import numpy as np
    from matplotlib.colors import to_rgb

    from omphys_gui.view3d.handles import COLOURS

    _open(window, qtbot, PLATE, "hole")
    window.select_path(HOLE)
    picture = window.view.plotter.screenshot(return_img=True).astype(float) / 255
    for name in ("x", "y"):
        x, y = Mouse(window).on(name)
        up, across = picture.shape[0] - round(y), round(x)
        near = picture[up - 6 : up + 7, across - 6 : across + 7].reshape(-1, 3)
        far = np.abs(near - to_rgb(COLOURS[name])).max(axis=1)
        assert far.min() < 0.25, name  # its colour, a little shaded
        assert near.min(axis=1).max() > 0.95, name  # and white beside it, over the body


def _at(window: MainWindow, x: float, y: float) -> tuple[float, float]:
    place: tuple[float, float] = window.view.scene.display_point((x, y, 0.0))
    return place


def test_a_click_near_a_side_takes_it_and_it_shows_before(
    window: MainWindow, qtbot: QtBot
) -> None:
    window.set_document(ModelDocument(FLAT))
    window.select_path(("geometry",))
    preview = _preview(window, qtbot)
    mouse = Mouse(window)
    asked: list[str] = []

    def name_it(default: str, _proposal: Any) -> None:
        asked.append(default)

    window.ask_boundary_name = name_it  # type: ignore[method-assign,assignment]
    right, top = _at(window, 0.08, 0.02), _at(window, 0.05, 0.04)
    for place, name in (
        ((right[0] - 8, right[1]), "right_side"),  # 8 pixels inside, over the region
        ((right[0] + 8, right[1]), "right_side"),  # and outside, over nothing
        ((top[0], top[1] - 8), "top_side"),
    ):
        mouse.move(*place)
        hinted = window.view.scene.hinted
        assert hinted
        assert {preview.cell_dimension[cell] for cell in hinted} == {1}
        pick = window.view.pick_at(*place)
        assert pick is not None and pick.facet
        assert set(hinted) == set(preview.cells_of_entity(pick.entity, 1))
        assert asked[-1] == name
    asked.clear()
    slot = _at(window, 0.04, 0.02)  # the top of the slot is at no end of the plate
    window.view.pick_at(*slot)
    assert asked == ["slot_ymax"]

    mouse.move(*_at(window, 0.01, 0.01))  # far from every side
    assert window.view.scene.hinted == ()
    inside = window.view.pick_at(*_at(window, 0.01, 0.01))
    assert inside is not None and not inside.facet
    mouse.move(right[0] - 8, right[1])
    window.view.plotter.iren.interactor.InvokeEvent("LeaveEvent")
    assert window.view.scene.hinted == ()


def test_a_form_that_wants_a_region_gets_it_beside_a_side(
    window: MainWindow, qtbot: QtBot
) -> None:
    material = "materials:\n  steel: {properties: {density: 7800 kg/m^3}, regions: []}\n"
    window.set_document(ModelDocument(FLAT + material))
    window.select_path(("materials", "steel"))
    _preview(window, qtbot)
    x, y = _at(window, 0.08, 0.02)
    Mouse(window).move(x - 8, y)
    assert window.view.scene.hinted == ()
    window.view.pick_at(x - 8, y)
    assert window.document.value(("materials", "steel", "regions")) in ("plate", ["plate"])


def test_a_name_that_a_model_file_does_not_take_is_refused(
    window: MainWindow, qtbot: QtBot
) -> None:
    window.set_document(ModelDocument(FLAT))
    window.select_path(("geometry",))
    _preview(window, qtbot)
    told: list[str] = []
    window.report_error = told.append  # type: ignore[method-assign]
    window.ask_boundary_name = lambda *_: "saída de água"  # type: ignore[method-assign]
    before = window.document.text
    window.view.pick_at(*_at(window, 0.08, 0.02))
    assert "letters, digits" in told[0] and window.document.text == before
