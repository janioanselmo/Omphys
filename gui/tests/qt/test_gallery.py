"""The gallery of examples: how it is reached, filtered, read and left."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QLabel
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.gallery import GALLERY, Subject
from omphys_gui.qt import main_window
from omphys_gui.qt.gallery import GalleryPage
from omphys_gui.qt.main_window import MainWindow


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
    main.resize(1366, 728)
    main.show()
    main.show_start()
    return main


@pytest.fixture
def page(window: MainWindow) -> GalleryPage:
    window.start_page.gallery_button.click()
    assert window.gallery is not None
    QApplication.processEvents()
    return window.gallery


def test_nothing_is_made_until_it_is_asked_for(window: MainWindow) -> None:
    assert window.gallery is None
    window.gallery_action.trigger()
    assert window.gallery is not None and window.gallery.isVisible()


@pytest.mark.parametrize("name", GALLERY)
def test_a_click_opens_an_example_as_a_new_model(
    window: MainWindow, page: GalleryPage, name: str
) -> None:
    page.cards[name].click()
    assert not window.at_start and window.document.title == name
    assert window.document.path is None and window.document.untouched
    assert window.tree_dock.isVisible() and window.footer.isVisible()


def test_a_changed_model_is_not_lost(window: MainWindow) -> None:
    window.leave_start()
    window.set_document(ModelDocument("name: mine\n"))
    window.gallery_action.trigger()
    assert window.gallery is not None and window.tree_dock.isHidden()
    window.confirm_discard = lambda: False  # type: ignore[method-assign]
    window.gallery.cards["busbar"].click()
    assert window.gallery.isVisible() and window.document.title == "mine"
    window.gallery.back_button.click()
    assert window.start_page.isVisible() and window.start_page.back_button.isVisible()
    window.start_page.back_button.click()
    assert window.document.title == "mine" and window.tree_dock.isVisible()
    window.confirm_discard = lambda: True  # type: ignore[method-assign]


def test_only_the_pictures_that_are_seen_are_read(page: GalleryPage) -> None:
    page.grab()
    read = [name for name, card in page.cards.items() if card.picture.loaded]
    assert read and read == list(page.cards)[: len(read)] and len(read) < len(page.cards)


def test_the_subject_and_the_search_filter_the_cards(page: GalleryPage) -> None:
    def seen() -> list[str]:
        return [name for name, card in page.cards.items() if not card.isHidden()]

    assert seen() == list(GALLERY)
    page.subjects[Subject.FLUIDS].click()
    assert seen() == ["lid_driven_cavity", "heated_pipe", "heated_cavity"]
    page.search.setText("water")
    assert seen() == ["lid_driven_cavity", "heated_pipe"]
    page.search.setText("no such thing")
    assert seen() == [] and page.nothing.isVisible()
    page.search.clear()
    page.subjects[None].click()
    assert seen() == list(GALLERY) and not page.nothing.isVisible()


def test_it_is_used_with_the_keyboard(window: MainWindow, page: GalleryPage, qtbot: QtBot) -> None:
    window.activateWindow()
    cards = list(page.cards.values())
    assert window.focusWidget() is page.search
    seen = []
    for _ in range(12):
        qtbot.keyClick(window.focusWidget(), Qt.Key.Key_Tab)
        seen.append(window.focusWidget())
        if seen[-1] is cards[1]:
            break
    assert seen[-2:] == cards[:2]
    qtbot.keyClick(cards[1], Qt.Key.Key_Left)
    assert window.focusWidget() is cards[0]
    qtbot.keyClick(cards[0], Qt.Key.Key_Left)
    assert window.focusWidget() is cards[0]
    qtbot.keyClick(cards[0], Qt.Key.Key_Down)
    below = cards[page.columns]
    assert window.focusWidget() is below
    assert (
        page.area.viewport()
        .rect()
        .contains(below.mapTo(page.area.viewport(), below.rect().center()))
    )
    qtbot.keyClick(below, Qt.Key.Key_Return)
    assert window.document.title == list(GALLERY)[page.columns]


def test_the_subject_chosen_is_seen_in_both_themes(page: GalleryPage) -> None:
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    before = app.palette()
    try:
        for ground in ("#f0f0f0", "#2d2d2d"):
            app.setPalette(QPalette(QColor(ground)))
            page.subjects[Subject.HEAT].click()
            chosen, other = page.subjects[Subject.HEAT], page.subjects[None]
            role = QPalette.ColorRole
            assert chosen.palette().color(role.Button) == app.palette().color(role.Highlight)
            assert other.palette().color(role.Button) != app.palette().color(role.Highlight)
    finally:
        app.setPalette(before)


def test_escape_takes_back_the_search_and_then_the_page(
    window: MainWindow, page: GalleryPage, qtbot: QtBot
) -> None:
    page.search.setText("beam")
    qtbot.keyClick(page.search, Qt.Key.Key_Escape)
    assert page.search.text() == "" and page.isVisible()
    qtbot.keyClick(page.search, Qt.Key.Key_Escape)
    assert window.start_page.isVisible()


def test_each_card_says_its_name_and_what_it_is_about(page: GalleryPage) -> None:
    for name, card in page.cards.items():
        example = GALLERY[name]
        assert card.accessibleName() == example.title
        assert card.accessibleDescription() == f"{example.sentence} {example.details}"


@pytest.mark.parametrize("times", [1.0, 1.5])
@pytest.mark.parametrize("width", [800, 1366, 1920])
def test_no_word_is_cut(window: MainWindow, page: GalleryPage, times: float, width: int) -> None:
    font = page.font()
    font.setPointSizeF(font.pointSizeF() * times)
    page.setFont(font)
    window.resize(width, 728)
    QApplication.processEvents()
    page._arrange()
    QApplication.processEvents()
    assert page.columns >= (2 if width >= 1366 and times == 1.0 else 1)
    room = page.area.viewport().width()
    for card in page.cards.values():
        assert card.mapTo(page.area.viewport(), card.rect().topRight()).x() < room
        for label in card.findChildren(QLabel):
            assert label.height() >= label.heightForWidth(label.width())
            assert label.geometry().bottom() < card.height()
