"""The bar of the mesh step: a level by one click, the mesh seen with its cells (ADR 0075)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QLocale, Qt
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.geometry import PreviewOutcome
from omphys_gui.model.meshing import BY_HAND, LEVELS, MeshChoice, MeshFacts
from omphys_gui.model.steps import Step
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.mesh_bar import MeshBar
from omphys_gui.qt.numbers import counted

PLATE = """\
schema_version: 2
name: plate
geometry:
  space: 2d
  regions: [a]
  boundaries: [left]
  source: {primitive: rectangle, size: [10 cm, 5 cm], sides: {left: xmin}}
mesh:
  level: normal
"""


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any]) -> MainWindow:
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.set_document(ModelDocument(PLATE))
    main.show()
    main.go_to_step(Step.MESH)
    return main


def _seen(window: MainWindow, qtbot: QtBot) -> None:
    qtbot.waitUntil(lambda: window.meshing.seen and not window.meshing.bar.busy, timeout=60_000)


def test_the_bar_is_in_its_step_with_the_level_of_the_model(window: MainWindow) -> None:
    bar = window.meshing.bar
    assert bar.isVisible() and bar.buttons["normal"].isChecked()
    window.go_to_step(Step.GEOMETRY)
    assert not bar.isVisible()


def test_a_click_writes_the_level_and_one_undo_takes_it_back(
    window: MainWindow, qtbot: QtBot
) -> None:
    bar = window.meshing.bar
    qtbot.mouseClick(bar.buttons["fine"], Qt.MouseButton.LeftButton)
    assert window.document.value(("mesh",)) == {"level": "fine"}
    window.undo()
    assert window.document.value(("mesh",)) == {"level": "normal"}
    window.go_to_step(Step.MESH)
    assert bar.buttons["normal"].isChecked() and not bar.buttons["fine"].isChecked()


def test_by_hand_begins_with_a_round_size_from_the_keyboard(
    window: MainWindow, qtbot: QtBot
) -> None:
    window.update_preview()
    qtbot.waitUntil(lambda: window.view.preview is not None, timeout=60_000)
    button = window.meshing.bar.buttons[BY_HAND]
    button.setFocus()
    qtbot.keyClick(button, Qt.Key.Key_Space)
    assert window.document.value(("mesh",)) == {"max_size": "5 mm"}
    assert button.isChecked()


def test_the_mesh_is_seen_with_its_cells_and_made_again_at_another_level(
    window: MainWindow, qtbot: QtBot
) -> None:
    bar = window.meshing.bar
    qtbot.mouseClick(bar.see, Qt.MouseButton.LeftButton)
    assert bar.busy
    _seen(window, qtbot)
    cells = window.meshing.facts.cells
    assert cells is not None and cells > 500
    assert counted(cells) in bar.facts.text()
    assert "Good" in bar.facts.text()
    assert window.view.preview is not None and window.view.preview.is_mesh

    qtbot.mouseClick(bar.buttons["fine"], Qt.MouseButton.LeftButton)
    _seen(window, qtbot)
    assert (window.meshing.facts.cells or 0) > 2 * cells

    qtbot.mouseClick(bar.see, Qt.MouseButton.LeftButton)  # back to the shape
    qtbot.waitUntil(lambda: not window.meshing.seen, timeout=60_000)
    assert not window.view.preview.is_mesh


def test_a_size_in_the_wrong_unit_asks_before_the_mesh_and_the_run(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[int] = []
    monkeypatch.setattr(window.meshing, "confirm_many", lambda n: bool(asked.append(n)))
    window.document.set_value(("mesh",), {"max_size": "5 um"})
    window._document_changed()
    window.meshing.see()
    qtbot.waitUntil(lambda: bool(asked), timeout=60_000)
    assert asked[0] > 100_000_000
    assert not window.meshing.seen
    assert "check the size and its unit" in window.meshing.bar.facts.text()
    assert not window.meshing.may_run()
    assert window.view.status.text() == "The mesh was given up."


def test_a_mesh_being_made_can_be_stopped(window: MainWindow, qtbot: QtBot) -> None:
    bar = window.meshing.bar
    bar.see.click()
    bar.see.click()
    assert not bar.busy
    qtbot.wait(300)
    assert not window.meshing.seen


def test_a_level_that_cannot_be_made_says_why(window: MainWindow) -> None:
    window.meshing.see()
    number = window.meshing._task.number
    from omphys_gui.model.geometry import PreviewProblem

    window.meshing._made(number, PreviewOutcome(None, (PreviewProblem("no room"),)))
    assert "no room" in window.view.status.text()
    assert not window.meshing.bar.busy


@pytest.mark.parametrize("system", ["pt_BR", "en_US"])
def test_the_numbers_of_the_bar_are_the_same_on_every_system(qtbot: QtBot, system: str) -> None:
    before = QLocale()
    QLocale.setDefault(QLocale(system))
    try:
        bar = MeshBar()
        qtbot.addWidget(bar)
        bar.show_state(MeshChoice("fine"), MeshFacts(12345, worst=0.05, poor_cells=7))
    finally:
        QLocale.setDefault(before)
    assert "12\N{NO-BREAK SPACE}345" in bar.facts.text() and "0.05" in bar.facts.text()


def test_what_the_bar_says(qtbot: QtBot) -> None:
    bar = MeshBar()
    qtbot.addWidget(bar)
    bar.show_state(MeshChoice("fine"), MeshFacts())
    assert "compare with a finer level" in bar.facts.text()
    bar.show_state(MeshChoice("fine"), MeshFacts(900, worst=0.05, poor_cells=7, limited=True))
    assert "Poor quality: 7" in bar.facts.text() and "poorly resolved" in bar.facts.text()
    bar.show_state(MeshChoice("", from_file=True), MeshFacts())
    assert not any(bar.buttons[level].isEnabled() for level in (*LEVELS, BY_HAND))
    for button in (*bar.buttons.values(), bar.see):
        assert button.toolTip() and button.focusPolicy() & Qt.FocusPolicy.TabFocus


def test_an_example_keeps_its_sizes(window: MainWindow, examples: Path) -> None:
    text = (examples / "thermal" / "steel_wall" / "model.yaml").read_text(encoding="utf-8")
    window.set_document(ModelDocument(text))
    window.go_to_step(Step.MESH)
    assert window.meshing.bar.buttons[BY_HAND].isChecked()
    assert window.document.text == text


def test_a_size_typed_in_the_form_takes_the_place_of_the_level(window: MainWindow) -> None:
    bar = window.meshing.bar
    window._form_edited(("mesh", "max_size"), "4 mm")
    assert window.document.value(("mesh",)) == {"max_size": "4 mm"}
    assert bar.buttons[BY_HAND].isChecked()
    window._form_edited(("mesh", "level"), "coarse")
    assert window.document.value(("mesh",)) == {"level": "coarse"}
    assert bar.buttons["coarse"].isChecked()
    window.undo()
    assert window.document.value(("mesh",)) == {"max_size": "4 mm"}


def test_the_bar_says_to_use_degree_2_in_a_solid(window: MainWindow) -> None:
    said = window.meshing.bar.facts.text
    assert "degree" not in said()
    window.go_to_step(Step.PHYSICS)
    solid = {"type": "solid_mechanics_plane_stress", "discretization": {"degree": 1}}
    window.document.set_value(("physics",), {"solid": solid})
    window.go_to_step(Step.MESH)
    assert "set the degree to 2" in said()
    window.document.set_value(("physics", "solid", "discretization"), {"degree": 2})
    window.go_to_step(Step.PHYSICS)
    window.go_to_step(Step.MESH)
    assert "degree" not in said()
