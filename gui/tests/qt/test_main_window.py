from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QStandardPaths
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import (
    QFileDialog,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolBar,
    QToolButton,
)
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.recent import Recent
from omphys_gui.qt import main_window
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
    window.yaml_editor.setPlainText("schema_version: 2\nname: renamed\nphysics: {}\n")
    assert window.document.value(("name",)) == "renamed"
    # The model node may carry a marker: the model is incomplete.
    qtbot.waitUntil(lambda: window.tree_model.item(0).text().endswith("renamed"), timeout=3000)
    window.yaml_editor.setPlainText("name: [broken\n")
    qtbot.waitUntil(lambda: len(window.problems.rows) == 1, timeout=3000)
    assert window.problems.rows[0].severity == "error"
    assert window.problems.rows[0].line is not None


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("name: x\nmesh: !!float abc\n", 2),
        ("name: x\nmesh: " + "[" * 3000 + "\n", 2),
        ("name: x\nmesh: # note\n  y\n\nphysics: {}\n", 2),
    ],
)
def test_a_file_that_the_forms_cannot_read_opens_with_its_problem(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, text: str, line: int
) -> None:
    file = tmp_path / "odd.yaml"
    file.write_text(text, encoding="utf-8", newline="")
    assert window.open_file(file)
    window.validate_now()
    qtbot.waitUntil(lambda: window.last_result is not None, timeout=10000)
    assert next((r.severity, r.line) for r in window.problems.rows) == ("error", line)
    assert window.yaml_editor.toPlainText() == text
    assert not window.isWindowModified()
    window.yaml_editor.selectAll()
    window.yaml_editor.insertPlainText("name: good\n")
    assert window.document.value(("name",)) == "good"
    window.undo()
    assert window.document.text == text
    assert window.problems.rows[0].line == line
    window.redo()
    assert window.document.value(("name",)) == "good"
    assert file.read_bytes().decode() == text


def test_a_file_that_is_not_utf8_says_the_line_and_leaves_the_model(
    window: MainWindow, tmp_path: Path
) -> None:
    file = tmp_path / "latin.yaml"
    file.write_bytes("name: x\ndescription: calor\nauthor: J\xe2nio\n".encode("latin-1"))
    said: list[str] = []
    window.report_error = said.append  # type: ignore[method-assign]
    before = window.document
    assert not window.open_file(file)
    assert "line 3" in said[0]
    assert "save it again as UTF-8" in said[0]
    assert window.document is before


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


def test_the_bar_has_what_is_done_most_with_a_name_and_its_key(window: MainWindow) -> None:
    bar = window.findChild(QToolBar, "actions")
    assert isinstance(bar, QToolBar)
    buttons = [bar.widgetForAction(a) for a in bar.actions() if not a.isSeparator()]
    names = [button.accessibleName() for button in buttons]
    assert names == [
        *("New", "Open", "Save", "Undo", "Redo"),
        *("Search", "Check model", "Run model", "Abort run"),
    ]
    assert all(name in button.toolTip() for name, button in zip(names, buttons, strict=True))
    for button in buttons:
        assert isinstance(button, QToolButton)
        assert not button.icon().isNull()
    words = [b.text() for b in buttons if isinstance(b, QToolButton)][5:]
    assert words == ["Add", "Check", "Run", "Stop"]


def test_check_shows_the_problems_in_front_of_the_log(qtbot: QtBot) -> None:
    main = MainWindow(load_schema=False, live_validation=True)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    qtbot.addWidget(main)
    main.show()
    main.log_dock.raise_()
    main.problems_dock.hide()
    main.yaml_editor.setPlainText("schema_version: 2\nname: bare\n")
    main.check_action.trigger()
    assert not main.problems_dock.isHidden()
    assert main.document.value(("name",)) == "bare"
    qtbot.waitUntil(lambda: main.last_result is not None, timeout=30000)
    assert main.findings
    main.close()


def test_a_second_text_of_the_tree_comes_after_the_first(window: MainWindow) -> None:
    """Also with an icon before them."""
    window.set_document(ModelDocument("schema_version: 2\nphysics: {wall: {type: heat}}\n"))
    window.select_path(("physics", "wall"))
    index = window.tree.currentIndex()
    delegate, plain = window.tree.itemDelegate(), QStyledItemDelegate()
    option = QStyleOptionViewItem()
    window.tree.initViewItemOption(option)
    pictures = []
    for painted in (plain, delegate):
        image = QImage(400, 24, QImage.Format.Format_RGB32)
        image.fill(0xFFFFFF)
        option.rect = image.rect()
        painter = QPainter(image)
        painted.paint(painter, option, index)
        painter.end()
        pictures.append(image)
    end = _last_drawn(pictures[0], pictures[0].width())
    changed = min(
        x
        for x in range(400)
        for y in range(24)
        if pictures[0].pixel(x, y) != pictures[1].pixel(x, y)
    )
    assert end < changed <= end + 24


def _last_drawn(image: QImage, width: int) -> int:
    """Return the last column with something on the background."""
    blank = image.pixel(width - 1, 0)
    return max(
        x for x in range(width) for y in range(image.height()) if image.pixel(x, y) != blank
    )


def test_opening_says_which_comments_an_edit_may_lose(window: MainWindow, tmp_path: Path) -> None:
    path = tmp_path / "model.yaml"
    path.write_text("name: a\nparameters: {x: 1 mm,  # one\n  y: 2 mm}\n", encoding="utf-8")
    assert window.open_file(path)
    assert "the comments of the lines 2;" in window.log.toPlainText()


def test_a_model_of_an_earlier_version_says_that_it_was_updated(
    window: MainWindow, tmp_path: Path
) -> None:
    file = tmp_path / "beam.yaml"
    old = "schema_version: 1\nname: beam\nphysics:\n  solid: {type: solid_mechanics}\n"
    file.write_text(old, encoding="utf-8", newline="")
    assert window.open_file(file)
    assert "discretization: {degree: 1}" in window.yaml_editor.toPlainText()
    assert window.isWindowModified()
    said = window.log.toPlainText()
    assert "is of an earlier version of Omphys" in said
    assert "beam.yaml.bak" in said and "physics.solid" in said
    bar = window.format_bar
    assert not bar.isHidden()
    assert "beam.yaml.bak" in bar.message.text() and "1.x does not open" in bar.message.text()
    assert file.read_text(encoding="utf-8") == old
    window.show_start()
    assert bar.isHidden()
    window.leave_start()
    assert not bar.isHidden()
    assert window.save()
    assert bar.isHidden()
    assert file.with_name("beam.yaml.bak").read_text(encoding="utf-8") == old
    assert window.open_file(file)
    assert not window.isWindowModified()
    assert bar.isHidden()


def test_the_message_of_an_updated_model_can_be_closed(window: MainWindow) -> None:
    window.set_document(ModelDocument("schema_version: 1\nname: bare\nphysics: {}\n"))
    assert not window.format_bar.isHidden()  # though nothing but the version changed
    assert ".bak" not in window.format_bar.message.text()  # it has no file
    window.format_bar.button.click()
    assert window.format_bar.isHidden()


def test_a_new_model_is_saved_in_the_last_folder_or_in_documents(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    documents, last = tmp_path / "Documents", tmp_path / "last"
    documents.mkdir()
    last.mkdir()
    monkeypatch.setattr(QStandardPaths, "writableLocation", lambda _where: str(documents))
    monkeypatch.setattr(main_window, "_recent_files", lambda: ())
    asked: list[str] = []

    def ask(_parent: object, _title: str, start: str, _filter: str) -> tuple[str, str]:
        asked.append(start)
        return "", ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", ask)
    window.set_document(ModelDocument())
    window.save_as()
    assert Path(asked[-1]).parent == documents
    gone = Recent(tmp_path / "gone" / "a.yaml", "a")
    monkeypatch.setattr(main_window, "_recent_files", lambda: (gone, Recent(last / "b.yaml", "b")))
    window.save_as()
    assert Path(asked[-1]).parent == last


OF_1 = """\
schema_version: 1
name: beam
geometry:
  space: 2d
  regions: [bar]
  boundaries: [wall, tip]
  source: {primitive: rectangle, size: [1 m, 1 m], sides: {wall: xmin, tip: xmax}}
mesh: {max_size: 0.5 m}
materials:
  steel: {regions: bar, properties: {youngs_modulus: 200 GPa, poissons_ratio: 0.3}}
physics:
  solid:
    type: solid_mechanics
    boundary_conditions:
      - {type: fixed, boundaries: wall}
studies:
  load: {steps: [{type: stationary}]}
"""


def _check(window: MainWindow) -> None:
    """Check the text now, as the worker does a moment after it is typed."""
    window._flush_text()
    window._check_now()


def test_a_text_of_an_earlier_version_is_updated_when_it_is_put_right(
    window: MainWindow, tmp_path: Path
) -> None:
    file = tmp_path / "beam.yaml"
    broken = OF_1.replace("materials:", "materials: [")
    file.write_text(broken, encoding="utf-8", newline="")
    assert window.open_file(file)
    assert window.format_bar.isHidden()
    window.yaml_editor.selectAll()
    window.yaml_editor.insertPlainText(OF_1)
    _check(window)
    now = window.yaml_editor.toPlainText()
    assert now.startswith("schema_version: 2") and "discretization: {degree: 1}" in now
    assert not window.format_bar.isHidden()
    assert "beam.yaml.bak" in window.format_bar.message.text()
    window.undo()  # the edit and the update together
    assert window.yaml_editor.toPlainText() == broken
    _check(window)
    assert window.format_bar.isHidden()
    window.redo()
    _check(window)
    assert window.yaml_editor.toPlainText() == now
    assert not window.format_bar.isHidden()
    assert window.save()
    assert file.with_name("beam.yaml.bak").read_text(encoding="utf-8") == broken


def test_a_text_of_an_earlier_version_with_errors_is_left_to_who_types_it(
    window: MainWindow,
) -> None:
    unfinished = OF_1.replace("regions: bar", "regions: baz")
    window.yaml_editor.setPlainText(unfinished)
    _check(window)
    assert window.yaml_editor.toPlainText() == unfinished


def test_a_recovered_model_says_that_its_file_is_of_an_earlier_version(
    window: MainWindow, tmp_path: Path
) -> None:
    file = tmp_path / "beam.yaml"
    left = ModelDocument(OF_1, file)
    left.update()
    window.set_document(ModelDocument.recovered(left.text, file, OF_1))
    assert not window.format_bar.isHidden()
    assert "beam.yaml.bak" in window.format_bar.message.text()


def test_a_model_of_a_module_that_is_not_installed_says_why_it_stays(
    window: MainWindow, tmp_path: Path
) -> None:
    file = tmp_path / "beam.yaml"
    old = OF_1.replace("solid_mechanics", "of_another_module")
    file.write_text(old, encoding="utf-8", newline="")
    assert window.open_file(file)
    assert window.yaml_editor.toPlainText() == old
    assert "of_another_module (physics.solid)" in window.format_bar.message.text()
    assert not window.format_bar.isHidden()
    assert window.save()
    assert file.read_text(encoding="utf-8") == old
