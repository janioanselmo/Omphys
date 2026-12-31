"""The text under the picture of the results: how high and how low, where and when."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtGui import QAccessible
from pytestqt.qtbot import QtBot

from omphys_gui.view3d import results_widget
from omphys_gui.view3d.results_widget import ResultsView

DATA = Path(__file__).resolve().parents[1] / "data"
DEGREE = "\N{DEGREE SIGN}C"
OVER = (
    f"Over the 11 steps saved: highest 70 {DEGREE} at x = 0 mm, at t = 600 s; "
    f"lowest 20 {DEGREE} everywhere, at t = 0 s."
)


@pytest.fixture
def view(qtbot: QtBot) -> ResultsView:
    widget = ResultsView(render=False)
    qtbot.addWidget(widget)
    return widget


def _wait(qtbot: QtBot, view: ResultsView) -> None:
    qtbot.waitUntil(lambda: not view.busy and not view._scanning, timeout=60_000)


def test_all_the_steps_of_a_small_run_are_read_without_being_asked_for(
    view: ResultsView, qtbot: QtBot
) -> None:
    said = []
    tell = view._tell
    view._tell = lambda text, detail="": (said.append(text), tell(text, detail))  # type: ignore
    view.open(DATA / "ramped_wall")
    _wait(qtbot, view)
    now, over = view.status.text().split("\n")
    assert now.startswith(f"Temperature, t = 600 s: highest 70 {DEGREE} at x = 0 mm; lowest ")
    assert over == OVER
    assert not any("Reading all the steps" in text for text in said)
    assert not view.fixed_box.isChecked() and view.span is None  # the colours are of the step
    view.frame_box.setCurrentIndex(0)
    _wait(qtbot, view)
    assert view.status.text() == (
        f"Temperature, t = 0 s: 20 {DEGREE}, the same everywhere.\n{OVER}"
    )


def test_a_large_run_is_read_only_when_it_is_asked_for(
    view: ResultsView, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(results_widget, "READ_AT_ONCE", 1000)
    view.open(DATA / "ramped_wall")
    _wait(qtbot, view)
    assert view.status.text().endswith("\nOnly this step was read: others may go higher or lower.")
    assert not view.ranges
    view.fixed_box.setChecked(True)
    _wait(qtbot, view)
    assert view.status.text().endswith(OVER)


def test_the_reading_is_given_up_with_the_run(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "ramped_wall")
    stop = view._scan._stop
    assert view._scanning and not stop.is_set()
    view.open(DATA / "heated_plate")
    assert stop.is_set() and not view._scanning
    _wait(qtbot, view)
    assert not view.ranges and "steps" not in view.status.text()


def test_the_text_is_of_what_is_shown(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "cantilever")
    _wait(qtbot, view)
    assert view.status.text() == (
        "Displacement (magnitude): highest 0.1602 mm in several places on tip; "
        "lowest 0 mm everywhere on clamped."
    )
    view.section_box.setCurrentIndex(view.section_box.findData("clip"))  # the clamped half
    said = view.status.text()
    assert said.startswith("Displacement (magnitude), in the part shown: highest 0.05027 mm ")
    assert "tip" not in said
    view.position_slider.setValue(100)
    assert "highest 0.1602 mm in several places on tip" in view.status.text()
    view.pages.setCurrentWidget(view.line_page)  # the section is of the picture
    assert "(magnitude), in the whole geometry: highest 0.1602 mm" in view.status.text()


def test_the_ends_are_not_looked_for_again_for_another_unit(
    view: ResultsView, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    view.open(DATA / "heated_plate")
    _wait(qtbot, view)

    def again(*_args: Any, **_how: Any) -> None:
        pytest.fail("looked for again")

    monkeypatch.setattr(results_widget, "find_ends", again)
    view.unit_box.chosen.emit("K")
    assert "highest 322 K" in view.status.text()


def test_a_mode_has_no_value(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "cantilever_modes")
    _wait(qtbot, view)
    said = view.status.text()
    assert said.startswith("Displacement (magnitude), mode 1: 40.86 Hz. Largest in several ")
    assert said.endswith("A mode shape has any scale.") and "highest" not in said


def test_a_screen_reader_reads_the_text(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "heated_plate")
    _wait(qtbot, view)
    spoken = QAccessible.queryAccessibleInterface(view.status)
    assert spoken.text(QAccessible.Text.Name) == view.status.text()


@pytest.mark.parametrize("run", ["ramped_wall", "cantilever_modes"])
def test_the_text_takes_no_width_and_steps_do_not_move_the_picture(
    view: ResultsView, qtbot: QtBot, run: str
) -> None:
    view.show()
    view.open(DATA / run)
    _wait(qtbot, view)
    assert view.status.minimumSizeHint().width() < view.minimumSizeHint().width() / 2
    view.resize(view.minimumSizeHint().width(), 500)
    qtbot.wait(50)
    view._redraw()
    qtbot.wait(50)
    assert view.status.height() >= view.status.heightForWidth(view.status.width())
    steps = range(view.frame_box.count())
    heights = []
    for step in (*steps, *steps):
        view.frame_box.setCurrentIndex(step)
        _wait(qtbot, view)
        qtbot.wait(5)
        heights.append(view.canvas.height())
    assert len(set(heights[len(steps) :])) == 1  # once the longest text was seen
