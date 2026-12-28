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
from PIL import Image
from PySide6.QtWidgets import QDialogButtonBox
from pytestqt.qtbot import QtBot

from omphys_gui.model.graphics import GraphicsCheck, check_graphics
from omphys_gui.model.results import open_results
from omphys_gui.model.video import SWING_PICTURES, VideoJob, export_video, find_ffmpeg
from omphys_gui.qt import video as video_module
from omphys_gui.qt.video import VideoDialog
from omphys_gui.view3d.results import COLOUR_MAP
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
    import pyvista as pv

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
    dialog.format_box.setCurrentIndex(1)
    assert "needs the ffmpeg program" in dialog.note.text() and not _save(dialog).isEnabled()
    dialog.format_box.setCurrentIndex(2)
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
    assert "24 pictures, 2.4 s: one oscillation" in dialog.note.text()
    Path(dialog.path_edit.text()).touch()
    asked: list[Path] = []
    monkeypatch.setattr(dialog, "confirm_replace", lambda path: bool(asked.append(path)))
    _save(dialog).click()
    assert asked and dialog.result() == 0
    monkeypatch.setattr(dialog, "confirm_replace", lambda _path: True)
    _save(dialog).click()
    assert dialog.result() == 1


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
    qtbot.waitUntil(lambda: "t = 180 s" in view.status.text(), timeout=60_000)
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


def test_a_steady_field_and_too_old_an_opengl(qtbot: QtBot, tmp_path: Path) -> None:
    view = _view(qtbot, tmp_path / "run")
    view.canvas.graphics = GraphicsCheck(ok=False, reason="the driver offers OpenGL 1.1")
    view.video_button.click()
    assert "OpenGL 1.1" in view.status.text() and not view.video_row.busy
    view.open(DATA / "heated_plate")
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    assert not view.video_button.isEnabled()
