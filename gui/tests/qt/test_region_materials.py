"""The material of a region: from its menu, and as the colour of the geometry."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.geometry import Preview, PreviewOutcome
from omphys_gui.model.graphics import GraphicsCheck, check_graphics
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.view3d.canvas import Canvas
from omphys_gui.view3d.scene import NAMES_ACTOR, colours, name_spots

MODEL = """\
schema_version: 1
name: pair
geometry:
  space: 2d
  regions: [left, right]
  boundaries: [hot]
  source:
    shapes:
      a: {primitive: rectangle, size: [1 m, 1 m]}
      b: {primitive: rectangle, size: [1 m, 1 m], origin: [1 m, 0 m]}
    regions: {left: a, right: b}
    boundaries: {hot: a.xmin}
mesh: {level: normal}
materials:
  copper: {library: metals/copper, regions: left}
  steel: {library: metals/steel_aisi_4340, regions: right}
"""
STEEL = "metals/steel_aisi_4340"


def pair() -> Preview:
    """Return two squares side by side, each of a region."""
    return Preview.from_json(
        {
            "dimension": 2,
            "points": [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [2, 0, 0], [2, 1, 0]],
            "cells": [[0, 1, 2], [0, 2, 3], [1, 4, 5], [1, 5, 2], [3, 0], [4, 5]],
            "cell_dimension": [2, 2, 2, 2, 1, 1],
            "entity": [1, 1, 2, 2, 1, 2],
            "region": [1, 1, 2, 2, 1, 2],
            "boundary": [0, 0, 0, 0, 3, 0],
            "interface": [0, 0, 0, 0, 0, 0],
            "region_tags": {"left": 1, "right": 2},
            "boundary_tags": {"hot": 3},
            "space": "2d",
        }
    )


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any]) -> MainWindow:
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.report_error = pytest.fail  # type: ignore[method-assign,assignment]
    main.set_document(ModelDocument(MODEL))
    main._previewed(main._preview_generation, PreviewOutcome(pair()))
    return main


def _material(menu: QMenu) -> dict[str, QAction]:
    """Return what the menu of the material has, by its text."""
    inner = next(a.menu() for a in menu.actions() if a.text() == "Material")
    assert isinstance(inner, QMenu)
    return {a.text(): a for a in inner.actions() if not a.isSeparator()}


def _on_the_view(window: MainWindow, cell: int) -> QMenu:
    menu = QMenu(window)
    window.conditions.fill(menu, pair().pick(cell))
    return menu


def test_a_region_of_the_view_changes_of_material(window: MainWindow) -> None:
    offers = _material(_on_the_view(window, 2))
    assert list(offers) == [
        "copper",
        "steel",
        "From the &library...",
        "With its &own properties",
        "Edit: steel",
    ]
    assert [a.isChecked() for a in offers.values()] == [False, True, False, False, False]
    before = window.document.text
    offers["copper"].trigger()
    materials = window.document.value(("materials",))
    assert list(materials) == ["copper"] and materials["copper"]["regions"] == ["left", "right"]
    assert window.selected_path == ("materials", "copper")
    assert "Undo" in window.statusBar().currentMessage(), "steel had no other region"
    window.undo()
    assert window.document.text == before


def test_a_material_of_the_library_from_the_tree(window: MainWindow) -> None:
    asked: list[str] = []

    def ask(question: str = "", _among: Any = ()) -> str:
        asked.append(question)
        return STEEL

    window.ask_library_material = ask  # type: ignore[method-assign,assignment]
    window.select_path(("geometry", "source", "regions", "left"))
    menu = QMenu(window)
    window.model_panel.fill_context(menu)
    _material(menu)["From the &library..."].trigger()
    assert asked == ['What is the region "left" made of?']
    assert window.document.value(("materials", "steel", "regions")) == ["right", "left"]
    window.ask_library_material = lambda *_: None  # type: ignore[method-assign]
    assert not window.give_material_to("left", library=True), "given up: nothing changes"
    assert window.document.value(("materials", "copper")) is None


def test_the_legend_names_the_materials_and_what_has_none(window: MainWindow) -> None:
    legend = window.view.materials_legend
    assert legend.isHidden(), "the colours are of the regions"
    window.view.color_box.setCurrentIndex(window.view.color_box.findData("materials"))
    assert not legend.isHidden()
    assert legend.accessibleName() == "copper: left; steel: right"
    window.document.remove(("materials", "steel"))
    window.refresh()
    assert legend.accessibleName() == "copper: left; no material: right"
    window.view.clear()
    assert legend.isHidden()


def test_a_colour_for_each_material() -> None:
    values = colours(pair(), "materials", {"left": "copper", "right": "copper"})
    assert set(values) == {0.0}
    values = colours(pair(), "materials", {"right": "copper"})
    assert [v == v for v in values] == [False, False, True, True, False, True]


def test_the_name_is_written_inside_the_region() -> None:
    assert name_spots(pair(), "right")[0] in (2, 3)
    assert name_spots(pair(), "right", {2}) == [3]
    assert name_spots(pair(), "right", {2, 3}) == []


def test_the_view_writes_the_name_of_each_material(
    qtbot: QtBot, complete_schema: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    if not check_graphics().ok:
        pytest.skip("VTK cannot draw here (no OpenGL)")
    import numpy as np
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
    main.set_document(ModelDocument(MODEL))
    main._previewed(main._preview_generation, PreviewOutcome(pair()))
    view = main.view

    def picture() -> Any:
        return np.asarray(view.plotter.screenshot(return_img=True)).astype(int)

    plain = picture()
    view.color_box.setCurrentIndex(view.color_box.findData("materials"))
    named = picture()
    assert (np.abs(named - plain).max(axis=2) > 100).sum() > 50, "the names are there"
    main.give_material_to("right", "copper")
    left, right = (view.scene.display_point((x, 0.15, 0.0)) for x in (0.2, 1.8))
    after = picture()
    colour = [tuple(after[400 - round(y), round(x)]) for x, y in (left, right)]
    assert colour[0] == colour[1], "one material, one colour"
    view.color_box.setCurrentIndex(0)
    assert NAMES_ACTOR not in view.plotter.actors
