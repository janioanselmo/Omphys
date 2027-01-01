"""The line that says what changed since the run before, in the window."""

from __future__ import annotations

from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from omphys_gui.model.run_folders import RunFolders
from omphys_gui.qt.main_window import MainWindow

from .test_kept_runs import change, engine, results, run, window

__all__ = ["results", "window"]
ARROW = "\N{RIGHTWARDS ARROW}"
CHANGED = "Changed since the previous run: Mesh \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK}"


def said(window: MainWindow, qtbot: QtBot) -> str:
    qtbot.waitUntil(lambda: not window.run_band.looking, timeout=20_000)
    qtbot.wait(20)
    return "" if window.run_band.isHidden() else window.run_band.message.text()


def test_what_changed_is_said_and_both_are_seen(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    window.show()
    engine(window, tmp_path)
    run(window, qtbot)
    assert said(window, qtbot) == ""
    run(window, qtbot)  # the same again: there is nothing to compare
    assert said(window, qtbot) == ""
    change(window, "max_size: 2 mm", "max_size: 3 mm")
    run(window, qtbot)
    text = said(window, qtbot)
    assert text.startswith(CHANGED) and text.endswith(f" 2 mm {ARROW} 3 mm.")
    band, comparison = window.run_band, window.results_view.comparison
    assert band.button.isVisible() and band.button.text() == "See side by side"
    band.button.click()
    assert comparison.on and band.button.text() == "See only the latest"
    qtbot.waitUntil(lambda: comparison.pair is not None, timeout=20_000)
    assert "The values are the same in both runs." in window.results_view.status.text()
    change(window, "max_size: 3 mm", "max_size: 4 mm")
    run(window, qtbot)  # the new two
    assert said(window, qtbot).endswith(f" 3 mm {ARROW} 4 mm.") and comparison.on
    window.go_to_step(window._step.MESH)
    assert band.isHidden()
    window.go_to_step(window._step.RESULTS)
    assert band.isVisible()
    band.button.click()
    assert not comparison.on and band.button.text() == "See side by side"
    band.button.click()
    window.new_model()  # another model: nothing of this one is left
    assert not comparison.on and said(window, qtbot) == ""


@pytest.mark.parametrize("ends", ["fails", "hangs"])
def test_a_run_without_an_end_leaves_the_pair_and_is_told(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, ends: str
) -> None:
    window.show()
    engine(window, tmp_path)
    run(window, qtbot)
    change(window, "max_size: 2 mm", "max_size: 3 mm")
    run(window, qtbot)
    said(window, qtbot)
    window.run_band.button.click()
    change(window, "max_size: 3 mm", "max_size: 4 mm")
    engine(window, tmp_path, ends)
    assert window.run_model()
    if ends == "hangs":
        qtbot.waitUntil(lambda: "hangs" in str(window.log.toPlainText()) or window.running)
        qtbot.wait(500)
        window.abort_run()
    qtbot.waitUntil(lambda: not window.running, timeout=60_000)
    begins = "The run failed." if ends == "fails" else "The run was stopped."
    window.go_to_step(window._step.RESULTS)
    assert said(window, qtbot) == f"{begins} These results are from before the last change."
    assert window.results_view.comparison.on and window.run_band.button.isVisible()


def test_without_room_it_says_why_there_is_none(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window.show()
    engine(window, tmp_path)
    run(window, qtbot)
    monkeypatch.setattr(RunFolders, "_room", lambda _self: False)
    change(window, "max_size: 2 mm", "max_size: 3 mm")
    run(window, qtbot)
    assert said(window, qtbot) == "There is no disk space to keep the previous run."
    assert window.run_band.button.isHidden()


def test_a_run_of_another_space_is_not_put_beside(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, results: Path
) -> None:
    window.show()
    engine(window, tmp_path)
    run(window, qtbot)
    change(window, "max_size: 2 mm", "max_size: 3 mm")
    run(window, qtbot)
    said(window, qtbot)
    file = results / "heated_plate_previous" / "manifest.json"
    file.write_text(
        file.read_text(encoding="utf-8").replace('"space": "2d"', '"space": "3d"'),
        encoding="utf-8",
    )
    assert window.open_results(results / "heated_plate")
    text = said(window, qtbot)
    assert "that one is 3D and this one is 2D." in text and text.startswith(CHANGED)
    assert window.run_band.button.isHidden()
