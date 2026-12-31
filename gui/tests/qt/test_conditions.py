"""The menu of a face or a region: the conditions that fit there, added or edited."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QPoint
from PySide6.QtGui import QAction, QContextMenuEvent
from PySide6.QtWidgets import QApplication, QMenu
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.geometry import Pick, Preview, PreviewOutcome
from omphys_gui.model.graphics import GraphicsCheck, check_graphics
from omphys_gui.model.steps import Step
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.view3d.canvas import Canvas

PLATE = """
schema_version: 1
name: plate
geometry:
  space: 2d
  regions: [plate]
  boundaries: [bottom, top]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {bottom: ymin, top: ymax}
mesh: {max_size: 10 cm}
materials:
  steel: {library: metals/copper, regions: plate}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: bottom, temperature: 20 degC}
studies: {study: {steps: [{type: stationary}]}}
"""

SOLID = """
  solid:
    type: solid_mechanics_plane_stress
"""


def square(**more: Any) -> Preview:
    """Return a unit square with the top and the bottom named."""
    preview = Preview.from_json(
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
            "space": "2d",
            "source_kind": "primitive",
            "primitive": "rectangle",
        }
    )
    return replace(preview, **more)


INSIDE, BOTTOM, RIGHT, TOP = 0, 2, 3, 4


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any]) -> MainWindow:
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.report_error = pytest.fail  # type: ignore[method-assign,assignment]
    return main


def show(window: MainWindow, text: str = PLATE) -> Preview:
    window.set_document(ModelDocument(text))
    preview = square()
    window._previewed(window._preview_generation, PreviewOutcome(preview))
    return preview


def menu_of(window: MainWindow, cell: int) -> QMenu:
    menu = QMenu(window)
    assert window.view.preview is not None
    window.conditions.fill(menu, window.view.preview.pick(cell))
    return menu


def texts(menu: QMenu) -> list[str]:
    return [action.text() for action in menu.actions() if not action.isSeparator()]


def action(menu: QMenu, text: str) -> QAction:
    return next(each for each in menu.actions() if each.text() == text)


def test_a_face_offers_what_its_physics_has_for_it(window: MainWindow) -> None:
    show(window)
    menu = menu_of(window, TOP)
    assert texts(menu)[:2] == ['Boundary "top"', "Temperature"]
    assert "Convection" in texts(menu)
    assert "Thermal contact" not in texts(menu), "it goes between two regions"
    assert not menu.actions()[0].isEnabled()

    action(menu, "Temperature").trigger()
    items = window.document.value(("physics", "heat", "boundary_conditions"))
    assert dict(items[1]) == {"type": "temperature", "boundaries": "top"} or list(
        items[1]["boundaries"]
    ) == ["top"]
    assert window.selected_path == ("physics", "heat", "boundary_conditions", 1)
    assert window.step is Step.PHYSICS and window.form is not None


def test_a_condition_that_is_there_is_edited(window: MainWindow) -> None:
    show(window)
    menu = menu_of(window, BOTTOM)
    assert texts(menu)[:2] == ['Boundary "bottom"', "Edit: Temperature"]
    assert "Temperature" not in texts(menu), "one is enough"
    before = window.document.text
    action(menu, "Edit: Temperature").trigger()
    assert window.selected_path == ("physics", "heat", "boundary_conditions", 0)
    assert window.document.text == before


def test_a_face_without_a_name_gets_one_on_the_way(window: MainWindow) -> None:
    show(window)
    before = window.document.text
    window.ask_boundary_name = lambda default, _: default  # type: ignore[method-assign]
    menu = menu_of(window, RIGHT)
    assert texts(menu)[0] == "Face without a name"
    action(menu, "Heat flux").trigger()
    assert "right_side" in window.document.value(("geometry", "boundaries"))
    item = window.document.value(("physics", "heat", "boundary_conditions", 1))
    assert item["type"] == "heat_flux" and "right_side" in item["boundaries"]
    window.undo()
    assert window.document.text == before, "the name and the condition are one step"

    window.ask_boundary_name = lambda *_: None  # type: ignore[method-assign]
    action(menu_of(window, RIGHT), "Heat flux").trigger()
    assert window.document.text == before, "given up"


def test_a_region_offers_the_sources(window: MainWindow) -> None:
    show(window)
    menu = menu_of(window, INSIDE)
    assert texts(menu)[0] == 'Region "plate"' and "Temperature" not in texts(menu)
    action(menu, "Heat source").trigger()
    source = window.document.value(("physics", "heat", "sources", 0))
    assert list(source)[:2] == ["type", "regions"] and "plate" in source["regions"]
    assert "Edit: Heat source" in texts(menu_of(window, INSIDE))


def test_two_physics_have_a_menu_each(window: MainWindow) -> None:
    show(window, PLATE.replace("studies:", SOLID.strip("\n") + "\nstudies:"))
    menu = menu_of(window, BOTTOM)
    assert "Edit: Temperature (heat)" in texts(menu)
    inner = {each.text(): each.menu() for each in menu.actions() if each.menu() is not None}
    assert list(inner) == ["heat", "solid"]
    solid = inner["solid"]
    assert isinstance(solid, QMenu) and texts(solid)[0] == "Fixed support"
    action(solid, "Fixed support").trigger()
    item = window.document.value(("physics", "solid", "boundary_conditions", 0))
    assert item["type"] == "fixed" and "bottom" in item["boundaries"]


def test_a_physics_of_other_regions_offers_nothing(window: MainWindow) -> None:
    other = "type: heat_transfer\n    regions: [other]"
    show(window, PLATE.replace("type: heat_transfer", other))
    assert "Temperature" not in texts(menu_of(window, TOP))


def test_without_a_physics_the_menu_leads_to_it(window: MainWindow) -> None:
    head, _, _ = PLATE.partition("physics:")
    show(window, head)
    menu = menu_of(window, TOP)
    action(menu, "Choose a physics first").trigger()
    assert window.step is Step.PHYSICS


def test_the_menu_key_on_the_list_asks_for_the_same_menu(window: MainWindow) -> None:
    show(window)
    names = window.view.names
    asked: list[Pick] = []
    window.view.menu_requested.disconnect()
    window.view.menu_requested.connect(lambda pick, _place: asked.append(pick))

    def press() -> None:
        event = QContextMenuEvent(QContextMenuEvent.Reason.Keyboard, QPoint(0, 0), QPoint(0, 0))
        QApplication.sendEvent(names, event)

    names.setCurrentItem(names.topLevelItem(1).child(1))  # the boundary top
    press()
    names.setCurrentItem(names.topLevelItem(0).child(0))  # the region
    press()
    names.setCurrentItem(names.topLevelItem(3).child(0))  # an edge without a name
    press()
    names.setCurrentItem(names.topLevelItem(0))  # a heading has none
    press()
    assert [(p.facet, p.boundary) for p in asked] == [(True, "top"), (False, ""), (True, "")]
    assert asked[1].region == "plate"
    assert window.view.highlighted

    names.setCurrentItem(names.topLevelItem(0))
    place = names.visualItemRect(names.topLevelItem(1).child(0)).center()
    where = names.viewport().mapToGlobal(place)
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, place, where)
    assert event.type() == QEvent.Type.ContextMenu
    QApplication.sendEvent(names.viewport(), event)
    assert asked[-1].boundary == "bottom" and len(asked) == 4


@pytest.fixture
def drawn(
    qtbot: QtBot, complete_schema: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> MainWindow:
    """Return a window whose view draws in memory."""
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
    show(main)
    return main


def test_the_right_button_asks_and_still_looks_closer(drawn: MainWindow, qtbot: QtBot) -> None:
    view = drawn.view
    asked: list[Pick] = []
    view.menu_requested.disconnect()
    view.menu_requested.connect(lambda pick, _place: asked.append(pick))
    view.plotter.render()
    interactor = view.plotter.iren.interactor

    def click(start: tuple[float, float], end: tuple[float, float]) -> None:
        for name, (x, y) in (("RightButtonPressEvent", start), ("RightButtonReleaseEvent", end)):
            interactor.SetEventInformation(round(x), round(y), 0, 0, chr(0), 0, None)
            interactor.InvokeEvent(name)
        assert interactor.GetInteractorStyle().GetState() == 0, "the camera is let go"
        qtbot.wait(80)

    form = drawn.form
    view.takes_regions = lambda: True  # whatever the form takes, the side has its own menu
    x, y = view.scene.display_point((0.5, 1.0, 0.0))
    click((x, y - 4), (x, y - 4))
    x, y = view.scene.display_point((0.6, 0.3, 0.0))
    click((x, y), (x, y))
    assert [(p.facet, p.boundary) for p in asked] == [(True, "top"), (False, "")]
    click((x, y), (x, y + 60))  # held and moved, it looks closer
    click((2, 2), (2, 2))  # outside the geometry
    assert len(asked) == 2 and drawn.form is form
    view.rectangle_button.setChecked(True)
    x, y = view.scene.display_point((0.6, 0.3, 0.0))
    click((x, y), (x, y))
    assert len(asked) == 3


LOADED = PLATE.replace(
    "studies:",
    """  solid:
    type: solid_mechanics_plane_stress
    boundary_conditions:
      - {type: fixed, boundaries: bottom}
      - {type: traction, boundaries: top, traction_y: -1 MPa}
studies:""",
)


def _red(window: MainWindow) -> Any:
    """Return where the red of a load is in the picture, in rows from the top and columns."""
    import numpy as np

    picture = np.asarray(window.view.plotter.screenshot(return_img=True)).astype(int)
    return np.argwhere(np.abs(picture[..., :3] - [183, 28, 28]).max(axis=2) < 12)


def test_the_conditions_are_seen_in_the_steps_about_them(drawn: MainWindow) -> None:
    show(drawn, LOADED)
    view = drawn.view
    drawn.go_to_step(Step.GEOMETRY)
    assert view.legend.isHidden() and not len(_red(drawn))
    drawn.go_to_step(Step.PHYSICS)
    assert not view.legend.isHidden()
    assert view.legend.words.accessibleName() == (
        "Temperature: bottom; Fixed support: bottom; Traction: top"
    )
    assert "Fixed&nbsp;support" in view.legend.words.text()
    symbols = [mark.symbol for mark in view.symbols.shown]
    assert set(symbols) == {"temperature", "fixed", "force"}


def test_a_load_that_goes_down_is_drawn_downwards(drawn: MainWindow) -> None:
    show(drawn, LOADED)
    drawn.go_to_step(Step.PHYSICS)
    red = _red(drawn)
    middle = drawn.view.scene.display_point((0.5, 1.0, 0.0))
    edge = 400 - middle[1]  # rows go down
    arrows = red[red[:, 0] < edge - 4]
    assert len(arrows) > 100, "above the top, outside the plate"
    assert red[:, 0].min() > edge - 60, "as long as it says"
    rows = [len({c for r, c in arrows.tolist() if r == row}) for row in sorted({*arrows[:, 0]})]
    assert rows.index(max(rows)) > len(rows) / 2, "the head, the widest part, is the lower one"


def test_one_click_hides_the_conditions_and_it_is_kept(
    drawn: MainWindow, qtbot: QtBot, complete_schema: dict[str, Any]
) -> None:
    show(drawn, LOADED)
    drawn.go_to_step(Step.PHYSICS)
    view = drawn.view
    view.legend.box.click()
    assert not len(_red(drawn)) and not view.symbols.shown
    assert view.legend.words.isHidden() and not view.legend.isHidden(), "the box is still there"
    other = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(other)
    assert not other.view.legend.box.isChecked()
    view.legend.box.click()
    assert len(_red(drawn))


def test_the_symbols_follow_the_model(drawn: MainWindow) -> None:
    show(drawn, LOADED)
    drawn.go_to_step(Step.PHYSICS)
    path = ("physics", "solid", "boundary_conditions", 1, "traction_y")
    drawn._form_edited(path, "1 MPa")
    up = next(mark for mark in drawn.view.symbols.shown if mark.symbol == "force")
    assert up.way == (0.0, 1.0, 0.0)
    drawn.undo()
    down = next(mark for mark in drawn.view.symbols.shown if mark.symbol == "force")
    assert down.way == (0.0, -1.0, 0.0)
    drawn.document.set_text("physics: [")
    drawn.conditions.refresh()
    assert drawn.view.symbols.shown, "a text half typed takes nothing away"
    drawn.view.show_preview(square())
    assert drawn.view.symbols.shown, "they are drawn again on a new preview"
