"""Where a field is highest and lowest, without saying one place where there are many (no Qt).

:mod:`~omphys_gui.view3d.summary` puts it in words.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from omphys_gui.view3d.reading import NEAR, SAME

Point = tuple[float, float, float]

ALIKE = 1e-6
"""Values this near, in parts of the range, are the same: a solver stops before it has them equal
where the exact ones are, as on both sides of a symmetric body."""


@dataclass(frozen=True, slots=True)
class Place:
    """Where a field has a value.

    Parameters
    ----------
    point : tuple of float
        One place that has it, in m, in the geometry as built.
    several : bool, optional
        Whether another place has it too.
    everywhere : bool, optional
        Whether all of what was looked at has it.
    over : tuple of str, optional
        The boundaries that have it all over, where no other place does.
    on : tuple of str, optional
        The boundaries that hold all the places that have it.
    element : bool, optional
        Whether it is the value of an element, whose centre is the point.
    """

    point: Point
    several: bool = False
    everywhere: bool = False
    over: tuple[str, ...] = ()
    on: tuple[str, ...] = ()
    element: bool = False


@dataclass(frozen=True, slots=True)
class Ends:
    """The lowest and the highest value of a field, in SI, and where they are.

    ``gaps`` says that the field has no value in some places.
    """

    low: float
    high: float
    lowest: Place
    highest: Place
    gaps: bool = False

    @property
    def same(self) -> bool:
        """Whether the field has one value everywhere."""
        return self.lowest.everywhere


def find_ends(
    shown: Any,
    name: str,
    component: int | None,
    *,
    sides: Mapping[str, Sequence[str]] | None = None,
    bounds: Sequence[float] | None = None,
    size_only: bool = False,
) -> Ends | None:
    """Return the lowest and the highest value of a field; ``None`` where it has none.

    Parameters
    ----------
    shown : pyvista.DataSet
        What to look at: a frame, or what a section leaves of it.
    name : str
        The array.
    component : int or None
        The component of a vector; ``None`` for the magnitude (or a scalar).
    sides : mapping, optional
        The sides (``xmin``) of the box around the geometry that each boundary is made of
        (:meth:`~omphys_gui.model.results.RunResults.plain_sides`).
    bounds : sequence of float, optional
        Of the whole geometry, where a section leaves a part of it: no boundary is then said to
        have a value all over.
    size_only : bool, optional
        Whether the sign means nothing, as in a mode shape.
    """
    import numpy as np

    if not shown.n_points or not shown.n_cells:
        return None
    element = name in shown.cell_data
    data = np.asarray((shown.cell_data if element else shown.point_data)[name], dtype=float)
    if data.ndim > 1:
        data = np.linalg.norm(data, axis=1) if component is None else data[:, component]
    if size_only:
        data = np.abs(data)
    known = np.isfinite(data)
    if not known.any():
        return None
    places = np.asarray(shown.cell_centers().points if element else shown.points)
    gaps = not bool(known.all())
    if gaps:
        data, places = data[known], places[known]
    low, high = float(data.min()), float(data.max())
    room = SAME * max(abs(low), abs(high))
    if high - low <= room:
        x, y, z = places[0].tolist()
        everywhere = Place((x, y, z), several=True, everywhere=True, element=element)
        return Ends(low, high, everywhere, everywhere, gaps)
    room = max(room, ALIKE * (high - low))
    whole = bounds is None
    limits = shown.bounds if bounds is None else bounds
    near = NEAR * max(limits[2 * axis + 1] - limits[2 * axis] for axis in range(3))
    on = {} if element else _on_boundaries(places, sides or {}, limits, near)

    def place(at: int, value: float) -> Place:
        x, y, z = places[at].tolist()
        have = np.abs(data - value) <= room
        several = bool((np.linalg.norm(places[have] - places[at], axis=1) > near).any())
        over: tuple[str, ...] = ()
        if several and whole and not gaps:
            full = [name for name, held in on.items() if held.any() and have[held].all()]
            if full and np.logical_or.reduce([on[name] for name in full])[have].all():
                over = tuple(full)
        holding = tuple(name for name, held in on.items() if held[have].all())
        return Place((x, y, z), several, over=over, on=holding, element=element)

    lowest = place(int(data.argmin()), low)
    return Ends(low, high, lowest, place(int(data.argmax()), high), gaps)


def _on_boundaries(
    places: Any, sides: Mapping[str, Sequence[str]], bounds: Sequence[float], near: float
) -> dict[str, Any]:
    """Return, for each boundary, which of some places are on it."""
    import numpy as np

    found = {}
    for name, own in sides.items():
        held = np.zeros(len(places), dtype=bool)
        for side in own:
            axis = "xyz".index(side[0])
            held |= np.abs(places[:, axis] - bounds[2 * axis + (side[1:] == "max")]) <= near
        found[name] = held
    return found
