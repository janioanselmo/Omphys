"""Draw the pictures and the video of the official pages from runs of Omphys.

Each picture is a real run: solve the models first, with the engine, then draw. Drawing needs no
engine, only ``pip install h5py matplotlib pillow pyvista imageio-ffmpeg`` in an environment of
its own (the documentation is built without any of them)::

    bash docs/showcase/run.sh runs              # the models, one after the other
    python docs/showcase/render.py runs         # every picture and the data of the chart
    python docs/showcase/render.py runs vortex  # one of them; vortex also writes the frames
    python docs/showcase/render.py runs video   # the frames to vortex.webm and vortex.mp4

A picture ``name.webp`` comes with ``name-mesh.webp``, the mesh under it from the same camera.
"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
MEDIA = HERE.parent / "_static" / "site" / "media"
DATA = HERE / "data"

DEEP = (4, 31, 29)
"""Background of the opening and of the meshes; the zero of the colours of the flow (--deep)."""
TEAL, AMBER = (16, 146, 134), (196, 116, 24)
"""Ends of the colours of the flow: white letters keep a contrast above 3 on either."""

LINE = "#cfe5df"
"""Lines of the meshes."""

VTK_TYPE = {3: 5, 6: 22, 4: 10, 10: 24}
"""Nodes of a cell to its type in VTK: triangles (straight, curved) and tetrahedra."""

Array = Any


def load(path: Path, field: str) -> tuple[Any, list[tuple[float, Array]]]:
    """Read a field written by ``omphys run``: the mesh and (time, nodal values) pairs."""
    import h5py
    import pyvista as pv

    with h5py.File(path, "r") as file:
        points = file["Mesh/mesh/geometry"][()]
        cells = file["Mesh/mesh/topology"][()]
        steps = [
            (float(name.replace("_", ".")), values[()])
            for name, values in file[f"Function/{field}"].items()
        ]
    if points.shape[1] == 2:
        points = np.column_stack([points, np.zeros(len(points))])
    size = cells.shape[1]
    packed = np.column_stack([np.full(len(cells), size), cells]).ravel()
    grid = pv.UnstructuredGrid(packed, np.full(len(cells), VTK_TYPE[size]), points.astype(float))
    return grid, sorted(steps, key=lambda step: step[0])


def vorticity(grid: Any, velocity: Array) -> Array:
    """Return dv/dx - du/dy at the nodes, the mean of the cells around each (weighted by area)."""
    cells = grid.cells.reshape(-1, 7)[:, 1:]
    xy = grid.points[cells][:, :, :2]
    uv = velocity[cells][:, :, :2]
    # derivatives of the six quadratic shape functions at the six nodes, in (r, s)
    r = np.array([0, 1, 0, 0.5, 0.5, 0])
    s = np.array([0, 0, 1, 0, 0.5, 0.5])
    t = 1 - r - s
    dr = np.stack([1 - 4 * t, 4 * r - 1, 0 * r, 4 * (t - r), 4 * s, -4 * s])
    ds = np.stack([1 - 4 * t, 0 * r, 4 * s - 1, -4 * r, 4 * r, 4 * (t - s)])
    jacobian = np.stack(
        [np.einsum("cnk,nq->cqk", xy, dr), np.einsum("cnk,nq->cqk", xy, ds)], axis=2
    )
    slopes = np.stack([np.einsum("cnk,nq->cqk", uv, dr), np.einsum("cnk,nq->cqk", uv, ds)], axis=2)
    gradient = np.linalg.solve(jacobian, slopes)  # [cell, node, d/dx_i, u_k]
    curl = gradient[:, :, 0, 1] - gradient[:, :, 1, 0]
    weight = np.abs(np.linalg.det(jacobian))
    total = np.bincount(cells.ravel(), weight.ravel(), len(grid.points))
    return np.bincount(cells.ravel(), (curl * weight).ravel(), len(grid.points)) / total


def two_signs(values: Array, scale: float) -> Array:
    """Colour of a signed field: teal, the background at zero, amber."""
    level = np.clip(np.nan_to_num(values) / scale, -1, 1)
    level = np.sign(level) * np.maximum(np.abs(level) - 0.015, 0) ** 0.68  # lifts the far wake
    zero = np.array(DEEP, float)
    end = np.where(level[..., None] > 0, np.array(TEAL, float), np.array(AMBER, float))
    return (zero + (end - zero) * np.abs(level)[..., None] + 0.5).astype(np.uint8)


def save(image: Array, name: str, quality: int = 82) -> None:
    """Write ``image`` as ``name.webp`` and print its size."""
    path = MEDIA / f"{name}.webp"
    Image.fromarray(image).save(path, quality=quality, method=6)
    print(f"{path.name}: {image.shape[1]} x {image.shape[0]}, {path.stat().st_size // 1024} kB")


# --- the flow of the home page ---------------------------------------------------------------

D = 0.1
"""Diameter of the cylinder (m)."""
WINDOW = (-1.2, 12.4, -3.2, 3.2)
"""Part of the plane in the video, in diameters; site.css places the video from it (.wake)."""
PIXELS = 140
"""Pixels per diameter."""


def sampler(grid: Any) -> Callable[[Array], Array]:
    """Return a function that puts nodal values, one column per picture, on the pixels."""
    import pyvista as pv

    x0, x1, y0, y1 = (value * D for value in WINDOW)
    step = D / PIXELS
    width, height = round((x1 - x0) / step), round((y1 - y0) / step)
    pixels = pv.ImageData(
        dimensions=(width, height, 1),
        spacing=(step, step, 1),
        origin=(x0 + step / 2, y0 + step / 2, 0),
    )

    def sample(values: Array) -> Array:
        grid.point_data.clear()
        grid.point_data["value"] = values
        out = pixels.sample(grid)
        images = np.where(out["vtkValidPointMask"][:, None] == 1, out["value"], 0.0)
        return images.reshape(height, width, -1)[::-1]

    return sample


def vortex(runs: Path) -> None:
    """Write the frames of one period of the vortex street and its still picture."""
    grid, steps = load(runs / "vortex" / "shedding_step2_flow.h5", "velocity")
    # One period: the later instant whose velocity is closest to that of the first
    first = steps[0][1]
    skip = len(steps) // 2
    apart = [float(np.abs(velocity - first).max()) for _, velocity in steps]
    last = skip + int(np.argmin(apart[skip:]))
    print(f"period {steps[last][0] - steps[0][0]:.4f} s, largest mismatch {apart[last]:.4f} m/s")
    # The two ends differ a little: over the first instants the picture passes from what follows
    # the period to what began it, so that the video repeats without a jump.
    spin = np.stack([vorticity(grid, velocity) for _, velocity in steps], axis=1)
    fade = min(24, spin.shape[1] - last)
    weight = np.linspace(0, 1, fade, endpoint=False)
    loop = spin[:, :last].copy()
    loop[:, :fade] = weight * loop[:, :fade] + (1 - weight) * spin[:, last : last + fade]
    sample = sampler(grid)
    several = 12  # pictures at once: finding the cell of every pixel is what takes long
    images = np.concatenate(
        [sample(loop[:, k : k + several]).astype(np.float16) for k in range(0, last, several)],
        axis=2,
    )
    frames = runs / "frames"
    frames.mkdir(exist_ok=True)
    for old in frames.glob("*.png"):
        old.unlink()
    for k in range(2 * last):  # one picture in between, the mean of its neighbours: slower, smooth
        near = images[:, :, k // 2].astype(float)
        if k % 2:
            near = (near + images[:, :, (k // 2 + 1) % last]) / 2
        image = two_signs(near, 38.0)
        Image.fromarray(image).save(frames / f"{k:04d}.png", compress_level=1)
        if k == 0:
            save(image, "vortex", 86)


def social(runs: Path) -> None:
    """Draw the picture that a shared link shows: the name over the vortex street."""
    from PIL import Image, ImageDraw, ImageFont

    del runs  # taken from the still of the home page
    still = Image.open(MEDIA / "vortex.webp").convert("RGB")
    font = ImageFont.truetype(str(HERE.parent / "_static/fonts/red-hat-display.woff2"), 262)
    font.set_variation_by_axes([800])
    left, top, right, bottom = font.getbbox("O")
    # The O covers the cylinder, whose centre and diameter in the still come from the window.
    pixel = still.width / (WINDOW[1] - WINDOW[0])
    centre = (-WINDOW[0] * pixel, still.height / 2)
    scale = (right - left) / (1.2 * pixel)
    x, y = 170, 315
    corner_x, corner_y = centre[0] - x / scale, centre[1] - y / scale
    window = (corner_x, corner_y, corner_x + 1200 / scale, corner_y + 630 / scale)
    picture = still.resize((1200, 630), Image.Resampling.LANCZOS, box=window)
    pen = ImageDraw.Draw(picture)
    pen.text((x - (left + right) / 2, y - (top + bottom) / 2), "Omphys", font=font, fill="white")
    picture.save(MEDIA / "social.jpg", quality=88)


def video(runs: Path) -> None:
    """Encode the frames of ``vortex``."""
    from imageio_ffmpeg import get_ffmpeg_exe

    source = [get_ffmpeg_exe(), "-y", "-loglevel", "error", "-framerate", "30"]
    source += ["-i", str(runs / "frames" / "%04d.png")]
    colour = "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p"
    tags = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    for name, codec in {
        "vortex.webm": ["-c:v", "libvpx-vp9", "-crf", "20", "-b:v", "0", "-row-mt", "1"],
        "vortex.mp4": [
            "-c:v",
            "libx264",
            "-crf",
            "24",
            "-preset",
            "veryslow",
            "-movflags",
            "+faststart",
        ],
    }.items():
        subprocess.run([*source, "-vf", colour, *codec, *tags, str(MEDIA / name)], check=True)
        print(f"{name}: {(MEDIA / name).stat().st_size // 1024} kB")


# --- the curve of the validation -------------------------------------------------------------


def chart(runs: Path) -> None:
    """Write the vertical velocity across the lid-driven cavity, as a fraction of the lid's."""
    side, lid = 0.01, 0.01  # m, m/s
    with (runs / "lid_driven_cavity" / "main_flow_probes.csv").open(encoding="utf-8") as file:
        rows = [row for row in csv.DictReader(file) if row["probe"] == "horizontal"]
    points = [
        [round(float(row["x [m]"]) / side, 4), round(float(row["velocity[1] [m/s]"]) / lid, 5)]
        for row in rows
    ]
    text = json.dumps({"source": "examples/flow/lid_driven_cavity", "points": points})
    (DATA / "cavity_curve.json").write_text(text + "\n", encoding="utf-8", newline="\n")
    print(f"cavity_curve.json: {len(points)} points")


# --- flat pictures ----------------------------------------------------------------------------


def colours(name: str, dim: float = 0.0) -> Any:
    """Return the colour map ``name`` of the pages (``.ramp-<name>`` in site.css).

    ``dim`` is how much of the background goes into it.
    """
    from matplotlib import colormaps
    from matplotlib.colors import LinearSegmentedColormap

    base, low, high = {"heat": ("inferno", 0.12, 0.97), "field": ("viridis", 0.0, 1.0)}[name]
    ramp = colormaps[base](np.linspace(low, high, 256))
    ramp[:, :3] += dim * (np.array(DEEP) / 255 - ramp[:, :3])
    return LinearSegmentedColormap.from_list(name, ramp)


def canvas(width: int, height: int, window: tuple[float, float, float, float]) -> tuple[Any, Any]:
    """Return a figure without margins that shows ``window`` (x0, x1, y0, y1)."""
    from matplotlib.figure import Figure

    figure = Figure(figsize=(width / 100, height / 100), dpi=100)
    axes = figure.add_axes((0, 0, 1, 1))
    axes.set_axis_off()
    axes.set(xlim=window[:2], ylim=window[2:], aspect="equal", adjustable="box")
    return figure, axes


def pixels(figure: Any) -> Array:
    """Return the figure as an RGB image."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    painter = FigureCanvasAgg(figure)
    painter.draw()
    return np.asarray(painter.buffer_rgba())[:, :, :3]


def flat(grid: Any) -> Any:
    """Return the triangulation of a plane mesh (a curved cell becomes four)."""
    from matplotlib.tri import Triangulation

    size = int(grid.cells[0])
    cells = grid.cells.reshape(-1, size + 1)[:, 1:]
    if size == 6:
        cells = np.vstack([cells[:, k] for k in ([0, 3, 5], [3, 1, 4], [5, 4, 2], [3, 4, 5])])
    return Triangulation(grid.points[:, 0], grid.points[:, 1], cells)


def cavity(runs: Path) -> None:
    """Draw the temperature and the streamlines of the heated cavity."""
    folder = runs / "heated_cavity"
    grid, steps = load(folder / "main_heat.h5", "temperature")
    _, flow = load(folder / "main_flow.h5", "velocity")
    side = float(grid.points[:, 0].max())
    figure, axes = canvas(1000, 1000, (0, side, 0, side))
    mesh = flat(grid)
    axes.tripcolor(mesh, steps[-1][1][:, 0], shading="gouraud", cmap=colours("heat"))
    # The stream function is the flow below each point: the integral of u from the floor
    from matplotlib.tri import LinearTriInterpolator

    line = np.linspace(0, side, 401)
    x, y = np.meshgrid(line, line)
    u = LinearTriInterpolator(mesh, flow[-1][1][:, 0])(x, y).filled(0)
    psi = np.vstack([np.zeros(401), np.cumsum((u[1:] + u[:-1]) / 2, axis=0) * line[1]])
    levels = np.linspace(psi.min(), psi.max(), 11)[1:-1]
    axes.contour(x, y, psi, levels, colors="white", linewidths=2, alpha=0.75, linestyles="solid")
    save(pixels(figure), "heated-cavity", 84)
    kelvin = steps[-1][1][:, 0]
    look = ("heat", float(kelvin.min()), float(kelvin.max()))
    plane("cavity", mesh, kelvin, (0, side, 0, side), (1100, 1100), look)


def plane(
    name: str,
    mesh: Any,
    values: Array,
    window: tuple[float, float, float, float],
    size: tuple[int, int],
    look: tuple[str, float, float],
    finish: Callable[[Any], None] | None = None,
) -> None:
    """Draw a plane field, and its mesh over the same field dimmed."""
    from matplotlib.collections import LineCollection

    ramp, low, high = look
    cells = values.shape[0] == len(mesh.triangles)
    figure, axes = canvas(*size, window)
    figure.set_facecolor([c / 255 for c in DEEP])
    shading = {} if cells else {"shading": "gouraud"}
    axes.tripcolor(mesh, values, cmap=colours(ramp), vmin=low, vmax=high, **shading)
    if finish:
        finish(axes)
    save(pixels(figure), name)
    figure, axes = canvas(*size, window)
    figure.set_facecolor([c / 255 for c in DEEP])
    axes.tripcolor(mesh, values, cmap=colours(ramp, dim=0.62), vmin=low, vmax=high, **shading)
    ends = np.stack([mesh.x[mesh.edges], mesh.y[mesh.edges]], axis=2)
    axes.add_collection(LineCollection(ends, colors=LINE, linewidths=0.9, alpha=0.85))
    if finish:
        finish(axes)
    save(pixels(figure), f"{name}-mesh", 70)


def corner(runs: Path) -> None:
    """Draw the L-shaped plate whose mesh shrinks to 1 mm at the inner corner."""
    grid, steps = load(runs / "reentrant_corner" / "steady_heat.h5", "temperature")
    values = steps[-1][1][:, 0]
    print("corner", values.min(), values.max())
    window = (-1, 1, -1, 1)
    plane("corner", flat(grid), values, window, (1100, 1100), ("heat", 300.0, 426.0))


def ablation(runs: Path) -> None:
    """Draw the liver around the needle, both halves, with the edge of the lesion."""
    from matplotlib.patches import Rectangle
    from matplotlib.tri import Triangulation

    folder = runs / "rf_ablation"
    grid, steps = load(folder / "ablation_tissue.h5", "temperature")
    _, damage = load(folder / "ablation_tissue_thermal_damage.h5", "thermal_damage")
    half = flat(grid)
    count = len(half.x)
    mesh = Triangulation(
        np.concatenate([half.x, -half.x]) * 1e3,
        np.concatenate([half.y, half.y]) * 1e3,
        np.vstack([half.triangles, half.triangles[:, ::-1] + count]),
    )
    celsius = np.tile(steps[-1][1][:, 0] - 273.15, 2)
    omega = np.tile(damage[-1][1][:, 0], 2)
    print("ablation", celsius.min(), celsius.max(), omega.max())

    def finish(axes: Any) -> None:
        axes.tricontour(
            mesh, np.log10(np.maximum(omega, 1e-12)), [0.0], colors="white", linewidths=2.5
        )
        axes.add_patch(Rectangle((-0.75, 25), 1.5, 15, color="#8fa3a0"))
        axes.add_patch(Rectangle((-0.75, 15), 1.5, 10, color="#f2f5f3"))

    look = ("heat", 37.0, float(np.ceil(celsius.max())))
    plane("ablation", mesh, celsius, (-15, 15, 4, 36), (1050, 1120), look, finish)


def street(runs: Path) -> None:
    """Draw the speed of the vortex street, with the curved cells round the cylinder."""
    grid, steps = load(runs / "vortex" / "shedding_step2_flow.h5", "velocity")
    speed = np.linalg.norm(steps[0][1], axis=1)
    print("street", speed.min(), speed.max())
    window = (-0.16, 1.04, -0.225, 0.225)
    plane("street", flat(grid), speed, window, (1760, 660), ("field", 0.0, 1.4))


# --- solid pictures ---------------------------------------------------------------------------


def solid(
    name: str,
    parts: list[Any],
    size: tuple[int, int],
    look: tuple[str, float, float, str],
    camera: tuple[tuple[float, float, float], tuple[float, float, float], float],
    ghosts: list[Any] | None = None,
) -> None:
    """Draw the surface of the ``parts`` and the mesh on it.

    ``look`` is the colour map, its ends and the name of the data; ``camera`` is where it looks
    at, the direction it looks from and the height it shows.
    """
    import pyvista as pv

    ramp, low, high, data = look
    for mesh in (False, True):
        plotter = pv.Plotter(off_screen=True, window_size=[2 * size[0], 2 * size[1]])
        plotter.set_background([c / 255 for c in DEEP])
        for part in parts:
            surface = part.extract_surface(algorithm="dataset_surface").compute_normals(
                split_vertices=True, feature_angle=30
            )
            look_of = {"scalars": data, "cmap": colours(ramp), "clim": (low, high)}
            if mesh:
                look_of["cmap"] = colours(ramp, dim=0.62)
                plotter.add_mesh(surface, lighting=False, show_scalar_bar=False, **look_of)
                plotter.add_mesh(
                    surface, style="wireframe", line_width=1.6, color=LINE, lighting=False
                )
            else:
                plotter.add_mesh(
                    surface, smooth_shading=True, ambient=0.55, diffuse=0.55,
                    show_scalar_bar=False, **look_of
                )  # fmt: skip
        for ghost in ghosts or []:
            plotter.add_mesh(ghost, color="#6f9690", line_width=2)
        focus, direction, height = camera
        plotter.enable_parallel_projection()
        place = np.array(focus) + np.array(direction)
        plotter.camera_position = [tuple(place), focus, (0, 0, 1)]
        plotter.camera.parallel_scale = height / 2
        plotter.reset_camera_clipping_range()
        shot = Image.fromarray(plotter.screenshot(return_img=True))
        plotter.close()
        image = np.asarray(shot.resize(size, Image.Resampling.LANCZOS))
        save(image, f"{name}-mesh" if mesh else name, 70 if mesh else 82)


def mode(runs: Path) -> None:
    """Draw a bending mode of the clamped beam, bent by a visible amount."""
    grid, steps = load(runs / "cantilever_modes" / "modes_solid.h5", "displacement")
    index = 2  # the third mode: the second bending, with one point at rest
    shape = steps[index][1]
    rest = grid.copy()
    size = np.linalg.norm(shape, axis=1)
    grid.points = np.asarray(grid.points) + 0.16 * shape / size.max()
    grid.point_data["size"] = size / size.max()
    print("mode", [round(when, 3) for when, _ in steps], np.abs(shape).max(axis=0))
    edges = rest.extract_feature_edges(feature_angle=60, boundary_edges=True)
    camera = ((0.5, 0.025, 0.072), (-0.75, -1.5, 0.75), 0.49)
    solid("mode", [grid], (1600, 760), ("field", 0.0, 1.0, "size"), camera, [edges])


def needles(runs: Path) -> None:
    """Draw the electric field around two needles, cut through both of them."""
    folder = runs / "electroporation_needles"
    grid, steps = load(folder / "pulses_electric.h5", "electric_potential")
    grid.point_data["potential"] = steps[2][1][:, 0]  # the third instant: 500 V
    field = grid.compute_derivative(scalars="potential", gradient="field").point_data["field"]
    grid.point_data["strength"] = np.linalg.norm(field, axis=1) / 1e5  # V/m to kV/cm
    print("needles", steps[2][0], np.percentile(grid.point_data["strength"], [50, 90, 99, 100]))
    halves = [grid, grid.reflect((1, 0, 0), point=(0, 0, 0))]
    camera = ((0.0, 0.0065, 0.0098), (-0.12, -0.3, 0.16), 0.0305)
    solid("needles", halves, (1500, 1200), ("field", 0.0, 1.3, "strength"), camera)


PICTURES: dict[str, Callable[[Path], None]] = {
    "vortex": vortex,
    "video": video,
    "social": social,
    "chart": chart,
    "cavity": cavity,
    "corner": corner,
    "ablation": ablation,
    "street": street,
    "mode": mode,
    "needles": needles,
}


def main() -> None:
    """Draw the pictures named on the command line, or all."""
    runs = Path(sys.argv[1]).resolve()
    MEDIA.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[2:] or [name for name in PICTURES if name != "video"]:
        PICTURES[name](runs)


if __name__ == "__main__":
    main()
