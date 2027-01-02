"""The bar of tools above the view of the geometry (ADR 0066)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLineEdit
from pytestqt.qtbot import QtBot

from omphys_gui.model import language
from omphys_gui.model.builder import REGIONS, SHAPES
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.geometry import SHAPE_KINDS
from omphys_gui.model.steps import Step
from omphys_gui.qt import language as qt_language
from omphys_gui.qt.geometry_bar import SHAPE_ICONS, GeometryBar
from omphys_gui.qt.main_window import MainWindow

HOLE = (*SHAPES, "cylinder")


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any]) -> MainWindow:
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.show()
    return main


def _type(window: MainWindow, qtbot: QtBot, text: str) -> None:
    """Type where the tool left the keyboard, and press Enter."""
    qtbot.waitUntil(lambda: isinstance(QApplication.focusWidget(), QLineEdit), timeout=5_000)
    QApplication.processEvents()
    qtbot.keyClicks(QApplication.focusWidget(), text)
    qtbot.keyClick(QApplication.focusWidget(), Qt.Key.Key_Return)


def _press(window: MainWindow, qtbot: QtBot, tool: str) -> None:
    button = window.geometry_bar.buttons[tool]
    assert button.isVisible() and button.isEnabled(), button.toolTip()
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)


def _create(window: MainWindow, primitive: str) -> None:
    menu = window.geometry_bar.create_menu
    next(action for action in menu.actions() if action.data() == primitive).trigger()


def test_a_plate_with_a_hole_moved_and_repeated_from_the_bar(
    window: MainWindow, qtbot: QtBot
) -> None:
    """Seven clicks: two for each shape, one for each of move, repeat and cut."""
    _create(window, "box")
    _create(window, "cylinder")
    assert window.selected_path == HOLE
    _press(window, qtbot, "move")
    _type(window, qtbot, "1")
    assert window.document.value((*HOLE, "move")) == ["1 cm", "0 cm", "0 cm"]
    _press(window, qtbot, "repeat")
    _type(window, qtbot, "4")
    assert window.document.value((*HOLE, "repeat", "count")) == 4
    assert "box \N{MINUS SIGN} cylinder" in window.geometry_bar.buttons["difference"].toolTip()
    _press(window, qtbot, "difference")
    assert window.document.value(REGIONS) == {"box": {"difference": ["box", "cylinder"]}}
    window.undo()
    assert window.document.value(REGIONS) == {"box": "box"}


def test_a_new_shape_waits_for_its_size(window: MainWindow, qtbot: QtBot) -> None:
    _create(window, "cylinder")
    _type(window, qtbot, "5")
    assert window.document.value((*HOLE, "radius")) == "5 cm"


def test_the_bar_is_of_the_geometry_step_only(window: MainWindow) -> None:
    window.set_document(ModelDocument())
    for step in Step:
        window.go_to_step(step)
        assert window.geometry_bar.isVisibleTo(window.view) is (step is Step.GEOMETRY)


def test_the_first_tool_used_on_a_primitive_makes_it_a_shape(
    window: MainWindow, qtbot: QtBot
) -> None:
    text = (
        "schema_version: 2\nname: one\ngeometry:\n  space: 3d\n  regions: [steel]\n"
        "  boundaries: [base]\n  source: {primitive: box, size: [4 cm, 2 cm, 1 cm], "
        "sides: {base: zmin}}\n"
    )
    window.set_document(ModelDocument(text))
    assert not window.geometry_bar.buttons["union"].isEnabled()
    _press(window, qtbot, "rotate")
    shape = (*SHAPES, "box")
    assert window.builder.selection == (window.selected_path,) == (shape,)
    assert window.document.value((*shape, "rotate")) == {"angle": "0 deg"}
    assert window.document.value(REGIONS) == {"steel": "box"}
    window.undo()
    assert window.document.text == text  # a single step


def test_a_geometry_from_a_file_has_the_tools_off(window: MainWindow, examples: Path) -> None:
    assert window.open_file(examples / "thermal" / "layered_plate" / "model.yaml")
    buttons = dict(window.geometry_bar.buttons)
    assert buttons.pop("create").isEnabled()  # it imports another file
    for button in buttons.values():
        assert not button.isEnabled()
        assert "from a file" in button.toolTip()
        assert button.accessibleName() and "from a file" in button.accessibleDescription()


def test_the_bar_works_with_the_keyboard(window: MainWindow, qtbot: QtBot) -> None:
    _create(window, "box")
    move = window.geometry_bar.buttons["move"]
    assert move.focusPolicy() & Qt.FocusPolicy.TabFocus
    move.setFocus()
    qtbot.keyClick(move, Qt.Key.Key_Space)
    _type(window, qtbot, "3")
    assert window.document.value((*SHAPES, "box", "move")) == ["3 cm", "0 cm", "0 cm"]


@pytest.fixture
def portuguese(qapp: QApplication) -> Iterator[None]:
    language.use("pt_BR")
    translator = qt_language.Translator(qapp)
    qapp.installTranslator(translator)
    yield
    qapp.removeTranslator(translator)
    language.use(language.ENGLISH)


@pytest.mark.usefixtures("portuguese")
def test_the_words_are_translated(qtbot: QtBot) -> None:
    bar = GeometryBar()
    qtbot.addWidget(bar)
    words = [button.text() for button in bar.buttons.values()]
    assert words == [
        "Criar",
        "Desenhar",
        "Juntar",
        "Cortar",
        "Comum",
        "Mover",
        "Girar",
        "Espelhar",
        "Repetir",
    ]
    bar.show_primitives(["box", "cylinder"])
    assert [action.text() for action in bar.create_menu.actions() if action.data()] == [
        "Caixa",
        "Cilindro",
    ]


def test_every_kind_of_shape_has_a_drawing() -> None:
    assert set(SHAPE_ICONS) == set(SHAPE_KINDS)
