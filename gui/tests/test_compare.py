"""Two runs made ready to be seen beside each other, and how their numbers changed."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

pv = pytest.importorskip("pyvista")

from omphys_gui.model.results import Frame, ResultField, RunResults  # noqa: E402
from omphys_gui.view3d.compare import comparable, make_pair, twin  # noqa: E402
from omphys_gui.view3d.results import (  # noqa: E402
    Display,
    Section,
    load_deformable,
    load_frame,
    plane_position,
)


def box(length: float, name: str, values: Any, cells: int = 4) -> Any:
    grid = pv.ImageData(
        dimensions=(cells + 1, 3, 3), spacing=(length / cells, 0.5, 0.5)
    ).cast_to_unstructured_grid()
    grid.point_data[name] = values(np.asarray(grid.points))
    return grid


def run(
    folder: Path, meshes: dict[float, Any], name: str = "temperature", unit: str = "K", **more: Any
) -> RunResults:
    """Write a run with one field, by its instants."""
    folder.mkdir()
    frames = []
    for number, (time, mesh) in enumerate(meshes.items()):
        file = folder / f"{number}.vtu"
        mesh.save(file)
        frames.append(Frame(time, file, f"t = {time:g} s"))
    size = 1 if next(iter(meshes.values()))[name].ndim == 1 else 3
    field = ResultField("s_heat", "s", 1, "heat", name, unit, size, tuple(frames), **more)
    return RunResults(folder, {"model": {"name": folder.name}}, (field,))


def pair_of(now: RunResults, before: RunResults, display: Display | None = None, at: int = 0):  # type: ignore[no-untyped-def]
    field = now.fields[0]
    display = display or Display()
    mesh = load_frame(field, field.frames[at])
    if display.warp is not None:
        mesh = load_deformable(mesh, field, field.frames[at], field)
    return make_pair(now, field, field.frames[at], mesh, display, before)


def along(rise: float, base: float = 300.0) -> Any:
    return lambda points: base + rise * points[:, 0]


def test_the_colours_are_those_of_both_and_the_plane_is_at_one_place(tmp_path: Path) -> None:
    now = run(tmp_path / "now", {0.0: box(4.0, "temperature", along(10.0))})
    before = run(tmp_path / "before", {0.0: box(2.0, "temperature", along(50.0, 280.0))})
    cut = Section("clip", 0, 0.25)
    pair = pair_of(now, before, Display(section=cut, equal_values=3))
    assert pair.before is not None and not pair.problem
    for side in (pair.now, pair.before):
        assert side.display.span is not None
        assert side.display.span.limits[None] == (280.0, 380.0)
        assert plane_position(side.mesh, side.display.section) == pytest.approx(1.0)
        assert side.display.equal_values == 3
    assert pair.before.display.section.fraction == pytest.approx(0.5)
    assert "in the part shown" in pair.text and "The meshes differ" in pair.text


def test_a_plane_that_misses_the_run_before_is_told(tmp_path: Path) -> None:
    now = run(tmp_path / "now", {0.0: box(4.0, "temperature", along(10.0))})
    before = run(tmp_path / "before", {0.0: box(2.0, "temperature", along(10.0))})
    for kind in ("slice", "clip"):
        pair = pair_of(now, before, Display(section=Section(kind, 0, 0.75)))
        assert pair.note_before == "The section does not pass through this geometry."
    assert (
        "no value in one" in pair_of(now, before, Display(section=Section("slice", 0, 0.75))).text
    )
    end = pair_of(now, now, Display(section=Section("slice", 0, 1.0)))
    assert not end.note_before


def test_the_same_time_is_shown_and_not_the_same_step(tmp_path: Path) -> None:
    mesh = {t: box(1.0, "temperature", along(t)) for t in (0.0, 10.0, 20.0, 40.0)}
    before = run(tmp_path / "before", mesh)
    times = (20.0, 27.0, 60.0)
    now = run(tmp_path / "now", {t: box(1.0, "temperature", along(t)) for t in times})
    same = pair_of(now, before, at=0)
    assert same.before is not None and same.before.frame.value == 20.0
    assert same.times == ("", "") and "The values are the same in both runs." in same.text
    near = pair_of(now, before, at=1)
    assert near.times == ("t = 20 s", "t = 27 s") and "ended" not in near.text
    after = pair_of(now, before, at=2)
    assert after.times == ("t = 40 s", "t = 60 s")
    assert after.text.startswith("The previous run ended at 40 s.")


def test_a_field_that_only_one_run_has_is_told_and_keeps_its_own_colours(tmp_path: Path) -> None:
    now = run(tmp_path / "now", {0.0: box(1.0, "temperature", along(10.0))})
    before = run(tmp_path / "before", {0.0: box(1.0, "pressure", along(10.0))}, "pressure", "Pa")
    assert twin(now.fields[0], before) is None and not comparable(now, before)
    pair = pair_of(now, before)
    assert pair.before is None and pair.now.display.span is None
    assert pair.problem == "The previous run does not have this field."


def test_a_file_that_is_gone_is_told(tmp_path: Path) -> None:
    now = run(tmp_path / "now", {0.0: box(1.0, "temperature", along(10.0))})
    before = run(tmp_path / "before", {0.0: box(1.0, "temperature", along(10.0))})
    before.fields[0].frames[0].file.unlink()
    pair = pair_of(now, before)
    assert pair.before is None and "0.vtu is missing" in pair.problem


def test_modes_are_not_compared(tmp_path: Path) -> None:
    mesh = {1.0: box(1.0, "displacement", lambda p: np.outer(p[:, 0], (0.0, 0.0, 1.0)))}
    now = run(tmp_path / "now", mesh, "displacement", "", modes=True)
    before = run(tmp_path / "before", mesh, "displacement", "", modes=True)
    assert not comparable(now, before)
    assert pair_of(now, before).problem.startswith("Mode shapes are not compared")


def test_both_are_deformed_by_the_same_scale(tmp_path: Path) -> None:
    def moved(size: float) -> dict[float, Any]:
        return {0.0: box(1.0, "displacement", lambda p: np.outer(size * p[:, 0], (0, 0, 1.0)))}

    now = run(tmp_path / "now", moved(1e-3), "displacement", "m")
    before = run(tmp_path / "before", moved(3e-3), "displacement", "m")
    pair = pair_of(now, before, Display(warp=100.0, arrows=True))
    assert pair.before is not None
    assert pair.now.display.warp == pair.before.display.warp == 100.0
    assert pair.now.display.span.largest == pair.before.display.span.largest  # type: ignore[union-attr]
    assert pair.now.display.span.largest == pytest.approx(3e-3)  # type: ignore[union-attr]
    assert "(0.002 m less, 67 %)" in pair.text


@pytest.mark.parametrize(
    ("window", "size", "moves"),
    [
        ((1100, 220), (5.0, 0.25), True),  # long and low: it would be drawn over the axes
        ((560, 380), (0.4, 0.6), False),  # beside them
        ((1100, 220), (0.5, 0.5), False),
    ],
)
def test_a_long_part_leaves_the_corner_of_the_axes_free(
    window: tuple[int, int], size: tuple[float, float], moves: bool
) -> None:
    from omphys_gui.view3d.compass import ROOM
    from omphys_gui.view3d.results import ResultsScene

    scene = SimpleNamespace(
        _size=size,
        shared=False,
        plotter=SimpleNamespace(window_size=window),
        _bar_share=lambda: 0.0,
        _pixels=lambda length: length,
    )
    alone = ResultsScene._fitting_zoom(scene)  # type: ignore[arg-type]
    scene.shared = True
    both = ResultsScene._fitting_zoom(scene)  # type: ignore[arg-type]
    assert (both < alone) == moves
    if moves:
        assert (window[0] - both * size[0] * window[1]) / 2 >= ROOM - 1e-6
