"""An animation saved for real, read back, and the dialog and the row of the results view."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from functools import cache
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import pyvista as pv
from PIL import Image
from PySide6.QtWidgets import QDialogButtonBox
from pytestqt.qtbot import QtBot

from omphys_gui.model.graphics import GraphicsCheck, check_graphics
from omphys_gui.model.results import open_results
from omphys_gui.model.video import SWING_PICTURES, VideoJob, export_video, find_ffmpeg
from omphys_gui.qt import video as video_module
from omphys_gui.qt.video import VideoDialog
from omphys_gui.view3d.results import COLOUR_MAP, ResultsScene
from omphys_gui.view3d.results_widget import ResultsView

DATA = Path(__file__).resolve().parents[1] / "data"
WALL = {"results": str(DATA / "ramped_wall"), "field": "heating_heat"}
MODES = {"results": str(DATA / "cantilever_modes"), "field": "modes_solid"}
SMALL = {"width": 320, "height": 240}


@cache
def draws() -> bool:
    return check_graphics().ok


needs_opengl = pytest.mark.skipif("not draws()", reason="VTK cannot draw here (no OpenGL)")


def test_continuous_integration_draws() -> None:
    """So that the tests below cannot all be skipped there without a word.

    On Linux: GitHub's Windows machines have no OpenGL that VTK can use.
    """
    if not os.environ.get("CI") or sys.platform != "linux":
        pytest.skip("only in continuous integration, on Linux")
    check = check_graphics()
    assert check.ok, check.reason


def _pictures(path: Path) -> list[Any]:
    with Image.open(path) as gif:
        found = []
        for place in range(gif.n_frames):  # type: ignore[attr-defined]
            gif.seek(place)
            found.append(np.asarray(gif.convert("RGB")).astype(int))
    return found


def _changed(one: Any, other: Any, by: int = 40) -> int:
    """Return how many pixels differ by more than ``by`` of 255."""
    return int((np.abs(one - other).max(axis=2) > by).sum())


@needs_opengl
def test_a_gif_of_the_steps_chosen(tmp_path: Path) -> None:
    target = tmp_path / "wall.gif"
    seen: list[tuple[str, int, int]] = []
    job = VideoJob(**WALL, target=str(target), format="gif", frames=(0, 5, 10), rate=5, **SMALL)
    outcome = export_video(job, lambda *state: seen.append(state))
    assert outcome.ok, outcome.problem
    assert outcome.pictures == 3 and not outcome.notes
    # The range is that of all the 11 steps, though 3 are shown.
    assert seen[:11] == [("range", n, 11) for n in range(1, 12)]
    assert seen[11:14] == [("pictures", n, 3) for n in range(1, 4)]
    assert seen[14:] == [("writing", n, 3) for n in range(1, 4)]
    pictures = _pictures(target)
    assert [p.shape for p in pictures] == [(240, 320, 3)] * 3
    with Image.open(target) as gif:
        assert (gif.info["duration"], gif.info["loop"]) == (200, 0)
    # The wall in the middle of the picture heats up; the colour bar below stays the same.
    middle = [p[100:140] for p in pictures]
    assert _changed(middle[0], middle[1]) > 100 and _changed(middle[1], middle[2]) > 100
    bars = [p[-20:] for p in pictures]
    assert all(_changed(a, b, by=0) == 0 for a, b in pairwise(bars))
    assert (pictures[0][5, 200] == 255).all()
    assert list(tmp_path.iterdir()) == [target]


@needs_opengl
def test_pictures_of_a_mode_that_swings(tmp_path: Path) -> None:
    target = tmp_path / "mode"
    outcome = export_video(
        VideoJob(**MODES, target=str(target), format="png", frames=(0,), **SMALL)
    )
    assert outcome.pictures == SWING_PICTURES, outcome.problem
    files = sorted(target.iterdir())
    assert [f.name for f in files] == [f"{n:04d}.png" for n in range(1, SWING_PICTURES + 1)]
    pictures = [np.asarray(Image.open(f)).astype(int) for f in files]
    half = SWING_PICTURES // 2
    assert _changed(pictures[0], pictures[half]) > 200  # from one side to the other
    assert _changed(pictures[1], pictures[-1]) < 20  # and back: the same place
    assert _off_the_scale(pictures[1]) < 0.5  # 0.21, its lines; with a light, 1


def _off_the_scale(picture: Any) -> float:
    """Return the share of the coloured pixels whose colour the scale does not have."""
    scale = np.asarray(pv.LookupTable(COLOUR_MAP).values)[:, :3].astype(int)
    body = picture[: int(0.7 * len(picture))].reshape(-1, 3)  # not the scale itself
    coloured = body[np.ptp(body, axis=1) > 40]
    assert len(coloured) > 200
    away = np.abs(coloured[:, None] - scale[None]).max(axis=2).min(axis=1)
    return float((away > 4).mean())


@needs_opengl
def test_steps_that_are_lost_are_left_out_and_said(tmp_path: Path) -> None:
    folder = tmp_path / "run"
    shutil.copytree(DATA / "ramped_wall", folder)
    (folder / "heating_heat000001.pvtu").unlink()
    target = tmp_path / "wall.gif"
    lost = VideoJob(str(folder), "heating_heat", str(target), "gif", (0, 1, 10), **SMALL)
    outcome = export_video(lost)
    assert outcome.pictures == 2 == len(_pictures(target))
    assert "t = 60 s: heating_heat000001.pvtu is missing" in outcome.notes[0]
    only = VideoJob(str(folder), "heating_heat", str(tmp_path / "b.gif"), "gif", (1,), **SMALL)
    assert "is missing" in export_video(only).problem
    assert not (tmp_path / "b.gif").exists()


@needs_opengl
@pytest.mark.skipif(not find_ffmpeg(), reason="no ffmpeg (on the PATH or OMPHYS_FFMPEG)")
def test_an_mp4_read_back(tmp_path: Path) -> None:
    target = tmp_path / "mode.mp4"
    ffmpeg = find_ffmpeg()
    job = VideoJob(**MODES, target=str(target), format="mp4", frames=(0,), ffmpeg=ffmpeg, **SMALL)
    outcome = export_video(job)
    assert outcome.ok, outcome.problem
    read = [ffmpeg, "-loglevel", "error", "-i", str(target)]
    as_rgb = ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = subprocess.run([*read, *as_rgb], capture_output=True, check=True).stdout
    pictures = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 240, 320, 3).astype(int)
    assert len(pictures) == SWING_PICTURES
    assert _changed(pictures[0], pictures[SWING_PICTURES // 2]) > 200
    assert np.median(pictures[0]) >= 253  # the background is still white


@needs_opengl
def test_a_program_that_is_not_ffmpeg(tmp_path: Path) -> None:
    target = tmp_path / "mode.mp4"
    for program, why in ((sys.executable, "cannot write MP4"), ("no-such-ffmpeg", "cannot start")):
        job = VideoJob(**MODES, target=str(target), format="mp4", frames=(0,), ffmpeg=program)
        assert why in export_video(job).problem
    assert list(tmp_path.iterdir()) == []


def _dialog(qtbot: QtBot, run: str, folder: Path, shown: int = 0) -> VideoDialog:
    shutil.copytree(DATA / run, folder)
    dialog = VideoDialog(None, folder, open_results(folder).fields[0], shown, 10)
    qtbot.addWidget(dialog)
    return dialog


def _format(dialog: VideoDialog, kind: str) -> None:
    dialog.format_box.setCurrentIndex(dialog.format_box.findData(kind))


def _save(dialog: VideoDialog) -> Any:
    return dialog.buttons.button(QDialogButtonBox.StandardButton.Save)


def test_the_dialog_says_what_it_will_write(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(video_module, "find_ffmpeg", lambda: "")
    dialog = _dialog(qtbot, "ramped_wall", tmp_path / "run")
    assert dialog.path_edit.text() == str(tmp_path / "run" / "heating_heat.gif")
    assert dialog.note.text() == "11 pictures, 1.1 s." and _save(dialog).isEnabled()
    dialog.first_box.setCurrentIndex(2)
    dialog.every_box.setValue(4)
    dialog.rate_box.setValue(2)
    assert dialog.job.frames == (2, 6, 10) and dialog.note.text() == "3 pictures, 1.5 s."
    dialog.last_box.setCurrentIndex(1)
    assert "after the last" in dialog.note.text() and not _save(dialog).isEnabled()
    dialog.last_box.setCurrentIndex(10)
    _format(dialog, "mp4")
    assert "needs the ffmpeg program" in dialog.note.text() and not _save(dialog).isEnabled()
    _format(dialog, "png")
    assert dialog.path_edit.text() == str(tmp_path / "run" / "heating_heat")
    assert dialog.note.text() == "3 pictures." and not dialog.rate_box.isEnabled()
    dialog.path_edit.setText(str(tmp_path / "run"))  # the results themselves
    assert "choose a new folder" in dialog.note.text()
    dialog.path_edit.setText(str(tmp_path / "none" / "a"))
    assert "folder that exists" in dialog.note.text() and not _save(dialog).isEnabled()


def test_the_dialog_asks_before_it_replaces(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dialog = _dialog(qtbot, "cantilever_modes", tmp_path / "run", shown=2)
    assert dialog.job.frames == (2,) and dialog.every_box.isHidden()
    assert dialog.job.look == "plain" and dialog.job.swings == 1
    assert "24 pictures, 2.4 s: one oscillation" in dialog.note.text()
    Path(dialog.path_edit.text()).touch()
    asked: list[Path] = []
    monkeypatch.setattr(dialog, "confirm_replace", lambda path: bool(asked.append(path)))
    _save(dialog).click()
    assert asked and dialog.result() == 0
    monkeypatch.setattr(dialog, "confirm_replace", lambda _path: True)
    _save(dialog).click()
    assert dialog.result() == 1


def test_slow_motion_and_the_texts_of_a_phone(qtbot: QtBot, tmp_path: Path) -> None:
    dialog = _dialog(qtbot, "cantilever_modes", tmp_path / "run")
    assert (dialog.job.text, dialog.job.label, dialog.job.bar) == (1.0, True, True)
    dialog.speed_box.setCurrentIndex(2)
    assert dialog.job.swing_pictures == 96 and "96 pictures, 9.6 s" in dialog.note.text()
    dialog.size_box.setCurrentIndex(dialog.size_box.findData("vertical"))
    dialog.size_box.activated.emit(dialog.size_box.currentIndex())
    assert dialog.job.text == 2.0 and dialog.picture_size == (1080, 1920)
    dialog.text_box.setCurrentIndex(dialog.text_box.findData("none"))
    dialog.size_box.activated.emit(dialog.size_box.currentIndex())  # what was chosen stays
    assert (dialog.job.text, dialog.job.label, dialog.job.bar) == (1.0, False, False)
    _format(dialog, "picture")
    assert dialog.speed_box.isHidden()


def test_a_steady_solid_makes_a_video_by_turning(qtbot: QtBot, tmp_path: Path) -> None:
    shutil.copytree(DATA / "cantilever", tmp_path / "run")
    field = open_results(tmp_path / "run").fields[0]
    flat = VideoDialog(None, tmp_path / "run", field, 0, 10, plays=False)
    qtbot.addWidget(flat)
    assert flat.format_box.count() == 1 and flat.around_box.isHidden()
    dialog = VideoDialog(None, tmp_path / "run", field, 0, 10, plays=False, solid=True)
    qtbot.addWidget(dialog)
    assert dialog.format == "picture" and dialog.job.arc == 0.0
    _format(dialog, "gif")  # which chooses the look that turns
    assert dialog.look == "presentation" and dialog.around_box.isChecked()
    assert (dialog.job.arc, dialog.job.arc_pictures) == (30.0, 240)
    assert dialog.note.text() == "240 pictures, 8 s." and _save(dialog).isEnabled()
    dialog.look_box.setCurrentIndex(0)
    assert "Nothing moves here" in dialog.note.text() and not _save(dialog).isEnabled()


def test_an_animation_may_turn_too(qtbot: QtBot, tmp_path: Path) -> None:
    shutil.copytree(DATA / "cantilever_modes", tmp_path / "run")
    field = open_results(tmp_path / "run").fields[0]
    dialog = VideoDialog(None, tmp_path / "run", field, 0, 10, solid=True)
    qtbot.addWidget(dialog)
    assert dialog.around_box.isHidden() and dialog.job.arc == 0.0
    dialog.look_box.setCurrentIndex(1)
    assert not dialog.around_box.isHidden() and dialog.job.arc == 0.0
    dialog.around_box.setChecked(True)
    assert dialog.job.arc == 30.0 and "24 pictures" in dialog.note.text()


def _view(qtbot: QtBot, folder: Path) -> ResultsView:
    shutil.copytree(DATA / "ramped_wall", folder)
    view = ResultsView(render=False)
    qtbot.addWidget(view)
    view.show()
    view.open(folder)
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    return view


def _accept(monkeypatch: pytest.MonkeyPatch, **values: int) -> None:
    """Answer the dialog as a user would, without showing it."""

    def answer(dialog: VideoDialog) -> int:
        for name, value in values.items():
            getattr(dialog, name).setValue(value)
        return 1

    monkeypatch.setattr(VideoDialog, "exec", answer)


@needs_opengl
def test_the_view_saves_what_it_shows(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = _view(qtbot, tmp_path / "run")
    assert view.video_button.isEnabled() and view.video_row.isHidden()
    _accept(monkeypatch, width_box=320, height_box=240, every_box=5)
    view.video_button.click()
    assert view.video_row.busy and not view.video_button.isEnabled()
    view.frame_box.setCurrentIndex(3)  # the window goes on meanwhile
    qtbot.waitUntil(lambda: "t = 180 s" in view.status.toolTip(), timeout=60_000)
    qtbot.waitUntil(lambda: not view.video_row.busy, timeout=120_000)
    assert "heating_heat.gif: 3 pictures" in view.video_row.label.text()
    assert view.video_button.isEnabled()
    assert len(_pictures(tmp_path / "run" / "heating_heat.gif")) == 3
    view.video_row.button.click()
    assert view.video_row.isHidden()


@needs_opengl
def test_an_export_cancelled_while_it_draws(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "run"
    view = _view(qtbot, folder)
    before = sorted(p.name for p in folder.iterdir())
    _accept(monkeypatch, width_box=2048, height_box=2048)
    view.video_button.click()
    qtbot.waitUntil(lambda: "Drawing" in view.video_row.label.text(), timeout=120_000)
    view.video_row.button.click()
    qtbot.waitUntil(lambda: not view.video_row.busy, timeout=60_000)
    assert "nothing was written" in view.video_row.label.text()
    assert sorted(p.name for p in folder.iterdir()) == before


def test_a_steady_field_and_too_old_an_opengl(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = _view(qtbot, tmp_path / "run")
    view.canvas.graphics = GraphicsCheck(ok=False, reason="the driver offers OpenGL 1.1")
    view.video_button.click()
    assert "OpenGL 1.1" in view.status.text() and not view.video_row.busy
    view.open(DATA / "heated_plate")
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    view.canvas.graphics = GraphicsCheck(ok=True)
    asked: list[VideoDialog] = []
    monkeypatch.setattr(VideoDialog, "exec", lambda dialog: bool(asked.append(dialog)))
    view.video_button.click()  # nothing moves: only a picture of it can be saved
    kinds = [asked[0].format_box.itemData(n) for n in range(asked[0].format_box.count())]
    assert kinds == ["picture"] and asked[0].path_edit.text().endswith("steady_heat.png")


def test_the_sizes_in_one_click(qtbot: QtBot, tmp_path: Path) -> None:
    dialog = _dialog(qtbot, "ramped_wall", tmp_path / "run")
    assert dialog.picture_size == (1280, 720)

    def pick(name: str) -> None:
        dialog.size_box.setCurrentIndex(dialog.size_box.findData(name))
        dialog.size_box.activated.emit(dialog.size_box.currentIndex())

    pick("vertical")
    assert dialog.picture_size == (1080, 1920)
    _format(dialog, "picture")  # twice as many pixels, in the same shape
    assert dialog.picture_size == (2160, 3840)
    assert dialog.every_box.isHidden() and dialog.rate_box.isHidden()
    assert dialog.job.frames == (0,) and "One picture" in dialog.note.text()
    assert dialog.path_edit.text().endswith("heating_heat.png")
    dialog.width_box.setValue(1000)
    assert dialog.size_box.currentData() == "other"
    _format(dialog, "gif")
    assert dialog.picture_size == (1000, 3840)  # written by hand: it stays
    pick("square")
    assert dialog.picture_size == (1080, 1080)


def test_a_mode_swings_for_the_time_asked(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(video_module, "find_ffmpeg", lambda: "ffmpeg")
    dialog = _dialog(qtbot, "cantilever_modes", tmp_path / "run")
    assert dialog.seconds_box.isHidden()  # a GIF starts again by itself
    _format(dialog, "mp4")
    assert not dialog.seconds_box.isHidden() and dialog.job.swings == 1
    dialog.rate_box.setValue(24)
    dialog.seconds_box.setValue(8)
    assert dialog.job.swings == 8 and "192 pictures, 8 s: 8 osc" in dialog.note.text()
    _format(dialog, "gif")
    assert dialog.job.swings == 1


@needs_opengl
def test_what_the_window_asks_of_a_presentation(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = ResultsView(graphics=GraphicsCheck(ok=True))
    qtbot.addWidget(view)
    view.scene = scene = ResultsScene(pv.Plotter(off_screen=True, window_size=[400, 300]))
    view.canvas.plotter = scene.plotter
    monkeypatch.setattr(view.canvas, "open", lambda: scene.plotter)
    view.open(DATA / "cantilever")
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    asked: list[VideoJob] = []
    monkeypatch.setattr(view.video_row, "start", asked.append)

    def save(look: str) -> VideoJob:
        def answer(dialog: VideoDialog) -> int:
            dialog.look_box.setCurrentIndex(dialog.look_box.findData(look))
            return 1

        monkeypatch.setattr(VideoDialog, "exec", answer)
        view.video_button.click()
        return asked.pop()

    plain = save("plain")
    assert (plain.format, plain.look, plain.span) == ("picture", "plain", None)
    assert plain.camera is not None
    # The usual point of view: the presentation looks for the one that suits its shape.
    assert save("presentation").camera is None
    scene.plotter.camera.azimuth = 40.0
    assert save("presentation").camera is not None
    scene.plotter.close()


def test_the_look_and_the_format_of_the_last_time(qtbot: QtBot, tmp_path: Path) -> None:
    dialog = _dialog(qtbot, "cantilever_modes", tmp_path / "0")
    assert (dialog.look, dialog.format) == ("plain", "gif")
    dialog.look_box.setCurrentIndex(dialog.look_box.findData("presentation"))
    dialog.format_box.setCurrentIndex(dialog.format_box.findData("picture"))
    dialog.reject()
    again = _dialog(qtbot, "cantilever_modes", tmp_path / "1")
    assert (again.look, again.format) == ("plain", "gif"), "nothing was saved"
    again.look_box.setCurrentIndex(again.look_box.findData("presentation"))
    again.format_box.setCurrentIndex(again.format_box.findData("picture"))
    again.accept()
    last = _dialog(qtbot, "cantilever_modes", tmp_path / "2")
    assert (last.look, last.format) == ("presentation", "picture")
    assert last.path_edit.text().endswith(".png")


def test_what_was_saved_is_not_told_over_another_model(qtbot: QtBot) -> None:
    view = ResultsView(render=False)
    qtbot.addWidget(view)
    for row in (view.video_row, view.report_row):
        row.label.setText("Saved a.png.")
        row.show()
    view.clear()
    assert view.video_row.isHidden() and view.report_row.isHidden()
