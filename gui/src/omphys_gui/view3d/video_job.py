"""Draw the pictures of an animation and write them, in a process of its own (no Qt).

``python -m omphys_gui.view3d.video_job job.json output``: reads a
:class:`~omphys_gui.model.video.VideoJob`, draws each instant off screen with the scene the
results view uses, and writes ``output``: a GIF, an MP4 or a folder of PNG pictures. Standard
output gets one JSON object per line: ``phase``, ``done`` and ``of`` while it goes on, then
``pictures`` and ``notes``, or ``problem``. :func:`omphys_gui.model.video.export_video` runs it.

The colours (and the arrows) keep one range over all the instants of the field, also when only
some are shown. An instant that cannot be read is left out and named in ``notes``.
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from omphys_gui.model.language import tr, use
from omphys_gui.model.results import ResultField, ResultsError, RunResults, open_results
from omphys_gui.model.shown_units import shown_in
from omphys_gui.model.video import (
    VideoError,
    VideoJob,
    arc_place,
    choose_encoder,
    durations,
    ffmpeg_command,
    time_texts,
)
from omphys_gui.view3d.presentation import GROUND, Studio
from omphys_gui.view3d.results import (
    DISPLACEMENT,
    BarKind,
    Display,
    FieldRange,
    ResultsScene,
    Section,
    attach_displacement,
    automatic_scale,
    load_deformable,
    load_frame,
    scan_range,
    section,
)

COLOUR_SAMPLES = 400_000
"""Pixels, over all the pictures, that the 256 colours of a GIF are chosen from."""

TEXT_HEIGHT = 720
"""Shorter side of a picture, in pixels, at which its text is as large as in the window."""


def say(**message: Any) -> None:
    """Write one message for the GUI."""
    print(json.dumps(message), flush=True)


def field_range(job: VideoJob, field: ResultField) -> FieldRange | None:
    """Return the range all the pictures share; ``None`` for a mode shape, which has its own."""
    if field.modes:
        return None
    if job.span is None and job.format == "picture":
        return None  # its own, as in the window
    if job.span is not None:
        limits = {component: (low, high) for component, low, high in job.span}
        return FieldRange(limits, max(abs(v) for v in limits[None]))

    def seen(count: int, _frame: object, _mesh: object) -> bool:
        say(phase="range", done=count, of=len(field.frames))
        return True

    return scan_range(field, {}, seen)


class Drawing:
    """The pictures of a job, drawn one at a time as they are asked for.

    Parameters
    ----------
    job : VideoJob
        What to draw.
    """

    def __init__(self, job: VideoJob) -> None:
        self.job = job
        self.results: RunResults = open_results(job.results)
        found = next((f for f in self.results.fields if f.stem == job.field), None)
        if found is None:
            raise ResultsError(tr("{0} holds no field {1}").format(job.results, job.field))
        self.field: ResultField = found
        self.notes: list[str] = []
        self.count = 0
        """Pictures drawn so far."""
        self.swings = found.modes and job.format != "picture"
        self.arc = job.arc if job.format != "picture" else 0.0
        self.expected = len(job.frames)
        """Pictures there will be, if every instant can be read."""
        if self.swings:
            # A camera that moves sees each oscillation from other places.
            self.expected = job.swing_pictures * (job.swings if self.arc else 1)
        elif self.arc and len(job.frames) == 1:
            self.expected = job.arc_pictures

    def __iter__(self) -> Iterator[Any]:
        """Draw each picture as a ``PIL.Image`` of the job's size."""
        import numpy as np
        import pyvista as pv
        from PIL import Image

        job = self.job
        span = field_range(job, self.field)
        plotter = pv.Plotter(off_screen=True, window_size=[job.width, job.height])
        plotter.enable_anti_aliasing("ssaa")
        try:
            scene = self._scene(plotter)
            for _ in self._draw(scene, span):
                if self.arc and scene.studio is not None:
                    of = self.expected - (0 if job.arc_back else 1)  # back is the first again
                    scene.studio.go(
                        arc_place(self.count / max(of, 1), self.arc, back=job.arc_back)
                    )
                plotter.renderer.ResetCameraClippingRange()  # the geometry or the camera moved
                plotter.render()
                picture = np.asarray(plotter.screenshot(return_img=True))[..., :3]
                self.count += 1
                say(phase="pictures", done=self.count, of=self.expected)
                yield Image.fromarray(np.ascontiguousarray(picture))
        finally:
            plotter.close()

    def _scene(self, plotter: Any) -> ResultsScene:
        job = self.job
        size = job.text * min(job.width, job.height) / TEXT_HEIGHT
        bar: BarKind = "picture" if job.bar else "none"
        if job.look == "plain":
            return ResultsScene(plotter, size, bar=bar)
        studio = Studio(plotter)
        studio.swings = self.swings
        studio.head, studio.arc = job.head, self.arc
        return ResultsScene(plotter, size, GROUND, studio, bar)

    def _draw(self, scene: ResultsScene, span: FieldRange | None) -> Iterator[None]:
        """Bring the scene to each picture in turn."""
        job, field = self.job, self.field
        moved = None
        if job.warp is not None or self.swings:
            moved = self.results.displacement_for(field)
            if moved is None:
                raise ResultsError(tr("no displacement was written with {0}").format(field.name))
        cut = Section(*job.section)  # type: ignore[arg-type]
        placed = False
        labels = [frame.label for frame in field.frames]
        if not field.modes and len(labels) > 1:
            labels = list(time_texts([frame.value for frame in field.frames]))
        for place in job.frames:
            frame = field.frames[place]
            try:
                mesh = load_frame(field, frame)
                if moved is not None:
                    mesh = load_deformable(mesh, field, frame, moved)
            except ResultsError as error:
                self.notes.append(f"{frame.label}: {error}")
                self.expected -= 1
                continue
            warp = job.warp
            if warp is None and self.swings:
                warp = automatic_scale(mesh, field)
            display = Display(
                job.component,
                cut,
                warp,
                job.arrows and not self.swings,  # they do not swing with the shape
                span,
                streamlines=job.streamlines and not self.swings,
                equal_values=0 if self.swings else job.equal_values,
                shown=shown_in(field.unit, job.unit),
            )
            if scene.studio is not None and not placed and warp and not field.modes:
                scene.studio.reach = self._end(moved, warp, cut)
            if job.camera is not None and not placed:
                self._place_camera(scene.plotter, job.camera)
                placed = True
            if self.arc and (cut.kind == "slice" or (_flat(mesh) and cut.kind != "turn")):
                raise ResultsError(tr("only a solid can be seen from around it"))
            scene.show(mesh, field, display, keep_camera=placed)
            placed = True
            if job.label:
                scene.caption(labels[place])
            if not self.swings:
                for _ in range(self.expected if len(job.frames) == 1 else 1):
                    yield
                continue
            for picture in range(self.expected):
                scene.swing(math.cos(2.0 * math.pi * picture / job.swing_pictures))
                yield

    def _end(self, moved: ResultField | None, warp: float, cut: Section) -> Any:
        """Return where the body is in the last picture: it must not grow out of the frame."""
        import numpy as np

        if moved is None or len(self.job.frames) < 2:
            return None
        try:
            mesh = load_frame(moved, moved.frames[self.job.frames[-1]])
        except ResultsError:
            return None
        attach_displacement(mesh, moved)
        if not cut.plane:
            mesh = section(mesh, cut)
        return np.asarray(mesh.points + warp * mesh.point_data[DISPLACEMENT])

    @staticmethod
    def _place_camera(plotter: Any, camera: tuple[float, ...]) -> None:
        plotter.camera_position = [camera[0:3], camera[3:6], camera[6:9]]
        plotter.camera.view_angle = camera[9]


def _flat(mesh: Any) -> bool:
    return bool(mesh.bounds[4] == mesh.bounds[5])


def write_gif(job: VideoJob, pictures: Drawing, output: Path) -> None:
    """Write a GIF that repeats; Pillow joins equal pictures in a row and keeps their time.

    A GIF has 256 colours. One table serves all the pictures, made from the colours of all of
    them, so that a value has the same colour at every step; the pictures wait on the disk, in
    the working folder, until it is known.
    """
    import numpy as np
    from PIL import Image

    waiting = output.with_name("pictures")
    waiting.mkdir()
    files: list[Path] = []
    samples = [np.zeros((1, 3), dtype=np.uint8)]
    for number, picture in enumerate(pictures, start=1):
        files.append(waiting / f"{number}.png")
        picture.save(files[-1], compress_level=1)
        pixels = np.asarray(picture).reshape(-1, 3)
        # Without the near whites, which Pillow would take for the background.
        coloured = pixels[(pixels < 248).any(axis=1)]
        samples.append(coloured[:: 1 + len(coloured) * pictures.expected // COLOUR_SAMPLES])
    if not files:
        return
    found = np.concatenate(samples)
    if job.look == "presentation":  # else most of the 256 would go to its large ground
        found = np.unique(found & 0xFC, axis=0) + 2
    found = np.resize(found, (math.ceil(len(found) / 1000), 1000, 3))
    colours = Image.fromarray(found).quantize(255, Image.Quantize.MEDIANCUT, kmeans=1)
    known = (colours.getpalette() or [])[: 3 * 255]
    table = Image.new("P", (1, 1))
    table.putpalette([255] * 3 + known + [0] * (3 * 255 - len(known)))  # white stays white

    def reduced() -> Iterator[Any]:
        for number, file in enumerate(files, start=1):
            with Image.open(file) as picture:
                # No dots in between (dithering): they would flicker.
                yield picture.quantize(palette=table, dither=Image.Dither.NONE)
            say(phase="writing", done=number, of=len(files))

    ready = reduced()
    next(ready).save(
        output,
        save_all=True,
        append_images=ready,
        duration=durations(len(files), job.rate),
        loop=0,
    )


def write_picture(_job: VideoJob, pictures: Drawing, output: Path) -> None:
    """Write the one picture there is."""
    for picture in pictures:
        picture.save(output, "PNG", optimize=True)


def write_png(_job: VideoJob, pictures: Drawing, output: Path) -> None:
    """Write numbered pictures (``0001.png``...) into the folder ``output``."""
    output.mkdir()
    digits = max(4, len(str(pictures.expected)))
    for number, picture in enumerate(pictures, start=1):
        picture.save(output / f"{number:0{digits}d}.png")


def _again(pictures: Drawing, times: int, output: Path) -> Iterator[bytes]:
    """Give the pictures as bytes, then again from the disk, where they wait in the meantime."""
    if times < 2:
        yield from (picture.tobytes() for picture in pictures)
        return
    size = 0
    with output.with_name("swing").open("w+b") as waiting:
        for picture in pictures:
            drawn = picture.tobytes()
            size = len(drawn)
            waiting.write(drawn)
            yield drawn
        for time in range(2, times + 1):
            waiting.seek(0)
            while drawn := waiting.read(size) if size else b"":
                pictures.count += 1
                yield drawn
            say(phase="writing", done=time, of=times)


def write_mp4(job: VideoJob, pictures: Drawing, output: Path) -> None:
    """Send the pictures to ``ffmpeg``, one by one."""
    hidden = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        listed = subprocess.run(
            [job.ffmpeg, "-hide_banner", "-encoders"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            creationflags=hidden,
            check=False,
        )
    except OSError as error:
        raise VideoError(
            tr("cannot start {0}: {1}").format(job.ffmpeg, error.strerror or error)
        ) from error
    command = ffmpeg_command(job, choose_encoder(listed.stdout), output)
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=errors,
            creationflags=hidden,
        )
        assert process.stdin is not None
        try:
            times = job.swings if pictures.swings and not pictures.arc else 1
            for picture in _again(pictures, times, output):
                process.stdin.write(picture)
            process.stdin.close()
        except OSError:
            pass  # it ended early: its exit code and its message say why
        except BaseException:
            process.kill()  # nothing left to write: it would wait for more
            raise
        finally:
            code = process.wait()
        if code != 0:
            errors.seek(0)
            detail = errors.read().decode("utf-8", errors="replace").strip().splitlines()
            why = detail[-1] if detail else tr("exit code {0}").format(code)
            raise VideoError(tr("ffmpeg failed: {0}").format(why))


WRITERS = {"picture": write_picture, "gif": write_gif, "png": write_png, "mp4": write_mp4}


def main(arguments: list[str] | None = None) -> int:
    """Draw the job named on the command line; return the exit code."""
    given = sys.argv[1:] if arguments is None else arguments
    job_file, output = map(Path, given[:2])
    if given[2:]:
        use(given[2])
    try:
        job = VideoJob.from_json(job_file.read_text(encoding="utf-8"))
        pictures = Drawing(job)
        WRITERS[job.format](job, pictures, output)
        if not pictures.count:
            raise ResultsError("; ".join(pictures.notes) or tr("there is no step to show"))
    except (ResultsError, VideoError) as error:
        say(problem=str(error))
        return 1
    except MemoryError:
        say(problem=tr("not enough memory: choose a smaller size or fewer steps"))
        return 1
    except Exception as error:  # noqa: BLE001 (the GUI shows it; there is no one else to catch it)
        say(problem=f"{type(error).__name__}: {error}")
        return 1
    say(pictures=pictures.count, notes=pictures.notes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
