"""The outline of a shape as it is being edited, for a live drawing (ADR 0066, stage 3).

:func:`outline` reads the outline of a ``polygon``, ``profile``, ``extrude`` or ``revolve`` as the
run does, with the parameters of the model, but goes on when something is wrong: it gives the
segments that can be drawn and says what is wrong with which. No Gmsh is needed.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from omphys.application.dto.parameters import resolve_parameters
from omphys.application.ports.documents import Location
from omphys.application.ports.simulation import SimulationError
from omphys.domain.geometry import ContourError, Segment
from omphys.domain.geometry.contour import TOUCH
from omphys.infrastructure.gmsh.locations import meters
from omphys.infrastructure.gmsh.profiles import SegmentSource, read_outline

Point = tuple[float, float]
"""A point of the outline's plane, in m."""

ARC_STEPS = 64
"""How many lines draw an arc; a multiple of four, so its quarters are points."""


@dataclass(frozen=True, slots=True)
class OutlineSegment:
    """A segment of an outline.

    Parameters
    ----------
    name : str
        The side it is: its own name, or ``side1``, ``side2``... by its place.
    points : tuple of tuple of float
        The two ends of a line, or :data:`ARC_STEPS` + 1 points along an arc, in m; empty when a
        value cannot be read.
    """

    name: str
    points: tuple[Point, ...] = ()


@dataclass(frozen=True, slots=True)
class Outline:
    """What there is of an outline.

    Parameters
    ----------
    segments : tuple of OutlineSegment
        Its segments, in order.
    closed : bool
        Whether the last one ends where the first starts, as far as both can be read.
    area : float or None
        The area inside, in m²; ``None`` when something is wrong.
    problem : str
        What is wrong, empty when nothing is.
    location : tuple
        Where that is in the shape: ``("segments", 2, "to")``.
    """

    segments: tuple[OutlineSegment, ...] = ()
    closed: bool = True
    area: float | None = None
    problem: str = ""
    location: Location = ()

    @property
    def at(self) -> int | None:
        """The segment at fault, from 0."""
        return next((key for key in self.location if isinstance(key, int)), None)


def outline(shape: Mapping[str, Any], parameters: Mapping[str, Any] | None = None) -> Outline:
    """Read the outline of a shape for a drawing.

    Parameters
    ----------
    shape : Mapping
        The shape as the model file writes it.
    parameters : Mapping, optional
        The ``parameters`` block of the model, which the lengths may refer to.

    Returns
    -------
    Outline
        The segments; never raises for what the shape holds.
    """
    keys = ("points", "start", "segments")
    written = {key: _plain(shape[key]) for key in keys if shape.get(key) is not None}
    resolved = resolve_parameters({"parameters": _plain(parameters or {}), "shape": written})
    # With a bad parameter the document comes back as it was: what refers to one is not drawn.
    data = resolved.data["shape"]
    segments, closed = _drawn(data)
    if resolved.problems:
        first = resolved.problems[0]
        place = first.location[1:] if first.location[:1] == ("shape",) else ()
        return Outline(segments, closed, None, first.message, place)
    try:
        points, start = data.get("points"), data.get("start")
        rows = data.get("segments")
        if points is None and (start is None or rows is None):
            return Outline(segments, closed, None, "the outline has no points yet")
        sources = None if rows is None else [SegmentSource.model_validate(row) for row in rows]
        contour, _ = read_outline(
            None if rows is not None else [_pair(p) for p in points],
            None if start is None else _pair(start),
            sources,
            (),
            axis=shape.get("primitive") == "revolve",
        )
    except ValidationError as error:
        first_error = error.errors()[0]
        return Outline(segments, closed, None, str(first_error["msg"]))
    except SimulationError as error:
        return Outline(segments, closed, None, str(error), tuple(error.location))
    return Outline(segments, closed, abs(contour.signed_area))


def _pair(value: Any) -> list[Any]:
    if not isinstance(value, list) or len(value) != 2:
        msg = f"a point has two lengths, got {value}"
        raise SimulationError(msg)
    return value


def _drawn(data: Mapping[str, Any]) -> tuple[tuple[OutlineSegment, ...], bool]:
    """Return the segments, those that can be read with their points, and whether they close."""
    rows = data.get("segments")
    if isinstance(rows, list):
        items = [row if isinstance(row, Mapping) else {} for row in rows]
        corners = [_point(data.get("start")), *(_point(item.get("to")) for item in items)]
        through = [_point(item.get("through")) for item in items]
        arcs = [item.get("through") is not None for item in items]
        names = [item.get("name") for item in items]
    elif isinstance(points := data.get("points"), list):
        corners = [_point(p) for p in (*points, *points[:1])]
        through, arcs, names = [None] * len(points), [False] * len(points), [None] * len(points)
    else:
        return (), True
    first, last = corners[0], corners[-1]
    closed = first is not None and last is not None and math.dist(first, last) <= TOUCH
    segments = []
    for index, name in enumerate(names):
        line = _line(corners[index], through[index], corners[index + 1], arcs[index])
        segments.append(OutlineSegment(str(name or f"side{index + 1}"), line))
    return tuple(segments), closed


def _line(
    start: Point | None, through: Point | None, end: Point | None, arc: bool
) -> tuple[Point, ...]:
    if start is None or end is None or (arc and through is None):
        return ()
    if through is None:
        return (start, end)
    try:
        curve = Segment.arc(start, through, end)
    except ContourError:
        return (start, through, end)
    return tuple(curve.point(k / ARC_STEPS) for k in range(ARC_STEPS + 1))


def _point(value: Any) -> Point | None:
    if not isinstance(value, Sequence) or isinstance(value, str) or len(value) != 2:
        return None
    try:
        return (meters(value[0], "x"), meters(value[1], "y"))
    except (SimulationError, TypeError):
        return None


def _plain(value: Any) -> Any:
    """Return a copy as plain maps and lists, whatever reader they came from."""
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, str):
        return [_plain(item) for item in value]
    return value
