"""Save a picture or the animation of a field: PNG, GIF or MP4 (ADR 0036 §7).

The pictures are drawn in a Python process of their own (:mod:`omphys_gui.view3d.video_job`),
as VTK draws in one thread and a long export must not stop the window. This module holds what
needs no toolkit: :class:`VideoJob` says what to draw, :func:`export_video` runs the process,
follows it, and moves the result into place only once it is complete, so a cancelled or failed
export leaves nothing behind.

GIF and PNG are written by Pillow, which matplotlib and PyVista install. MP4 needs the
``ffmpeg`` program, which Omphys neither installs nor ships: its usual builds are GPL, so it
is only run as a separate program (ADR 0050, rule 3) where the user has it.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, fields
from itertools import pairwise
from pathlib import Path
from typing import Any, Literal

from omphys_gui.model.language import current, later, tr
from omphys_runner.process import Cancellation, run_process

VideoFormat = Literal["picture", "gif", "png", "mp4"]
Look = Literal["plain", "presentation"]


FFMPEG_VARIABLE = "OMPHYS_FFMPEG"
"""Environment variable with the path of ``ffmpeg``, when it is not on the ``PATH``."""

NO_FFMPEG = later(
    "MP4 needs the ffmpeg program, which does not come with Omphys: install it "
    "(https://ffmpeg.org/download.html) so that it is on the PATH, or set "
    "OMPHYS_FFMPEG to its file, and start the GUI again. GIF and PNG need nothing more."
)

SWING_PICTURES = 24
"""Pictures in one oscillation of a mode shape."""

SIZE_LIMITS = (64, 4096)
"""Smallest and largest width or height of a picture, in pixels."""


SIZES = {
    "usual": (1280, 720),
    "horizontal": (1920, 1080),
    "square": (1080, 1080),
    "vertical": (1080, 1920),
}
"""Width and height of a video, in pixels, by what it is for; a picture has twice as many."""


class VideoError(Exception):
    """The animation cannot be saved; the message says why."""


@dataclass(frozen=True, slots=True)
class VideoJob:
    """What to draw and where to write it, as plain values (it goes to the process as JSON).

    Parameters
    ----------
    results : str
        The run's results folder.
    field : str
        The field, by its files' name (:attr:`~omphys_gui.model.results.ResultField.stem`).
    target : str
        The file to write; for ``png`` the folder to make.
    format : {"picture", "gif", "png", "mp4"}
        ``picture`` writes the first instant as one PNG; ``png`` one picture per instant.
    frames : tuple of int
        The instants to show, in order, by their place in the field; for a mode shape, the one
        mode that swings.
    rate : int, optional
        Pictures per second (not used by ``png``).
    width, height : int, optional
        Size of the pictures, in pixels.
    component : int or None, optional
        The component to colour by; ``None`` for the magnitude (or a scalar).
    section : tuple, optional
        A clip or slice: its kind, axis and position from 0 to 1.
    warp : float or None, optional
        Factor on the displacement; ``None`` for the geometry as built (a mode shape then gets
        a scale of its own).
    arrows : bool, optional
        Whether to draw a vector field's arrows.
    streamlines : bool, optional
        Whether to draw lines that follow a vector field.
    equal_values : int, optional
        At how many values to draw where the field has them; 0 for none.
    unit : str, optional
        The unit of the colour bar; the SI unit of the field when empty.
    camera : tuple or None, optional
        Position, focal point, up direction (9 numbers) and vertical view angle in degrees;
        ``None`` for the usual point of view.
    span : tuple or None, optional
        The range over all the instants when it is known already: ``(component, low, high)``
        for each component (``None`` is the magnitude), so the files are not read twice.
    ffmpeg : str, optional
        The ``ffmpeg`` program, for ``mp4``.
    look : {"plain", "presentation"}, optional
        ``plain`` is what the window shows, on white; ``presentation`` has a dark ground, light
        and shade (:mod:`omphys_gui.view3d.presentation`).
    swings : int, optional
        How many times a mode shape swings, in an ``mp4``.
    swing_pictures : int, optional
        Pictures in one oscillation of a mode shape: more of them, for the same ``rate``, make
        it slower and as smooth.
    label, bar : bool, optional
        Whether to write the instant or the mode, and to draw the colour bar.
    text : float, optional
        Factor on the size of the letters and of the colour bar.
    head : float, optional
        The part of the height that is left free at the top, in the presentation look: the body
        is below it, and a text can be laid over it later.
    arc : float, optional
        How far the camera goes around a solid, in degrees, in the presentation look; 0 for a
        camera that stands still. The point of view is the middle of the arc.
    arc_pictures : int, optional
        How many pictures the camera takes for it, where nothing else moves: of one instant. An
        animation has the pictures of its steps, or of its oscillations.
    arc_back : bool, optional
        Whether it comes back, so that the video can start again without a jump.
    """

    results: str
    field: str
    target: str
    format: VideoFormat
    frames: tuple[int, ...]
    rate: int = 10
    width: int = 1280
    height: int = 720
    component: int | None = None
    section: tuple[str, int, float] = ("none", 0, 0.5)
    warp: float | None = None
    arrows: bool = False
    streamlines: bool = False
    equal_values: int = 0
    unit: str = ""
    camera: tuple[float, ...] | None = None
    span: tuple[tuple[int | None, float, float], ...] | None = None
    ffmpeg: str = ""
    look: Look = "plain"
    swings: int = 1
    swing_pictures: int = SWING_PICTURES
    label: bool = True
    bar: bool = True
    text: float = 1.0
    head: float = 0.07
    arc: float = 0.0
    arc_pictures: int = 1
    arc_back: bool = True

    def __post_init__(self) -> None:
        """Check what the process could only fail at later."""
        if not self.frames:
            raise VideoError(tr("there is no step to show"))
        if not 1 <= self.rate <= 60:
            raise VideoError(
                tr("the pictures per second must be from 1 to 60, got {0}").format(self.rate)
            )
        low, high = SIZE_LIMITS
        if not (low <= self.width <= high and low <= self.height <= high):
            raise VideoError(
                tr("the size must be from {0} to {1} pixels each way").format(low, high)
            )
        if not 2 <= self.swing_pictures <= 1000:
            raise VideoError(
                tr("an oscillation must have from {0} to {1} pictures").format(2, 1000)
            )
        if not 0.25 <= self.text <= 4.0:
            raise VideoError(tr("the size of the texts must be from {0} to {1}").format(0.25, 4))
        if not 0.0 <= self.head <= 0.6:
            raise VideoError(tr("the room at the top must be from {0} to {1}").format(0, 0.6))
        if not 0.0 <= self.arc <= 360.0 or not 1 <= self.arc_pictures <= 36000:
            raise VideoError(tr("the camera cannot turn so far or so slowly"))
        if self.arc and self.look != "presentation":
            raise VideoError(tr("only the presentation look turns around the body"))
        if self.swings < 1:
            raise VideoError(tr("a mode shape must swing at least once"))
        if self.format == "mp4":
            if self.width % 2 or self.height % 2:
                raise VideoError(tr("the width and the height of an MP4 must be even"))
            if not self.ffmpeg:
                raise VideoError(tr(NO_FFMPEG))

    def to_json(self) -> str:
        """Return the job as JSON."""
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, text: str) -> VideoJob:
        """Read a job written by :meth:`to_json`."""
        data = json.loads(text)
        values = {item.name: data[item.name] for item in fields(cls)}
        for name in ("frames", "section", "camera"):
            if values[name] is not None:
                values[name] = tuple(values[name])
        if values["span"] is not None:
            values["span"] = tuple((c, low, high) for c, low, high in values["span"])
        return cls(**values)


@dataclass(frozen=True, slots=True)
class VideoOutcome:
    """How an export ended.

    Parameters
    ----------
    target : Path
        The file, or the folder of pictures.
    pictures : int, optional
        How many pictures it holds; 0 when nothing was written.
    problem : str, optional
        Why nothing was written; empty when it was, or when it was cancelled.
    cancelled : bool, optional
        Whether it was cancelled.
    notes : tuple of str, optional
        The instants left out because they could not be read.
    """

    target: Path
    pictures: int = 0
    problem: str = ""
    cancelled: bool = False
    notes: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        """Whether the file is there and complete."""
        return self.pictures > 0


def find_ffmpeg(environ: Mapping[str, str] | None = None) -> str:
    """Return the ``ffmpeg`` program, or an empty text when this machine has none."""
    env = os.environ if environ is None else environ
    return shutil.which(env.get(FFMPEG_VARIABLE, "").strip() or "ffmpeg") or ""


def choose_frames(first: int, last: int, every: int) -> tuple[int, ...]:
    """Return the instants from ``first`` to ``last``, both included, one in each ``every``."""
    return tuple(range(first, last + 1, max(every, 1)))


def whole_swings(seconds: float, rate: int, pictures: int = SWING_PICTURES) -> int:
    """Return how many whole swings of a mode shape last nearest to a time, at least one.

    Whole, so that a video that starts again goes on without a jump.

    Examples
    --------
    >>> whole_swings(10.0, 24)
    10
    >>> whole_swings(0.1, 24), whole_swings(10.0, 24, pictures=96)
    (1, 2)
    """
    return max(round(seconds * rate / pictures), 1)


ARC = 30.0
"""How far the camera goes around a body, in degrees, when it is asked to."""


def arc_place(share: float, arc: float, *, back: bool) -> float:
    """Return where the camera is on its arc, in degrees from its middle, after a share of it.

    It starts and stops slowly.

    Examples
    --------
    >>> [round(arc_place(t, 30.0, back=True), 6) for t in (0.0, 0.5, 1.0)]
    [-15.0, 15.0, -15.0]
    >>> [round(arc_place(t, 30.0, back=False), 6) for t in (0.0, 1.0)]
    [-15.0, 15.0]
    """
    return -0.5 * arc * math.cos((2.0 if back else 1.0) * math.pi * share)


SPEEDS = {"usual": SWING_PICTURES, "half": 2 * SWING_PICTURES, "quarter": 4 * SWING_PICTURES}
"""Pictures in an oscillation of a mode shape, by how fast it is seen."""

LARGE_TEXT = 2.0
"""Factor on the letters for a video that is watched on a phone."""

_TIMES: tuple[tuple[float, tuple[tuple[str, int], ...]], ...] = (
    (172800.0, (("d", 86400), ("h", 3600), ("min", 60))),
    (7200.0, (("h", 3600), ("min", 60), ("s", 1))),
    (120.0, (("min", 60), ("s", 1))),
)
"""From how long a span, in s, times are said in these units."""


def time_texts(times: Sequence[float]) -> tuple[str, ...]:
    """Return the instants of a field, given in s, as they are said: ``12 min``.

    All in the same units, those that suit the last one and tell all of them. Where they need
    seconds they are said to the nearest one; as ``t = 0.5 s`` where the span is short, or the
    instants less than a second apart.

    Examples
    --------
    >>> time_texts([0.0, 60.0, 720.0]), time_texts([0.0, 90.0, 180.0])
    (('0 min', '1 min', '12 min'), ('0 min 00 s', '1 min 30 s', '3 min 00 s'))
    >>> time_texts([0.0, 3900.0, 7200.0]), time_texts([0.0, 0.5])
    (('0 h 00 min', '1 h 05 min', '2 h 00 min'), ('t = 0 s', 't = 0.5 s'))
    """
    last = max(times, default=0.0)
    gaps = [abs(b - a) for a, b in pairwise(times) if b != a]
    nearest = min(gaps, default=last)
    units = next((units for least, units in _TIMES if last >= least), ())
    for count in range(1, len(units) + 1):
        least = units[count - 1][1]
        slack = 0.5 if least == 1 and nearest >= 1.0 else 0.01 * nearest
        whole = [least * math.ceil(t / least - 0.5) for t in times]  # 177.5 s is 2 min 57 s
        if all(abs(t - said) <= slack for t, said in zip(times, whole, strict=True)):
            return tuple(_said(said, units[:count]) for said in whole)
    return tuple(f"t = {t:.6g} s" for t in times)


def _said(whole: int, units: Sequence[tuple[str, int]]) -> str:
    words = []
    for place, (name, size) in enumerate(units):
        many, whole = divmod(whole, size)
        words.append(f"{many:02d} {name}" if place else f"{many} {name}")
    return " ".join(words)


def durations(pictures: int, rate: int) -> list[int]:
    """Return how long a GIF shows each picture, in ms, for ``rate`` pictures per second.

    A GIF counts in hundredths of a second: the times are rounded so that their sum stays
    right (30 per second gives 30, 40, 30 ms... instead of 30 ms each).

    Examples
    --------
    >>> durations(4, 10)
    [100, 100, 100, 100]
    >>> sum(durations(30, 30))
    1000
    """
    ends = [round(100 * place / rate) for place in range(pictures + 1)]
    return [10 * (after - before) for before, after in pairwise(ends)]


ENCODERS = ("libx264", "libopenh264", "h264_mf", "h264_videotoolbox", "mpeg4")
"""Encoders tried in this order: H.264 plays everywhere; an LGPL ffmpeg may only have MPEG-4."""


def choose_encoder(listed: str) -> str:
    """Return the encoder to use, from what ``ffmpeg -encoders`` printed.

    Raises
    ------
    VideoError
        If it has none of :data:`ENCODERS`.
    """
    names = {words[1] for line in listed.splitlines() if len(words := line.split()) > 1}
    for name in ENCODERS:
        if name in names:
            return name
    raise VideoError(
        tr("this ffmpeg cannot write MP4: it has none of {0}").format(", ".join(ENCODERS))
    )


def ffmpeg_command(job: VideoJob, encoder: str, output: Path) -> list[str]:
    """Return the command that reads RGB pictures from its input and writes an MP4.

    The colours are written as BT.709 and labelled so, which players assume at these sizes.
    """
    quality = {"libx264": ["-crf", "16"], "mpeg4": ["-q:v", "2"]}.get(
        encoder, ["-b:v", str(max(job.width * job.height * job.rate // 4, 1_000_000))]
    )
    return [
        *(job.ffmpeg, "-hide_banner", "-loglevel", "error", "-y"),
        *("-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{job.width}x{job.height}"),
        *("-r", str(job.rate), "-i", "-", "-an"),
        *("-vf", "scale=out_color_matrix=bt709:out_range=tv", "-pix_fmt", "yuv420p"),
        *("-c:v", encoder, *quality),
        *("-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"),
        *("-movflags", "+faststart", str(output)),
    ]


def view_angle(angle: float, shown: tuple[int, int], wanted: tuple[int, int]) -> float:
    """Return the vertical view angle that keeps in the picture what the view shows.

    The angle is vertical, so a picture narrower than the view would cut its sides.

    Parameters
    ----------
    angle : float
        The view's angle, in degrees.
    shown, wanted : tuple of int
        Width and height of the view and of the picture.
    """
    narrower = (shown[0] / shown[1]) / (wanted[0] / wanted[1])
    if narrower <= 1.0:
        return angle
    return math.degrees(2.0 * math.atan(math.tan(math.radians(angle) / 2.0) * narrower))


def python_job(module: str, job_file: Path, output: Path) -> list[str]:
    """Return the command that runs a module of the GUI on a job, in the language in use."""
    return [sys.executable, "-P", "-m", module, str(job_file), str(output), current()]


def job_command(job_file: Path, output: Path) -> list[str]:
    """Return the command that draws a job and writes ``output``."""
    return python_job("omphys_gui.view3d.video_job", job_file, output)


def _popen(command: list[str], **options: Any) -> subprocess.Popen[str]:
    """Start the process with the GUI's own environment (the engine gets one without Python's)."""
    options["env"] = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    if os.name == "posix":
        options["start_new_session"] = True  # so that ffmpeg stops with it
    return subprocess.Popen(command, **options)


@dataclass(frozen=True, slots=True)
class Ended:
    """How the process of a job ended.

    Parameters
    ----------
    said : mapping
        Its last words: what it says of the result.
    problem : str, optional
        Why it failed; empty when it did not.
    cancelled : bool, optional
        Whether it was cancelled.
    """

    said: Mapping[str, Any]
    problem: str = ""
    cancelled: bool = False


def run_job(
    command: list[str],
    on_progress: Callable[[str, int, int], None],
    cancellation: Cancellation | None,
) -> Ended:
    """Run a job in its process and follow it, until it ends.

    It writes one JSON object per line: ``phase``, ``done`` and ``of`` while it goes on, then
    what it says of the result, or ``problem``.
    """
    said: dict[str, Any] = {}
    last = ""

    def line(text: str) -> None:
        nonlocal last
        try:
            message = json.loads(text)
        except ValueError:
            message = None
        if not isinstance(message, dict):
            last = text.strip() or last
        elif "phase" in message:
            on_progress(message["phase"], message["done"], message["of"])
        else:
            said.update(message)

    result = run_process(command, None, line, cancellation=cancellation, popen=_popen)
    if result.cancelled:
        return Ended(said, cancelled=True)
    if not result.ok or "problem" in said:
        why = said.get("problem") or last or tr("exit code {0}").format(result.code)
        return Ended(said, str(why))
    return Ended(said)


def export_video(
    job: VideoJob,
    on_progress: Callable[[str, int, int], None] = lambda *_: None,
    cancellation: Cancellation | None = None,
) -> VideoOutcome:
    """Draw and write a job in a process of its own; blocks until it ends.

    The process writes into a hidden folder beside the target; the result is moved into place
    when it is complete and the folder is removed in any case.

    Parameters
    ----------
    job : VideoJob
        What to write. An existing file is replaced; an existing folder of pictures is not,
        unless it is empty.
    on_progress : callable, optional
        Called with the phase (``range`` while the steps are read for their range, then
        ``pictures``, and ``writing`` for a GIF), how many are done and how many there are.
    cancellation : Cancellation, optional
        Stops the export when cancelled.

    Returns
    -------
    VideoOutcome
        Never raises for what goes wrong on the way: ``problem`` says it.
    """
    target = Path(job.target)
    if job.format == "png" and target.exists() and (target.is_file() or any(target.iterdir())):
        return VideoOutcome(
            target, problem=tr("{0} exists already: choose another name").format(target)
        )
    try:
        work = Path(tempfile.mkdtemp(prefix=".omphys-video-", dir=target.parent))
    except OSError as error:
        return VideoOutcome(
            target, problem=tr("cannot write in {0}: {1}").format(target.parent, error.strerror)
        )
    try:
        job_file, output = work / "job.json", work / f"animation.{job.format}"
        job_file.write_text(job.to_json(), encoding="utf-8")
        ended = run_job(job_command(job_file, output), on_progress, cancellation)
        if ended.cancelled:
            return VideoOutcome(target, cancelled=True)
        if ended.problem or not ended.said.get("pictures"):
            return VideoOutcome(target, problem=ended.problem or tr("nothing was written"))
        if job.format == "png" and target.is_dir():
            target.rmdir()  # empty, else it was refused above
        output.replace(target)
        return VideoOutcome(
            target, ended.said["pictures"], notes=tuple(ended.said.get("notes", ()))
        )
    except OSError as error:
        return VideoOutcome(
            target, problem=tr("cannot write {0}: {1}").format(target, error.strerror or error)
        )
    finally:
        remove_folder(work)


def remove_folder(folder: Path) -> None:
    """Remove the working folder; a program just stopped may hold its files a moment longer."""
    for _ in range(50):
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return
        time.sleep(0.1)
