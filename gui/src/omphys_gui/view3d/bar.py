"""The colour bar of a picture of the results: round numbers over it, its true ends beside it.

The least and the largest value are seldom round. They are what the colours end at, so they are
written as they are, one at each end of the bar; the numbers over it are round ones, each with a
mark where it is. No Qt.
"""

from __future__ import annotations

import math
from typing import Any

STEPS = (1.0, 2.0, 5.0)
"""Steps between round numbers, times a power of ten."""

MOST = 7
"""Most round numbers over the bar."""

LONG = 520
"""The length of the bar, in points, where the picture is wide enough."""

FOOT, THICK, SMALL, LARGE = 14, 13, 14, 17
"""The place of the bar over the foot of the picture, its height, and the letters of the numbers
and of the title, in points."""


def number_text(value: float, decimals: int) -> str:
    """Return a number rounded to so many decimals (negative: tens, hundreds), without zeros.

    Examples
    --------
    >>> [number_text(v, 2) for v in (0.5, 2.1638, -0.001, 101325.25)]
    ['0.5', '2.16', '0', '101325.25']
    >>> number_text(73117.0, -1), number_text(1.234e8, -5)
    ('73120', '1.234e+08')
    """
    rounded = round(value, decimals) + 0.0
    size = math.floor(math.log10(abs(rounded))) + 1 if rounded else 1
    return f"{rounded:.{max(size + decimals, 6)}g}"


def end_texts(low: float, high: float) -> tuple[str, str]:
    """Return the ends of a range, right to a thousandth of it or better.

    Examples
    --------
    >>> end_texts(0.0, 2.16382), end_texts(59.2161, 73.1172)
    (('0', '2.164'), ('59.22', '73.12'))
    """
    decimals = 3 - math.floor(math.log10(high - low))
    return number_text(low, decimals), number_text(high, decimals)


def round_numbers(low: float, high: float, most: int = MOST) -> tuple[tuple[float, str], ...]:
    """Return at most so many round numbers between two values, evenly spaced, and their texts.

    Without those that are at an end, where the end itself is written.

    Examples
    --------
    >>> [text for _, text in round_numbers(0.0, 2.1638)]
    ['0.5', '1', '1.5', '2']
    >>> [text for _, text in round_numbers(0.0, 100.0)]
    ['20', '40', '60', '80']
    """
    span = high - low
    power = math.floor(math.log10(span)) - 1
    while True:
        for step in STEPS:
            size = step * 10.0**power
            first, last = math.ceil(low / size - 1e-6), math.floor(high / size + 1e-6)
            if last - first + 1 > most + 2:
                continue
            found = [n * size for n in range(first, last + 1)]
            found = [v for v in found if min(v - low, high - v) > 1e-6 * span]
            if len(found) <= most:
                return tuple((v, number_text(v, -power)) for v in found)
        power += 1


def draw_bar(
    plotter: Any,
    table: Any,
    title: str,
    limits: tuple[float, float],
    pixel: float,
    ink: tuple[float, float, float],
    *,
    shade: float = 1.0,
) -> None:
    """Draw the colour bar at the foot of a picture.

    Parameters
    ----------
    plotter : pyvista.BasePlotter
        Where.
    table : numpy.ndarray
        Its colours, from the least value to the largest.
    title : str
        The quantity and its unit.
    limits : tuple of float
        The least and the largest value.
    pixel : float
        How many pixels a point of the letters takes.
    ink : tuple of float
        The colour of the letters.
    shade : float
        What the shade leaves of a colour, shown at the foot of the bar; 1 where there is none.
    """
    import numpy as np
    import pyvista as pv
    import vtk  # type: ignore[import-untyped]

    low, high = limits
    width = plotter.window_size[0]

    def letters(text: str, size: float) -> tuple[Any, float]:
        """Return a text to be placed, and how wide it is."""
        actor = vtk.vtkTextActor()
        actor.SetInput(text)
        look = actor.GetTextProperty()
        look.SetFontSize(max(round(size * pixel), 6))
        look.SetJustificationToCentered()
        look.SetColor(*ink)
        room = [0.0, 0.0]
        actor.GetSize(plotter.renderer, room)
        return actor, float(room[0])

    ends = [letters(text, SMALL) for text in end_texts(low, high)]
    side, gap = max(wide for _, wide in ends), 7.0 * pixel
    long = max(min(0.7 * width, LONG * pixel, width - 2.0 * (side + 2.0 * gap)), 0.3 * width)
    left, foot, thick = (width - long) / 2.0, FOOT * pixel, THICK * pixel
    top = foot + thick

    def add(name: str, points: Any, faces: Any, colours: Any) -> None:
        shape = pv.PolyData(np.column_stack((points, np.zeros(len(points)))), faces=faces)
        shape.point_data["rgb"] = np.round(255.0 * colours).astype(np.uint8)
        shape.set_active_scalars("rgb")
        mapper = vtk.vtkPolyDataMapper2D()
        mapper.SetInputData(shape)
        actor = vtk.vtkActor2D()
        actor.SetMapper(mapper)
        plotter.add_actor(actor, name=name, reset_camera=False, pickable=False, render=False)

    count = len(table)
    across = left + long * np.arange(count) / (count - 1)
    row = np.arange(count - 1)
    faces = np.column_stack((np.full(count - 1, 4), row, row + 1, row + 1 + count, row + count))
    strip = np.vstack([np.column_stack((across, np.full(count, y))) for y in (foot, top)])
    add("omphys-bar", strip, faces.ravel(), np.vstack((shade * table, table)))

    many = MOST
    while True:  # as many numbers as have room
        numbers = [
            (value, *letters(text, SMALL)) for value, text in round_numbers(low, high, many)
        ]
        room = max((wide for *_, wide in numbers), default=0.0) + 2.0 * gap
        apart = long * (numbers[1][0] - numbers[0][0]) / (high - low) if numbers[1:] else room
        if apart >= room or many == 1:
            break
        many -= 1
    words, marks = [], []
    for value, actor, _ in numbers:
        x = left + long * (value - low) / (high - low)
        marks.append(x)
        words.append((actor, x, top + 8.0 * pixel))
    half = max(0.5 * pixel, 0.5)
    corners = [(x + a * half, top + b * pixel) for x in marks for a, b in _MARK]
    if corners:
        quads = np.arange(len(corners)).reshape(-1, 4)
        faces = np.column_stack((np.full(len(quads), 4), quads)).ravel()
        add("omphys-bar-marks", np.array(corners), faces, np.tile(ink, (len(corners), 1)))
    else:
        plotter.remove_actor("omphys-bar-marks", reset_camera=False, render=False)
    for (actor, wide), x, way in zip(ends, (left, left + long), (-1.0, 1.0), strict=True):
        words.append((actor, x + way * (gap + wide / 2.0), foot + 0.1 * thick))
    words.append((letters(title, LARGE)[0], width / 2.0, top + 30.0 * pixel))
    for place, (actor, x, y) in enumerate(words):
        actor.SetPosition(x, y)
        plotter.add_actor(
            actor, name=f"omphys-bar-{place}", reset_camera=False, pickable=False, render=False
        )
    for place in range(len(words), MOST + 3):  # of the picture before, which had more
        plotter.remove_actor(f"omphys-bar-{place}", reset_camera=False, render=False)


def remove_bar(plotter: Any) -> None:
    """Take the colour bar away."""
    names = ("", "-marks", *(f"-{place}" for place in range(MOST + 3)))
    for name in names:
        plotter.remove_actor(f"omphys-bar{name}", reset_camera=False, render=False)


def bar_texts(plotter: Any) -> tuple[str, ...]:
    """Return what the colour bar says: the round numbers, the two ends and the title."""
    actors = (plotter.actors.get(f"omphys-bar-{place}") for place in range(MOST + 3))
    return tuple(actor.GetInput() for actor in actors if actor is not None)


_MARK = ((-1, 1.0), (1, 1.0), (1, 5.0), (-1, 5.0))
