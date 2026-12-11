from __future__ import annotations

from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.panels import ProblemRow


@pytest.fixture
def window(qtbot: QtBot) -> MainWindow:
    main = MainWindow(load_schema=False)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    return main


def test_opens_an_example_and_fills_the_tree(window: MainWindow, examples: Path) -> None:
    assert window.open_file(examples / "bio" / "muscle_slab" / "model.yaml")
    assert window.windowTitle().startswith("model.yaml")
    assert not window.isWindowModified()
    top = [window.tree_model.item(row).text() for row in range(window.tree_model.rowCount())]
    assert top[:2] == ["muscle_slab", "Geometry"]
    assert "convection" in window.yaml_editor.toPlainText()
    window.select_path(("physics", "tissue", "boundary_conditions", 0, "external_temperature"))
    assert window.selected_path == ("physics", "tissue", "boundary_conditions", 0)
    assert "external_temperature: 25 degC" in window.settings.fragment.toPlainText()


def test_yaml_tab_edits_reach_the_tree_after_the_debounce(
    window: MainWindow, qtbot: QtBot
) -> None:
    window.yaml_editor.setPlainText("schema_version: 1\nname: renamed\nphysics: {}\n")
    assert window.document.value(("name",)) == "renamed"
    # The model node may carry a marker: the model is incomplete.
    qtbot.waitUntil(lambda: window.tree_model.item(0).text().endswith("renamed"), timeout=3000)
    window.yaml_editor.setPlainText("name: [broken\n")
    qtbot.waitUntil(lambda: len(window.problems.rows) == 1, timeout=3000)
    assert window.problems.rows[0].severity == "error"
    assert window.problems.rows[0].line is not None


def test_save_as_writes_the_text_and_clears_modified(
    window: MainWindow, tmp_path: Path, examples: Path
) -> None:
    source = examples / "thermal" / "heated_plate" / "model.yaml"
    window.open_file(source)
    target = tmp_path / "plate.yaml"
    assert window.save_as(target)
    assert target.read_bytes() == source.read_bytes()
    window.yaml_editor.appendPlainText("# a comment")
    assert window.isWindowModified()
    assert window.save()
    assert target.read_text(encoding="utf-8").endswith("# a comment")
    assert not window.isWindowModified()


def test_new_model_is_untitled(window: MainWindow) -> None:
    window.set_document(ModelDocument("name: x\n", Path("x.yaml")))
    window.new_model()
    assert window.document.path is None
    assert window.windowTitle().startswith("untitled")


def test_go_to_problem_selects_its_node_or_its_line(window: MainWindow, examples: Path) -> None:
    window.open_file(examples / "bio" / "muscle_slab" / "model.yaml")
    window.go_to_problem(ProblemRow("error", "bad", ("materials", "muscle", "library")))
    assert window.selected_path == ("materials", "muscle")
    window.go_to_problem(ProblemRow("error", "syntax", (), 3, 2))
    assert window.tabs.currentWidget() is window.yaml_editor
    assert window.yaml_editor.textCursor().blockNumber() == 2


def test_widgets_have_accessible_names(window: MainWindow) -> None:
    for widget in (window.tree, window.yaml_editor, window.problems, window.log, window.view):
        assert widget.accessibleName()


def test_main_opens_a_file_and_returns(monkeypatch: pytest.MonkeyPatch, examples: Path) -> None:
    from PySide6.QtWidgets import QApplication

    from omphys_gui.qt import app

    monkeypatch.setattr(QApplication, "exec", lambda self: 0)
    assert app.main([str(examples / "thermal" / "heated_plate" / "model.yaml")]) == 0
    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, MainWindow):
            widget.confirm_discard = lambda: True  # type: ignore[method-assign]
            widget.close()
