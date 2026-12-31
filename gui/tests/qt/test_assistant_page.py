"""The page of the three questions: from the start page to a model that is ready to run."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QDialog
from pytestqt.qtbot import QtBot

from omphys_gui.model.assistant import MATERIALS, Body, Goal, model
from omphys_gui.model.document import ModelDocument
from omphys_gui.qt import main_window
from omphys_gui.qt.assistant import AssistantPage
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.materials import MaterialDialog

TITANIUM = "metals/titanium_ti6al4v"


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
    main.show()
    main.show_start()
    main.start_page.guided.click()
    return main


def _page(window: MainWindow) -> AssistantPage:
    assert window.assistant is not None
    return window.assistant


def test_the_answers_make_the_model(window: MainWindow) -> None:
    page = _page(window)
    assert window.at_start and page.isVisible() and window.step_bar.isHidden()
    page.goals[Goal.BENDING].click()
    page.bodies[Body.PIPE].click()
    page.materials["metals/copper"].click()
    assert "load of 10 N" in page.summary.text()
    page.make_button.click()
    assert not window.at_start
    assert window.document.text == model(Goal.BENDING, Body.PIPE, "metals/copper").text
    assert window.selected_path == ("parameters",)
    assert window.ready_bar.isVisible() and "Parameters" in window.ready_bar.message.text()


def test_every_question_has_an_answer_from_the_start(window: MainWindow) -> None:
    page = _page(window)
    for answers in (page.goals, page.bodies, page.materials):
        (chosen,) = [card for card in answers.values() if card.isChecked()]
        assert chosen.tick.isVisible(), "a sign, not colour alone"
    page.make_button.click()
    assert window.document.text == model(Goal.HEAT, Body.BAR, next(iter(MATERIALS))).text


def test_another_material_stays_while_it_can(window: MainWindow) -> None:
    page = _page(window)
    page.ask_material = lambda: None  # type: ignore[method-assign]
    page.other.click()
    assert next(iter(page.materials.values())).isChecked() and not page.other.isChecked()
    page.ask_material = lambda: TITANIUM  # type: ignore[method-assign]
    page.other.click()
    assert page.other.isChecked() and "Ti-6Al-4V" in page.other.accessibleName()
    page.goals[Goal.BENDING].click()
    assert page.material == TITANIUM
    page.ask_material = lambda: "polymers/pmma"  # type: ignore[method-assign]
    page.other.click()
    page.goals[Goal.CURRENT].click()  # nothing says how much current it carries
    assert page.material in MATERIALS and page.other.accessibleName() == "Another material..."


def test_the_library_offers_only_what_fits(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    def accept(dialog: MaterialDialog) -> int:
        dialog.line.setText("steel")
        seen.append(dialog.chosen())
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(MaterialDialog, "exec", accept)
    page = _page(window)
    page.goals[Goal.CURRENT].click()
    page.other.click()
    assert page.material == seen[0] == "metals/stainless_steel_aisi_304"
    assert page.materials[seen[0]].isChecked() and not page.other.isChecked()


def test_a_goal_without_its_module_is_not_offered(window: MainWindow) -> None:
    page = _page(window)
    page.offer({"solid_mechanics"})
    assert [goal for goal, card in page.goals.items() if not card.isHidden()] == [Goal.BENDING]
    assert page.goal is Goal.BENDING
    page.offer(None)
    assert not any(card.isHidden() for card in page.goals.values())


def test_a_changed_model_is_not_lost(window: MainWindow) -> None:
    window.set_document(ModelDocument("name: mine\n"))
    window.document.set_value(("name",), "changed")
    window.confirm_discard = lambda: False  # type: ignore[method-assign]
    window.show_assistant()
    _page(window).make_button.click()
    assert window.at_start and window.document.title == "changed"
    _page(window).back_button.click()
    assert window.start_page.isVisible() and window.start_page.back_button.isVisible()
    window.confirm_discard = lambda: True  # type: ignore[method-assign]


def test_the_page_is_used_with_the_keyboard(window: MainWindow, qtbot: QtBot) -> None:
    window.activateWindow()
    page = _page(window)
    card = page.goals[Goal.CURRENT]
    card.setFocus()
    qtbot.keyClick(card, Qt.Key.Key_Space)
    assert page.goal is Goal.CURRENT
    page.make_button.setFocus()
    qtbot.keyClick(page.make_button, Qt.Key.Key_Space)
    assert not window.at_start


@pytest.mark.parametrize("width", [700, 1366, 2000])
def test_no_card_is_cut(window: MainWindow, width: int) -> None:
    page = _page(window)
    window.resize(width, 720)
    QApplication.processEvents()
    page._arrange()
    QApplication.processEvents()
    cards = [*page.goals.values(), *page.bodies.values(), *page.materials.values(), page.other]
    for card in cards:
        assert card.width() >= card.sizeHint().width()
    left = {card.x() for card in cards}
    assert len(left) == page._columns, "the rows are in line"
