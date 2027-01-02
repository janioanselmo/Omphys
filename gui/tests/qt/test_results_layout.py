"""The page of the results leaves its room to the picture: the other controls are folded."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QAbstractButton, QLabel, QTabBar, QWidget
from pytestqt.qtbot import QtBot

from omphys_gui.model import language
from omphys_gui.qt.language import Translator
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.view3d.results_views import captured, show
from omphys_gui.view3d.results_widget import ANIMATION, CUT, DEFORMED, LINES, READ, ResultsView

from .test_accessibility import nameless, tab_walk, unreached

DATA = Path(__file__).resolve().parents[1] / "data"
GROUPS = (CUT, DEFORMED, LINES, READ, ANIMATION)
Opened = Callable[[str], ResultsView]


@pytest.fixture
def opened(qtbot: QtBot) -> Opened:
    def make(folder: str) -> ResultsView:
        view = ResultsView(render=False)
        qtbot.addWidget(view)
        view.show()
        view.open(DATA / folder)
        qtbot.waitUntil(lambda: not view.busy and not view.finding, timeout=60_000)
        return view

    return make


def _offered(view: ResultsView) -> set[str]:
    return {name for name, button in view.tools.buttons.items() if button.isVisible()}


def _marked(view: ResultsView) -> set[str]:
    return {name for name, button in view.tools.buttons.items() if "In use" in button.toolTip()}


@pytest.mark.parametrize(
    ("folder", "groups"),
    [
        ("heated_plate", {CUT, LINES, READ}),
        ("ramped_wall", {CUT, READ, ANIMATION}),  # along a line there is nothing to draw
        ("cantilever", {CUT, DEFORMED, LINES, READ}),
        ("cantilever_modes", {CUT, DEFORMED, LINES, READ, ANIMATION}),
    ],
)
def test_only_what_makes_sense_for_the_field_is_offered(
    opened: Opened, folder: str, groups: set[str]
) -> None:
    view = opened(folder)
    assert _offered(view) == groups
    assert view.tools.opened == "" and not _marked(view)
    assert view.field_box.isVisible() and view.frame_box.isVisible()


def test_every_control_is_in_a_group_that_can_be_opened(opened: Opened) -> None:
    view = opened("cantilever_modes")
    inside = {
        CUT: (view.section_box, view.axis_box, view.position_slider),
        DEFORMED: (view.warp_box, view.scale_box, view.auto_button),
        LINES: (view.arrows_box, view.streamlines_box, view.equal_box, view.count_box),
        READ: (view.readings.extremes_box, view.readings.point_edit),
        ANIMATION: (
            view.play_button,
            view.time_slider,
            view.speed_box,
            view.fixed_box,
        ),
    }
    for name in GROUPS:
        view.tools.buttons[name].click()
        assert view.tools.opened == name
        for other, widgets in inside.items():  # one at a time: a single row
            assert all(widget.isVisible() == (other == name) for widget in widgets), other
    view.tools.buttons[ANIMATION].click()
    assert view.tools.opened == "" and not view.play_button.isVisible()


def test_a_folded_group_says_what_is_in_use(opened: Opened, qtbot: QtBot) -> None:
    view = opened("cantilever")
    view.section_box.setCurrentIndex(1)
    view.warp_box.setChecked(True)
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    view.arrows_box.setChecked(True)
    assert _marked(view) == {CUT, DEFORMED, LINES}
    assert "In use: Clip, x" in view.tools.buttons[CUT].toolTip()
    assert "In use: Arrows" in view.tools.buttons[LINES].accessibleDescription()
    view.readings.point_edit.setText("1 m, 30 mm")
    qtbot.keyClick(view.readings.point_edit, Qt.Key.Key_Return)
    assert "In use: 1 m, 30 mm" in view.tools.buttons[READ].toolTip()
    assert view.tools.buttons[READ].accessibleName() == "Read values, in use"
    assert view.tools.buttons[CUT].accessibleName() == "Section, in use"
    view.readings.point_edit.clear()
    view.arrows_box.setChecked(False)
    view.section_box.setCurrentIndex(0)
    assert _marked(view) == {DEFORMED}
    assert view.tools.buttons[READ].accessibleName() == "Read values"


def test_the_button_that_plays_is_named_by_what_it_does_next(opened: Opened) -> None:
    view = opened("ramped_wall")
    assert view.play_button.accessibleName().startswith("Play the steps")
    view.play_button.setChecked(True)
    assert view.play_button.text() == "Pause"
    assert view.play_button.accessibleName().startswith("Pause the steps")
    view.play_button.setChecked(False)
    assert view.play_button.accessibleName().startswith("Play the steps")


def test_a_saved_view_marks_the_groups_that_it_sets(opened: Opened, qtbot: QtBot) -> None:
    view = opened("cantilever")
    view.section_box.setCurrentIndex(2)
    view.equal_box.setChecked(True)
    qtbot.waitUntil(lambda: not view.busy and not view.finding, timeout=60_000)
    kept = captured(view)
    view.section_box.setCurrentIndex(0)
    view.equal_box.setChecked(False)
    assert not _marked(view)
    show(view, kept)
    qtbot.waitUntil(lambda: not view.busy and not view.finding, timeout=60_000)
    assert _marked(view) == {CUT, LINES} and view.tools.opened == ""


def test_what_is_only_of_the_picture_goes_with_it(opened: Opened) -> None:
    view = opened("cantilever_modes")
    view.tools.open(CUT)
    view.pages.setCurrentWidget(view.line_page)
    assert _offered(view) == {READ, ANIMATION} and view.tools.opened == ""
    view.pages.setCurrentWidget(view.canvas)
    assert view.tools.opened == CUT and view.section_box.isVisible()


def test_the_group_left_open_is_open_the_next_time(opened: Opened) -> None:
    view = opened("ramped_wall")
    view.tools.buttons[ANIMATION].click()
    assert opened("heated_plate").tools.opened == ""  # a single instant has none
    again = opened("ramped_wall")
    assert again.tools.opened == ANIMATION and again.play_button.isVisible()
    again.tools.buttons[ANIMATION].click()
    assert opened("ramped_wall").tools.opened == ""


def test_the_normal_chosen_stays_when_the_animation_stops_at_a_step_being_read(
    opened: Opened, qtbot: QtBot
) -> None:
    view = opened("cantilever")
    view.section_box.setCurrentIndex(1)
    view.axis_box.setCurrentIndex(1)
    view.warp_box.setChecked(True)  # reads the displacement
    assert view.busy
    view._enable()
    assert view.axis_box.currentText() == "y" and _offered(view) >= {CUT, LINES}
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    assert view.display.section.axis == 1


@pytest.mark.parametrize("name", GROUPS)
def test_each_group_is_reached_and_used_by_the_keyboard(
    opened: Opened, qtbot: QtBot, name: str
) -> None:
    view = opened("cantilever_modes")
    button = view.tools.buttons[name]
    button.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.keyClick(button, Qt.Key.Key_Space)
    assert view.tools.opened == name and not nameless(view)
    walked = tab_walk(qtbot, view)
    assert not unreached(view, walked)
    order = [w for w in view._in_order() if w in walked]
    start = walked.index(order[0])  # the walk begins at another
    assert [w for w in walked[start:] + walked[:start] if w in order] == order


def _keys(root: QWidget) -> list[str]:
    """Return the letters that Alt takes among the texts that are seen."""
    texts = []
    for widget in root.findChildren(QWidget):
        if not widget.isVisible():
            continue
        if isinstance(widget, QAbstractButton) or (
            isinstance(widget, QLabel) and widget.buddy() is not None
        ):
            texts.append(widget.text())
        elif isinstance(widget, QTabBar):
            texts += [widget.tabText(i) for i in range(widget.count())]
    return [t[t.index("&") + 1].lower() for t in texts if "&" in t]


@pytest.mark.parametrize("code", ["en", "es", "pt_BR"])
def test_no_letter_of_alt_is_of_two_controls(
    opened: Opened, qapp: Any, code: str, request: pytest.FixtureRequest
) -> None:
    translator = Translator(qapp)
    language.use(code)
    qapp.installTranslator(translator)
    request.addfinalizer(lambda: (language.use("en"), qapp.removeTranslator(translator)))
    view = opened("cantilever_modes")
    for name in ("", *GROUPS):
        view.tools.open(name)
        keys = _keys(view)
        assert len(keys) == len(set(keys)), (name, sorted(keys))


def test_the_picture_has_most_of_a_1366_by_768_window(
    qtbot: QtBot, complete_schema: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    class Screen:
        def availableGeometry(self) -> QRect:  # noqa: N802 (Qt's name)
            return QRect(0, 0, 1366, 768)

    monkeypatch.setattr(MainWindow, "screen", lambda _self: Screen())
    window = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(window)
    window.resize(1366, 768)
    window.show()
    assert window.open_results(DATA / "cantilever_modes")
    view = window.results_view
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    qtbot.wait(50)
    row = view.field_box.height()
    folded = view.canvas.height()
    for name in GROUPS:
        view.tools.open(name)
        qtbot.wait(20)
        assert view.canvas.height() >= folded - 2 * row, name
    assert folded > view.height() / 2
    view.close_view()
