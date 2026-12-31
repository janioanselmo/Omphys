"""Make the pictures of the example gallery of the interface, and measure how long each runs.

Two steps, because the engine and the interface live in different environments:

    python scripts/example_gallery.py solve FOLDER [name ...]          # where the FEM engine is
    uv run python scripts/example_gallery.py draw FOLDER [name ...]    # where the interface is

``solve`` runs each example of the gallery with ``omphys run`` (or ``sweep``), twice: first with
nothing compiled before, as somebody who has just installed Omphys, then again. The results go to
``FOLDER/<name>/results`` and the times to ``FOLDER/times.json``, with the load of the computer.
For times like those of an installed engine, have its code on the disk of Linux, not of Windows.
``draw`` makes ``gui/src/omphys_gui/gallery/<name>.png`` of those results: the field over the
geometry on a transparent background, for the light and the dark theme, without any words.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
GUI = ROOT / "gui" / "src" / "omphys_gui"
TIMES = "times.json"
SIZE = (512, 320)
"""Pixels of a picture: twice what a card shows, for screens with a scale of 200 %."""

LINE = "#808080"
"""Of the edges: a grey that is seen on a light and on a dark card."""


@dataclass(frozen=True, slots=True)
class View:
    """What to draw of an example.

    Parameters
    ----------
    field : str
        The field that gives the colours; of a 1D model, that of the curve.
    turned : float, optional
        Degrees that an axisymmetric section is turned around its axis, to be seen as the body.
    long : float, optional
        Metres that a plane section is drawn long, to be seen as the body.
    along : tuple of float, optional
        Where the eye is, seen from the centre; that of a drawing in the plane by default.
    up : tuple of float, optional
        What is up in the picture.
    streams : bool, optional
        Whether to draw the lines that a velocity follows.
    mesh : bool, optional
        Whether to draw the cells.
    frame : int, optional
        The instant or the mode; the last by default.
    component : int, optional
        The component that gives the colours, instead of the magnitude.
    halved : bool, optional
        Whether to cut the front half away, to see the inside.
    part : float, optional
        The part of the height that is drawn, from below, of a body too long to be seen.
    top : float, optional
        The value (SI) of the last colour, where the largest is that of a sharp edge.
    """

    field: str
    turned: float = 0.0
    long: float = 0.0
    along: tuple[float, float, float] | None = None
    up: tuple[float, float, float] = (0.0, 0.0, 1.0)
    streams: bool = False
    mesh: bool = False
    frame: int = -1
    component: int | None = None
    halved: bool = False
    part: float = 1.0
    top: float | None = None


_BESIDE = (1.0, -1.6, 1.0)
VIEWS: dict[str, View] = {
    "steel_wall": View("temperature", along=_BESIDE),
    "hollow_sphere": View("temperature", along=(-0.35, 1.0, 0.5), halved=True),
    "circuit_board": View("temperature", along=(1.0, 1.0, 1.2)),
    "hot_water_pipe": View(
        "temperature", turned=270.0, along=(1.0, 0.45, 0.8), up=(0.0, 1.0, 0.0)
    ),
    "heat_sink": View("temperature", along=(1.0, -1.3, 0.9)),
    "insulated_wall": View("temperature", long=1.6, along=(-1.0, 0.45, 0.8), up=(0.0, 1.0, 0.0)),
    "copper_trace": View("temperature", long=0.03, along=(0.7, 0.9, 1.0), up=(0.0, 1.0, 0.0)),
    "bracket_with_hole": View("von_mises_stress"),
    "thermal_stress_pipe": View("von_mises_stress", turned=270.0, along=(1.0, 0.45, 0.8)),
    "joule_wire": View("temperature", turned=270.0, along=(1.0, 0.45, 0.8), part=0.04),
    "busbar": View("electric_potential", along=_BESIDE),
    "capacitor_fringing": View("electric_potential"),
    "cantilever": View("von_mises_stress"),
    "cantilever_modes": View("displacement", along=_BESIDE, frame=2),
    "rubber_pad": View("displacement", turned=270.0, along=(1.0, 0.45, 0.8)),
    "lid_driven_cavity": View("velocity", streams=True),
    "heated_cavity": View("temperature", streams=True),
    "heated_pipe": View("temperature", turned=180.0, along=(0.5, -1.0, -0.35), up=(1.0, 0.0, 0.0)),
    "reactive_channel": View("concentration"),
    "reentrant_corner": View("temperature", mesh=True),
    "oscillating_wall": View("temperature", mesh=True),
    "electroporation_tumor": View("peak_field", along=(0.4, -1.0, 0.45), frame=6, top=1e5),
    "electroporation_needles": View("electric_potential", along=(-1.0, -1.6, 1.4)),
}
"""How each example is drawn; without an entry, its temperature or its concentrations."""


def folders() -> dict[str, str]:
    """Return the folder in ``examples`` of each example, read without importing the interface."""
    text = (ROOT / "gui" / "hatch_build.py").read_text(encoding="utf-8")
    listed = re.search(r"^EXAMPLES = \((.*?)^\)", text, re.DOTALL | re.MULTILINE)
    assert listed is not None
    return {folder.rpartition("/")[2]: folder for folder in re.findall(r'"(.+?)"', listed[1])}


def solve(output: Path, names: list[str]) -> None:
    """Run the examples, one at a time, and write how long each took."""
    import yaml

    times_file = output / TIMES
    times = json.loads(times_file.read_text(encoding="utf-8")) if times_file.is_file() else {}
    for name in names:
        folder = output / name
        folder.mkdir(parents=True, exist_ok=True)
        source = ROOT / "examples" / folders()[name] / "model.yaml"
        model = yaml.safe_load(source.read_text(encoding="utf-8"))
        model.setdefault("output", {})["formats"] = ["vtk"]
        file = folder / "model.yaml"
        file.write_text(yaml.safe_dump(model, sort_keys=False), encoding="utf-8")
        command = ["omphys", "sweep" if "sweep" in model else "run", str(file)]
        command += ["-o", str(folder / "results")]
        measured: dict[str, float] = {}
        with tempfile.TemporaryDirectory() as cache:
            for run in ("first", "again"):
                measured[f"load_{run}"] = round(os.getloadavg()[0], 1)
                start = time.perf_counter()
                done = subprocess.run(
                    command,
                    env={**os.environ, "XDG_CACHE_HOME": cache},
                    capture_output=True,
                    text=True,
                    timeout=1200,
                    check=False,
                )
                measured[run] = round(time.perf_counter() - start, 1)
                if done.returncode:
                    raise SystemExit(f"{name}: {done.stdout}\n{done.stderr}")
        times[name] = measured
        print(name, measured, flush=True)
        times_file.write_text(json.dumps(times, indent=2), encoding="utf-8")


def draw(output: Path, names: list[str]) -> None:
    """Draw the results that :func:`solve` left."""
    from omphys_gui.model.gallery import PICTURES
    from omphys_gui.model.results import open_results
    from omphys_gui.view3d.results import load_frame

    PICTURES.mkdir(exist_ok=True)
    for name in names:
        folder = output / name / "results"
        points = sorted(folder.glob("point_*"))  # of a sweep
        run = open_results(points[0] if points else folder)
        low, high = load_frame(run.fields[0], run.fields[0].frames[0]).bounds[2:4]
        line = low == high  # a 1D model
        if points:
            image = _pile([open_results(point) for point in points])
        elif line:
            image = _curves(run)
        else:
            image = _field(run, VIEWS.get(name, View("temperature")))
        small = image.resize(SIZE, _pil().Resampling.LANCZOS)
        file = PICTURES / f"{name}.png"
        small.save(file, optimize=True)
        print(name, file.stat().st_size, flush=True)


def _pil() -> Any:
    from PIL import Image

    return Image


def _field(run: Any, view: View) -> Any:
    """Return a picture of a field over the geometry, as the results view colours it."""
    import pyvista as pv

    from omphys_gui.view3d.results import (
        COLOUR_MAP,
        Section,
        attach_displacement,
        automatic_scale,
        load_deformable,
        load_frame,
        outline,
        section,
        values,
        warp,
    )

    field = next(f for f in run.fields if f.name == view.field)
    frame = field.frames[view.frame]
    mesh = load_frame(field, frame)
    moved = run.displacement_for(field)
    if moved is not None:
        if moved is field:
            attach_displacement(mesh, field)
        else:
            mesh = load_deformable(mesh, field, frame, moved)
        scale = automatic_scale(mesh, moved)
    colours = values(mesh, field, view.component)
    limits = float(colours.min()), float(colours.max()) if view.top is None else view.top
    target = mesh.point_data if field.name in mesh.point_data else mesh.cell_data
    target["colour"] = colours
    if view.part < 1.0:
        mesh = section(mesh, Section("clip", 1, view.part))
    if view.halved:
        mesh = section(mesh, Section("clip", 1))
    still, drawn = mesh, mesh if moved is None else warp(mesh, scale)
    width, height = SIZE
    plotter = pv.Plotter(off_screen=True, window_size=(3 * width, 3 * height))
    line = {"color": LINE, "line_width": 5, "lighting": False}
    edges = outline(still)
    if moved is not None:
        edges.points = (
            edges.points + scale * still.point_data["omphys_displacement"][edges["omphys_point"]]
        )
        if not view.turned:
            plotter.add_mesh(outline(still), color=LINE, line_width=2, lighting=False)
    if view.turned or view.long:
        flat = drawn.extract_surface(algorithm=None)
        surface = (
            _turned(flat, view.turned)
            if view.turned
            else flat.extrude((0.0, 0.0, view.long), capping=True)
        )
        plotter.add_mesh(surface, scalars="colour", cmap=COLOUR_MAP, clim=limits, lighting=False)
        edges = surface.extract_feature_edges(40.0)
    else:
        plotter.add_mesh(drawn, scalars="colour", cmap=COLOUR_MAP, clim=limits, lighting=False)
    if view.mesh:
        plotter.add_mesh(
            drawn.extract_all_edges(), color="white", line_width=1.5, opacity=0.6, lighting=False
        )
    if edges.n_points:
        plotter.add_mesh(edges, **line)
    if view.streams:
        velocity = next(f for f in run.fields if f.name == "velocity")
        lines = _stream_lines(load_frame(velocity, velocity.frames[-1]))
        plotter.add_mesh(lines, color="white", line_width=4, opacity=0.8, lighting=False)
    if view.along is None:
        plotter.view_xy()
    else:
        plotter.view_vector(view.along, viewup=view.up)
    return _shot(plotter)


def _pile(runs: list[Any]) -> Any:
    """Return a picture of the first field of each point of a sweep, one above the other."""
    import pyvista as pv

    from omphys_gui.view3d.results import COLOUR_MAP, load_frame, values

    plotter = pv.Plotter(off_screen=True, window_size=(3 * SIZE[0], 3 * SIZE[1]))
    fields = [run.fields[0] for run in runs]
    meshes = [load_frame(field, field.frames[-1]) for field in fields]
    colours = [values(mesh, field) for mesh, field in zip(meshes, fields, strict=True)]
    limits = min(c.min() for c in colours), max(c.max() for c in colours)
    for place, (mesh, colour) in enumerate(zip(meshes, colours, strict=True)):
        mesh["colour"] = colour
        mesh.translate((0.0, -5.0 * place * (mesh.bounds[3] - mesh.bounds[2]), 0.0), inplace=True)
        plotter.add_mesh(mesh, scalars="colour", cmap=COLOUR_MAP, clim=limits, lighting=False)
        plotter.add_mesh(
            mesh.extract_feature_edges(40.0), color=LINE, line_width=5, lighting=False
        )
    plotter.view_xy()
    return _shot(plotter)


def _shot(plotter: Any) -> Any:
    """Return what a plotter shows, as large as it fits, and close it."""
    if plotter.scalar_bars:
        plotter.remove_scalar_bar()
    plotter.enable_parallel_projection()
    plotter.enable_anti_aliasing("ssaa")
    plotter.reset_camera()
    for _ in range(3):  # the size and the place change each other a little
        _fill(plotter)
    image = plotter.screenshot(transparent_background=True, return_img=True)
    plotter.close()
    return _pil().fromarray(image)


def _stream_lines(flow: Any) -> Any:
    """Return lines that a plane flow without divergence follows in a closed box.

    They are the level lines of the stream function, the integral of the first component upwards.
    """
    import numpy as np
    import pyvista as pv

    x0, x1, y0, y1, *_ = flow.bounds
    count = 241
    steps = (x1 - x0) / (count - 1), (y1 - y0) / (count - 1)
    grid = pv.ImageData(dimensions=(count, count, 1), spacing=(*steps, 1.0), origin=(x0, y0, 0.0))
    across = np.asarray(grid.sample(flow, tolerance=1e-9)["velocity"])[:, 0]
    across = across.reshape(count, count)  # a row for each height
    stream = np.zeros((count, count))
    stream[1:] = np.cumsum(0.5 * steps[1] * (across[1:] + across[:-1]), axis=0)
    size = np.abs(stream) / np.abs(stream).max()
    grid.point_data.clear()
    grid["stream"] = size.ravel()
    return grid.contour([0.05, 0.2, 0.4, 0.6, 0.8, 0.95], scalars="stream")


def _fill(plotter: Any) -> None:
    """Bring the drawing to the edges of the picture, but for a margin."""
    import numpy as np

    plotter.render()
    seen = plotter.screenshot(transparent_background=True, return_img=True)[..., 3] > 0
    rows, columns = np.flatnonzero(seen.any(axis=1)), np.flatnonzero(seen.any(axis=0))
    high, wide = seen.shape
    camera = plotter.camera
    pixel = 2.0 * camera.parallel_scale / high
    across = np.cross(camera.direction, camera.up)
    across /= np.linalg.norm(across)
    move = across * ((columns[0] + columns[-1] - wide) / 2 * pixel) - np.asarray(camera.up) * (
        (rows[0] + rows[-1] - high) / 2 * pixel
    )
    camera.position = np.asarray(camera.position) + move
    camera.focal_point = np.asarray(camera.focal_point) + move
    camera.parallel_scale *= max(np.ptp(rows) / high, np.ptp(columns) / wide) / 0.92
    plotter.renderer.ResetCameraClippingRange()


def _turned(section: Any, angle: float) -> Any:
    """Return the body of which ``section`` is the half, turned around the axis (y of the file)."""
    import pyvista as pv

    upright = section.rotate_x(90.0, inplace=False)  # the axis becomes z
    solid = upright.extrude_rotate(angle=angle, resolution=round(angle / 3), capping=True)
    if angle == 360.0:
        return solid
    end = upright.rotate_z(angle, inplace=False)
    return pv.merge([solid, upright, end], merge_points=False)


def _curves(run: Any) -> Any:
    """Return a picture of the fields of a 1D model along it, one curve each."""
    import io

    import numpy as np
    from matplotlib.figure import Figure

    from omphys_gui.view3d.results import load_frame, values

    figure = Figure(figsize=(SIZE[0] / 100, SIZE[1] / 100), dpi=300)
    axes = figure.add_axes((0.05, 0.07, 0.9, 0.86))
    for field, colour in zip(run.fields, ("#21918c", "#d98c1f"), strict=False):
        mesh = load_frame(field, field.frames[-1])
        order = np.argsort(mesh.points[:, 0])
        place, value = mesh.points[order, 0], values(mesh, field)[order]
        axes.plot(place, value, color=colour, linewidth=4)
    for side in ("top", "right"):
        axes.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        axes.spines[side].set(color=LINE, linewidth=2)
    axes.set(xticks=(), yticks=())
    data = io.BytesIO()
    figure.savefig(data, transparent=True)
    return _pil().open(data)


def main() -> None:
    """Read the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("what", choices=("solve", "draw"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("names", nargs="*")
    given = parser.parse_args()
    if unknown := set(given.names) - set(folders()):
        parser.error(f"not in the gallery: {', '.join(sorted(unknown))}")
    names = given.names or list(folders())
    if given.what == "solve":
        solve(given.folder.resolve(), names)
    else:
        draw(given.folder.resolve(), names)


if __name__ == "__main__":
    sys.exit(main())
