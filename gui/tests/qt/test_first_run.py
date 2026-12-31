"""The first run: what is ready says so, and a run without a material asks for it."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings, Qt
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.library import LibraryMaterial
from omphys_gui.model.steps import Step
from omphys_gui.model.validation import validate
from omphys_gui.qt import main_window
from omphys_gui.qt.main_window import MainWindow

TWO_PARTS = """\
schema_version: 1
name: parts
geometry:
  space: 2d
  regions: [left, right]
  boundaries: [hot]
  source:
    shapes:
      a: {primitive: rectangle, size: [1 cm, 1 cm]}
      b: {primitive: rectangle, size: [1 cm, 1 cm], origin: [1 cm, 0 cm]}
    regions: {left: a, right: b}
    boundaries: {hot: a.xmin}
mesh:
  level: normal
materials: {}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 300 K}
studies:
  steady:
    steps:
      - type: stationary
"""


@pytest.fixture
def window(
    qtbot: QtBot,
    complete_schema: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> MainWindow:
    file = str(tmp_path / "settings.ini")
    monkeypatch.setattr(
        main_window, "QSettings", lambda: QSettings(file, QSettings.Format.IniFormat)
    )
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.ask_save_path = lambda: tmp_path / "model.yaml"  # type: ignore[method-assign]
    monkeypatch.setattr(main.engine_setup, "require", lambda: True)
    monkeypatch.setattr(main, "_start", lambda *_a: bool(main._say_ready("")) or True)
    qtbot.addWidget(main)
    main.show()
    return main


def _check(window: MainWindow) -> None:
    document = window.document
    window._validated(window._generation, validate(document.text, document.base_folder))


def _answers(window: MainWindow, *materials: str | None) -> list[tuple[str, set[str]]]:
    """Choose these materials, one for each question; return what is asked."""
    asked: list[tuple[str, set[str]]] = []
    waiting = list(materials)

    def ask(question: str = "", among: Sequence[LibraryMaterial] = ()) -> str | None:
        asked.append((question, {material.id for material in among}))
        return waiting.pop(0)

    window.ask_library_material = ask  # type: ignore[method-assign]
    return asked


def test_an_example_says_that_it_only_has_to_be_run(window: MainWindow, qtbot: QtBot) -> None:
    window.show_start()
    assert window.open_example("steel_wall")
    bar = window.ready_bar
    assert bar.isVisible() and "just run it" in bar.message.text()
    window.show_start()
    assert not bar.isVisible()
    window.leave_start()
    assert bar.isVisible()
    qtbot.mouseClick(bar.run_button, Qt.MouseButton.LeftButton)
    assert not bar.isVisible(), "it was run: nothing is left to say"


def test_a_model_that_is_not_complete_any_more_is_not_called_ready(window: MainWindow) -> None:
    assert window.open_example("steel_wall")
    text = window.document.text
    window.yaml_editor.setPlainText(text.replace("max_size: 2 cm", "max_size: 2 kg"))
    window.refresh()
    _check(window)
    assert not window.ready_bar.isVisible()
    window.yaml_editor.setPlainText(text)
    window.refresh()
    _check(window)
    assert window.ready_bar.isVisible()
    window.set_document(ModelDocument(TWO_PARTS))
    assert not window.ready_bar.isVisible(), "a model of the user is not an example"


def test_a_run_asks_the_material_of_each_part_and_goes_on(window: MainWindow) -> None:
    window.set_document(ModelDocument(TWO_PARTS))
    window.report_error = lambda text: pytest.fail(text)  # type: ignore[method-assign]
    asked = _answers(window, "metals/copper", "metals/copper")
    assert window.run_model()
    for _, offered in asked:
        assert {"metals/copper", "metals/carbon_steel_aisi_1020"} <= offered
    assert '"left" made of? (1 of 2)' in asked[0][0] and '"right"' in asked[1][0]
    assert window.document.value(("materials",)) == {
        "copper": {"library": "metals/copper", "regions": ["left", "right"]}
    }
    assert window.document.path is not None and window.document.path.is_file()


def test_only_the_materials_that_the_model_can_have_are_offered(window: MainWindow) -> None:
    """A table in temperature serves no model without a temperature, nor does a missing value."""
    beam = TWO_PARTS.replace("type: heat_transfer", "type: solid_mechanics_plane_stress")
    beam = beam.replace("type: temperature, ", "type: fixed, ").replace(", temperature: 300 K", "")
    window.set_document(ModelDocument(beam))
    window.report_error = lambda text: pytest.fail(text)  # type: ignore[method-assign]
    steel = "metals/carbon_steel_aisi_1020"  # chosen in spite of it: why not is said
    asked = _answers(window, steel, "metals/iron", "metals/iron")
    assert window.run_model()
    offered = asked[0][1]
    assert {"metals/iron", "metals/stainless_steel_aisi_304"} <= offered
    assert not {steel, "construction/clay_brick", "fluids/water"} & offered
    assert "tabulated in temperature" in asked[1][0] and "(1 of 2)" in asked[1][0]
    assert list(window.document.value(("materials",))) == ["iron"]


def test_giving_up_the_material_runs_nothing_and_says_nothing(window: MainWindow) -> None:
    window.set_document(ModelDocument(TWO_PARTS))
    window.report_error = lambda text: pytest.fail(text)  # type: ignore[method-assign]
    _answers(window, None)
    assert not window.run_model()
    assert window.document.text == TWO_PARTS


def test_the_material_is_asked_also_before_there_is_a_physics(window: MainWindow) -> None:
    text = TWO_PARTS.split("physics:")[0] + "physics: {}\nstudies: {}\n"
    window.set_document(ModelDocument(text))
    told: list[str] = []
    window.report_error = told.append  # type: ignore[method-assign]
    asked = _answers(window, "metals/copper", "metals/iron")
    assert not window.run_model()
    assert len(asked) == 2 and "not complete" in told[0]
    assert len(window.document.value(("materials",))) == 2


def test_an_error_comes_before_the_material(window: MainWindow) -> None:
    window.set_document(ModelDocument(TWO_PARTS.replace("300 K", "300 kg")))
    told: list[str] = []
    window.report_error = told.append  # type: ignore[method-assign]
    assert _answers(window) == []
    assert not window.run_model()
    assert "has errors" in told[0]


def test_the_button_of_the_results_asks_too(window: MainWindow) -> None:
    window.set_document(ModelDocument(TWO_PARTS))
    _check(window)
    window.go_to_step(Step.RESULTS)
    nothing = window.results_view.nothing
    assert nothing.run_button.isEnabled() and "made of" in nothing.reason.text()
    window.set_document(ModelDocument(TWO_PARTS.replace("300 K", "300 kg")))
    _check(window)
    assert not nothing.run_button.isEnabled() and "errors" in nothing.reason.text()


def test_the_mesh_step_says_that_nothing_is_to_be_done(window: MainWindow) -> None:
    window.set_document(ModelDocument(TWO_PARTS))
    _check(window)
    window.go_to_step(Step.MESH)
    said, action = window.meshing.bar.facts.text, window.step_bar.step_actions[Step.MESH]
    assert said().startswith("Nothing to do here: the mesh is made by itself when you run.")
    assert "\N{CHECK MARK}" in action.text() and "made by itself" in action.toolTip()
    window.set_document(ModelDocument(TWO_PARTS.replace("level: normal", "max_size: 2 kg")))
    _check(window)
    window.go_to_step(Step.MESH)
    assert "Nothing to do" not in said(), "its size is wrong"
