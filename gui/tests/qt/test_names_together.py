"""The menu of a field of names: all of a kind at once, and those that are left."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtGui import QAction
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.qt.forms import NamesEditor
from omphys_gui.qt.main_window import MainWindow

MODEL = """\
schema_version: 1
name: joined
geometry:
  space: 2d
  regions: [left, right]
  boundaries: [hot, cold, top]
  interfaces:
    joint: {between: [left, right]}
  source:
    shapes:
      a: {primitive: rectangle, size: [1 cm, 1 cm]}
      b: {primitive: rectangle, size: [1 cm, 1 cm], origin: [1 cm, 0 cm]}
    regions: {left: a, right: b}
    boundaries: {hot: a.xmin, cold: b.xmax, top: [a.ymax, b.ymax]}
mesh: {level: normal}
materials:
  copper: {library: metals/copper, regions: left}
  steel: {library: metals/steel_aisi_4340, regions: []}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [hot, joint], temperature: 300 K}
      - {type: convection, boundaries: cold}
"""
ITEMS = ("physics", "heat", "boundary_conditions")


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any]) -> MainWindow:
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.report_error = pytest.fail  # type: ignore[method-assign,assignment]
    main.set_document(ModelDocument(MODEL))
    return main


def _offers(window: MainWindow, path: tuple[Any, ...]) -> dict[str, QAction]:
    """Return what the menu of a field has, by its text."""
    window.select_path(path[:-1])
    assert window.form is not None
    editor = window.form.editors[path]
    assert isinstance(editor, NamesEditor)
    editor.menu.aboutToShow.emit()
    return {each.text(): each for each in editor.menu.actions() if not each.isSeparator()}


def test_the_boundaries_that_are_left(window: MainWindow) -> None:
    path = (*ITEMS, 1, "boundaries")
    offers = _offers(window, path)
    assert list(offers) == ["All boundaries (3)", "Boundaries left (2)", "hot", "cold", "top"]
    assert "cold, top" in offers["Boundaries left (2)"].toolTip()
    before = window.document.text
    offers["Boundaries left (2)"].trigger()
    assert window.document.value(path) == ["cold", "top"]
    window.undo()
    assert window.document.text == before, "it is one step to undo"


def test_all_the_boundaries_keep_the_interface_that_is_there(window: MainWindow) -> None:
    path = (*ITEMS, 0, "boundaries")
    _offers(window, path)["All boundaries (3)"].trigger()
    assert window.document.value(path) == ["hot", "cold", "top", "joint"]


def test_the_regions_without_a_material(window: MainWindow) -> None:
    path = ("materials", "steel", "regions")
    _offers(window, path)["Regions left (1)"].trigger()
    assert window.document.value(path) == "right"
    left = _offers(window, ("materials", "copper", "regions"))
    left["All regions (2)"].trigger()
    none = _offers(window, path)["Regions left (0)"]
    assert not none.isEnabled() and "already" in none.toolTip()


def test_one_name_alone_needs_no_shortcut(window: MainWindow) -> None:
    window.document.set_value(("geometry", "boundaries"), ["hot"])
    window.refresh()
    assert list(_offers(window, (*ITEMS, 1, "boundaries"))) == ["hot"]
