"""The start page: what it offers, how it is left, by the mouse and by the keyboard."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.validation import ValidationResult
from omphys_gui.qt import main_window
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.panels import contrast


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
    qtbot.addWidget(main)
    main.auto_preview = False
    main.show()
    main.show_start()
    return main


def _no_question(_title: str) -> Any:
    raise AssertionError("nothing of the user would be lost")


@pytest.mark.parametrize("space", ["2d", "2d_axisymmetric", "3d"])
def test_a_space_starts_a_model_with_one_click(window: MainWindow, space: str) -> None:
    window.ask_to_save = _no_question  # type: ignore[method-assign]
    assert window.at_start and window.tree_dock.isHidden() and window.step_bar.isHidden()
    window.start_page.cards[space].click()
    assert not window.at_start
    assert window.document.value(("geometry", "space")) == space
    assert window.tree_dock.isVisible() and window.step_bar.isVisible()
    assert window.footer.isVisible() and window.problems_dock.isHidden()


@pytest.mark.parametrize("name", ["heated_plate", "joule_wire", "cantilever", "lid_driven_cavity"])
def test_an_example_opens_as_a_new_model(window: MainWindow, name: str) -> None:
    window.ask_to_save = _no_question  # type: ignore[method-assign]
    window.start_page.cards[name].click()
    assert not window.at_start and window.document.title == name
    assert window.document.path is None, "saving must ask where, never write over the example"
    window.show_start()  # and it is left without a question, for nothing was changed
    window.start_page.cards["3d"].click()
    assert window.document.untouched


def test_a_changed_model_waits_behind_the_page(window: MainWindow) -> None:
    window.confirm_discard = lambda: True  # type: ignore[method-assign]  # when it closes
    window.leave_start()
    window.show_start()
    assert not window.start_page.back_button.isVisible()
    window.leave_start()
    window.set_document(ModelDocument("name: mine\n"))
    window.start_action.trigger()
    assert window.at_start
    window.start_page.back_button.click()
    assert not window.at_start and window.document.title == "mine"
    assert "untitled" in window.windowTitle()


def test_the_page_says_nothing_of_the_model_behind_it(window: MainWindow) -> None:
    window._validated(window._generation, ValidationResult((), 0.1))
    assert window.statusBar().currentMessage() == ""
    window.start_page.cards["3d"].click()
    window._validated(window._generation, ValidationResult((), 0.1))
    assert window.statusBar().currentMessage()


def test_the_last_models_are_offered_without_looking_for_their_files(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window.confirm_discard = lambda: True  # type: ignore[method-assign]
    files = [tmp_path / f"case{n}" / "model.yaml" for n in range(3)]
    for file in files:
        file.parent.mkdir()
        file.write_text(f"name: model{file.parent.name[-1]}\n", encoding="utf-8")
        assert window.open_file(file)
    files[1].unlink()
    with monkeypatch.context() as patch:  # a drive that is off would hold the window
        for name in ("is_file", "exists", "stat", "open", "resolve"):
            patch.setattr(Path, name, lambda self, *_a, **_k: pytest.fail(f"reads {self}"))
        window.show_start()
    buttons = window.start_page.recent_buttons
    assert [b.accessibleName() for b in buttons] == ["model2", "model1", "model0"]
    folders = [b.where for b in buttons]
    assert [f.text() for f in folders] == [f"{tmp_path.name}/case{n}" for n in (2, 1, 0)]
    for label in folders:
        softer = label.palette().color(label.foregroundRole())
        assert softer != window.palette().color(label.foregroundRole())
        assert contrast(softer, window.palette().color(window.backgroundRole())) >= 4.5
    told: list[str] = []
    window.report_error = told.append  # type: ignore[method-assign]
    buttons[1].click()
    assert window.at_start and "Cannot open" in told[0] and str(files[1]) in told[0]
    buttons[2].click()
    assert window.document.title == "model0" and not window.at_start


def test_the_page_is_used_with_the_keyboard(window: MainWindow, qtbot: QtBot) -> None:
    window.activateWindow()
    page = window.start_page
    cards = [page.guided, *page.cards.values()]
    assert window.focusWidget() is cards[0]
    seen = []
    for _ in cards:
        seen.append(window.focusWidget())
        qtbot.keyClick(window.focusWidget(), Qt.Key.Key_Tab)
    assert seen == cards
    qtbot.keyClick(cards[2], Qt.Key.Key_Space)
    assert window.document.value(("geometry", "space")) == "2d_axisymmetric"


def test_each_space_has_its_own_drawing(window: MainWindow) -> None:
    cards = window.start_page.cards
    assert len({cards[space]._drawing for space in ("2d", "2d_axisymmetric", "3d")}) == 3


def test_each_card_says_its_name_and_what_it_is_about(window: MainWindow) -> None:
    for card in (window.start_page.guided, *window.start_page.cards.values()):
        assert card.accessibleName() and card.accessibleDescription()


@pytest.mark.parametrize("times", [1.0, 1.5])
@pytest.mark.parametrize("width", [700, 1280, 2000])
def test_no_card_is_cut_or_out_of_the_page(
    window: MainWindow, qtbot: QtBot, times: float, width: int
) -> None:
    page = window.start_page
    font = page.font()
    font.setPointSizeF(font.pointSizeF() * times)
    page.setFont(font)
    window.resize(width, 760)
    QApplication.processEvents()
    page._arrange()
    QApplication.processEvents()
    for card in (page.guided, *page.cards.values()):
        assert card.width() >= card.sizeHint().width()
        assert card.height() >= card.sizeHint().height()
    cards = list(page.cards.values())
    left = cards[0].mapTo(page, QPoint(0, 0)).x()
    right = max(card.mapTo(page, QPoint(card.width(), 0)).x() for card in cards)
    room = page.viewport().width()
    if page.horizontalScrollBar().maximum() == 0:
        assert abs(left - (room - right)) <= 2, "the page is in the middle"
    if width >= 1280:
        assert page.horizontalScrollBar().maximum() == 0


def test_a_command_about_the_model_shows_it(window: MainWindow) -> None:
    window.add_menus.search_requested.disconnect(window.search_to_add)
    window.add_menus.search_action.trigger()
    assert not window.at_start
    window.show_start()
    window.check_action.trigger()
    assert not window.at_start and window.problems_dock.isVisible()


def test_the_file_offered_has_the_name_of_the_model(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """And a file that the dialog did not ask about is not written over without a question."""
    offered: list[str] = []
    typed = tmp_path / "wall"

    def dialog(_parent: Any, _title: str, start: str, _filter: str) -> tuple[str, str]:
        offered.append(Path(start).name)
        return str(typed), ""

    monkeypatch.setattr(main_window.QFileDialog, "getSaveFileName", dialog)
    assert window.open_example("steel_wall")
    assert window.ask_save_path() == tmp_path / "wall.yaml"
    window.set_document(ModelDocument.new("2d"))
    window.ask_save_path()
    assert offered == ["steel_wall.yaml", "model.yaml"]

    there = tmp_path / "wall.yaml"
    there.write_text("mine", encoding="utf-8")
    asked: list[Path] = []
    window.ask_to_replace = lambda path: bool(asked.append(path))  # type: ignore[method-assign,func-returns-value]
    assert not window.save_as()
    assert asked == [there] and there.read_text(encoding="utf-8") == "mine"
