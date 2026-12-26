"""What to save of an animation, without drawing: the job, the times, ffmpeg's command."""

from __future__ import annotations

import math
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from omphys_gui.model import video
from omphys_gui.model.video import (
    VideoError,
    VideoJob,
    choose_encoder,
    choose_frames,
    durations,
    export_video,
    ffmpeg_command,
    find_ffmpeg,
    view_angle,
)
from omphys_runner.process import Cancellation


def job(target: Path, **changes: object) -> VideoJob:
    plain = VideoJob("results", "heating_heat", str(target), "gif", (0, 1))
    return replace(plain, **changes)  # type: ignore[arg-type]


def test_a_job_goes_to_the_process_and_back(tmp_path: Path) -> None:
    full = job(
        tmp_path / "ação.gif",
        component=1,
        section=("clip", 2, 0.25),
        warp=10.0,
        camera=tuple(float(n) for n in range(10)),
        span=((None, 0.0, 2.0), (0, -1.0, 1.0)),
    )
    assert VideoJob.from_json(full.to_json()) == full
    assert VideoJob.from_json(job(tmp_path / "a.gif").to_json()).camera is None


def test_jobs_that_cannot_be_done(tmp_path: Path) -> None:
    for changes, why in (
        ({"frames": ()}, "no step"),
        ({"rate": 0}, "per second"),
        ({"width": 10}, "64 to 4096"),
        ({"format": "mp4", "ffmpeg": "ffmpeg", "width": 641}, "even"),
        ({"format": "mp4"}, "needs the ffmpeg program"),
    ):
        with pytest.raises(VideoError, match=why):
            job(tmp_path / "a", **changes)


def test_the_steps_chosen() -> None:
    assert choose_frames(2, 9, 3) == (2, 5, 8)
    assert choose_frames(4, 4, 1) == (4,)
    assert choose_frames(5, 4, 1) == ()


def test_a_gif_keeps_the_right_time() -> None:
    for rate in range(1, 31):
        times = durations(100, rate)
        assert len(times) == 100 and all(t % 10 == 0 for t in times)
        assert sum(times) == pytest.approx(1000 * 100 / rate, abs=5)
        assert max(times) - min(times) <= 10


def test_a_narrow_picture_keeps_the_sides_of_the_view() -> None:
    assert view_angle(30.0, (800, 600), (1600, 900)) == 30.0
    angle = view_angle(30.0, (1600, 800), (600, 600))
    side = math.tan(math.radians(angle) / 2)  # of a square picture: half its width too
    assert side == pytest.approx(2 * math.tan(math.radians(15.0)))


def test_the_encoder_and_the_command(tmp_path: Path) -> None:
    listed = " V....D libx264  H.264\n V....D mpeg4  MPEG-4 part 2\n"
    assert choose_encoder(listed) == "libx264"
    assert choose_encoder(listed.splitlines()[1]) == "mpeg4"
    with pytest.raises(VideoError, match="none of"):
        choose_encoder(" A....D aac  AAC\n")
    made = job(tmp_path / "a.mp4", format="mp4", ffmpeg="ffmpeg", rate=12, width=640, height=360)
    command = ffmpeg_command(made, "libx264", tmp_path / "out.mp4")
    assert command[0] == "ffmpeg" and command[-1] == str(tmp_path / "out.mp4")
    assert command[command.index("-s") + 1] == "640x360"
    assert command[command.index("-r") + 1] == "12"


def test_where_ffmpeg_is(tmp_path: Path) -> None:
    assert find_ffmpeg({video.FFMPEG_VARIABLE: sys.executable}) == sys.executable
    assert find_ffmpeg({video.FFMPEG_VARIABLE: str(tmp_path / "none")}) == ""


def _instead(monkeypatch: pytest.MonkeyPatch, code: str) -> None:
    """Let another program take the place of the one that draws."""
    monkeypatch.setattr(
        video, "job_command", lambda _job, output: [sys.executable, "-c", code, str(output)]
    )


WRITES = "import sys; open(sys.argv[1], 'w').write('new')"


def test_the_file_changes_only_when_it_is_complete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "a.gif"
    target.write_text("old", encoding="utf-8")
    _instead(monkeypatch, WRITES + "; print('a crash'); sys.exit(3)")
    outcome = export_video(job(target))
    assert not outcome.ok and outcome.problem == "a crash"
    assert target.read_text(encoding="utf-8") == "old"
    _instead(monkeypatch, WRITES + '; print(\'{"pictures": 2, "notes": ["t = 1 s: lost"]}\')')
    outcome = export_video(job(target))
    assert outcome.ok and outcome.pictures == 2 and outcome.notes == ("t = 1 s: lost",)
    assert target.read_text(encoding="utf-8") == "new"
    assert list(tmp_path.iterdir()) == [target]


def test_cancelling_leaves_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "a.gif"
    said = 'print(\'{"phase": "pictures", "done": 1, "of": 9}\', flush=True)'
    _instead(monkeypatch, f"{WRITES}; {said}; import time; time.sleep(60)")
    cancellation = Cancellation()
    seen: list[tuple[str, int, int]] = []

    def progress(*state: object) -> None:
        seen.append(state)  # type: ignore[arg-type]
        cancellation.cancel()

    outcome = export_video(job(target), progress, cancellation)
    assert outcome.cancelled and not outcome.ok and not outcome.problem
    assert seen == [("pictures", 1, 9)]
    assert list(tmp_path.iterdir()) == []


def test_pictures_never_go_into_a_folder_in_use(tmp_path: Path) -> None:
    (tmp_path / "used").mkdir()
    (tmp_path / "used" / "mine.png").touch()
    outcome = export_video(job(tmp_path / "used", format="png"))
    assert "exists already" in outcome.problem
    assert [p.name for p in tmp_path.rglob("*")] == ["used", "mine.png"]
    assert "cannot write in" in export_video(job(tmp_path / "no" / "a.gif")).problem
