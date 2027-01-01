"""Selectors of faces and solids by their place, in ``geometry.source`` (ADR 0014, ADR 0060).

The same for CAD, STL and FreeCAD files, whose faces they take, and for ready-made meshes,
whose facets they take. The adapters apply them. For a ready-made mesh ``omphys validate``
checks them here, without opening the file (:func:`mesh_source_errors`); the adapters of the
other files with :func:`check_selectors`.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from omphys.application.dto.quantities import meters
from omphys.application.ports.documents import Location, dotted
from omphys.application.ports.simulation import SimulationError
from omphys.domain.geometry import Space

SOURCE: Location = ("geometry", "source")
"""Location of the block that holds the selectors."""

Coordinate = str | float


class BoxSelector(BaseModel):
    """Entities whose bounding box lies inside a box given by two opposite corners.

    Corners have three coordinates in 3D and two in 2D (the plane z = 0).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    box: list[list[Coordinate]] = Field(min_length=2, max_length=2)

    @field_validator("box")
    @classmethod
    def _two_or_three_coordinates(cls, corners: list[list[Coordinate]]) -> list[list[Coordinate]]:
        sizes = {len(corner) for corner in corners}
        if len(sizes) != 1 or sizes - {2, 3}:
            msg = (
                "each corner needs three coordinates in 3d (e.g. [0 m, 0 m, 0 m]) "
                "or two in 2d (e.g. [0 m, 0 m])"
            )
            raise ValueError(msg)
        return corners


class PlaneSelector(BaseModel):
    """Faces (3D) lying in a plane normal to an axis, e.g. ``{plane: {z: 0 m}}``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    plane: dict[Literal["x", "y", "z"], Coordinate] = Field(min_length=1, max_length=1)


class LineSelector(BaseModel):
    """Edges (2D) lying on a line normal to an axis, e.g. ``{line: {x: 0 m}}``.

    The axis is ``x`` or ``y`` in 2d, ``r`` or ``z`` in 2d_axisymmetric.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    line: dict[Literal["x", "y", "r", "z"], Coordinate] = Field(min_length=1, max_length=1)


PlaceSelector = BoxSelector | PlaneSelector | LineSelector
"""A selector by place."""

_KINDS: dict[str, type[PlaceSelector]] = {
    "plane": PlaneSelector,
    "line": LineSelector,
    "box": BoxSelector,
}


def check_selector(selector: object, space: Space, where: Location) -> None:
    """Raise unless a geometric selector fits the space (corners, plane or line, axes).

    Raises
    ------
    SimulationError
        If a box corner has the wrong number of coordinates, a ``plane`` is
        used in 2D or a ``line`` in 3D, or a line's axis is not a coordinate
        of the space.
    """
    name = dotted(where)
    solid = space is Space.SOLID
    if isinstance(selector, BoxSelector) and len(selector.box[0]) != (3 if solid else 2):
        msg = (
            f"{name}: each corner needs three coordinates in 3d, e.g. [0 m, 0 m, 0 m]"
            if solid
            else f"{name}: each corner needs two coordinates in {space.value}, e.g. [0 m, 0 m]"
        )
        raise SimulationError(msg, where)
    if isinstance(selector, PlaneSelector) and not solid:
        msg = (
            f"{name}: plane selects faces of 3d models; in {space.value} select edges "
            f"with line, e.g. {{line: {{{space.coordinates[0]}: 0 m}}}}"
        )
        raise SimulationError(msg, where)
    if isinstance(selector, LineSelector):
        if solid:
            msg = f"{name}: line selects edges of 2d models; in 3d select faces with plane"
            raise SimulationError(msg, where)
        [axis] = selector.line
        if axis not in space.coordinates:
            msg = (
                f"{name}: the axis of a line in {space.value} is "
                f"{' or '.join(space.coordinates)}, not {axis}"
            )
            raise SimulationError(msg, where)


def selector_limits(
    selector: PlaceSelector, space: Space, where: Location
) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Lowest and highest coordinates, in m, of the place a selector takes.

    One value per coordinate of the space; a plane or a line is infinite along the others.

    Raises
    ------
    SimulationError
        If the selector does not fit the space (:func:`check_selector`) or a value is not a
        length.
    """
    if space is Space.LINE:
        msg = f"{dotted(where)}: plane, line and box select facets of 2d and 3d models, not of 1d"
        raise SimulationError(msg, where)
    check_selector(selector, space, where)
    if isinstance(selector, BoxSelector):
        first, second = (
            [_place(value, (*where, "box", c, i)) for i, value in enumerate(corner)]
            for c, corner in enumerate(selector.box)
        )
        return tuple(map(min, first, second)), tuple(map(max, first, second))
    if isinstance(selector, PlaneSelector):
        [(axis, value)] = [(str(a), v) for a, v in selector.plane.items()]
        kind = "plane"
    else:
        [(axis, value)] = [(str(a), v) for a, v in selector.line.items()]
        kind = "line"
    at = _place(value, (*where, kind, axis))
    low, high = [-math.inf] * space.dimension, [math.inf] * space.dimension
    index = space.coordinates.index(axis)
    low[index] = high[index] = at
    return tuple(low), tuple(high)


def _place(value: Coordinate, where: Location) -> float:
    """Read a coordinate of a selector, in m."""
    try:
        return meters(value, where)
    except SimulationError as error:
        given = repr(value) if isinstance(value, str) else f"{value:g}"
        msg = f"{dotted(where)}: expected a length with its unit, such as 5 mm, got {given}"
        raise SimulationError(msg, where) from error


def check_selectors(blocks: Mapping[str, Mapping[str, object]], space: Space) -> None:
    """Check the selectors of a CAD, STL or FreeCAD source, without opening the file.

    Parameters
    ----------
    blocks : Mapping of str to Mapping of str to object
        The selectors of ``regions``, ``boundaries`` and ``interfaces``, by name: a place, or
        one name or a list of names of the file.
    space : Space
        The model's space.

    Raises
    ------
    SimulationError
        If a place does not fit the space or has a value that is not a length, or two regions
        or two boundaries take the same name or place, so that both would have the same solids
        or faces. Two interfaces may: each takes only what lies between its own regions.
    """
    for what, selectors in blocks.items():
        taken: dict[object, str] = {}
        for name, selector in selectors.items():
            where = (*SOURCE, what, name)
            if isinstance(selector, BoxSelector | PlaneSelector | LineSelector):
                limits = selector_limits(selector, space, where)
                if what != "interfaces" and taken.setdefault(limits, name) != name:
                    msg = f"{dotted(where)}: it selects the same place as {taken[limits]}"
                    raise SimulationError(msg, where)
            elif what != "interfaces" and (message := _twice(what, name, selector, taken)):
                raise SimulationError(f"{dotted(where)}: {message}", where)


def _twice(what: str, name: str, selector: object, taken: dict[object, str]) -> str | None:
    """Say which name of the file is in two regions or boundaries; ``taken`` has those seen."""
    both = "regions" if what == "regions" else "boundaries"
    for item in selector if isinstance(selector, list) else [selector]:
        if isinstance(item, str) and taken.setdefault(item, name) != name:
            return f"{item} is in both {both} {taken[item]} and {name}"
    return None


def read_place(value: Mapping[Any, Any], where: Location) -> PlaceSelector:
    """Read a selector by place as written in a document.

    Raises
    ------
    SimulationError
        If it is not one ``plane``, ``line`` or ``box`` with its values.
    """
    if len(value) != 1 or next(iter(value)) not in _KINDS:
        given = ", ".join(map(str, value)) or "nothing"
        msg = f"{dotted(where)}: expected one of plane (3d), line (2d) or box, got {given}"
        raise SimulationError(msg, where)
    [kind] = value
    location: Location
    inside: Any
    try:
        return _KINDS[kind].model_validate(dict(value))
    except ValidationError as error:
        first = error.errors()[0]
        location, inside = where, value
        for part in first["loc"]:  # it may end with the name of a type, which is not a key
            keys: Any = range(len(inside)) if isinstance(inside, list) else inside
            if not isinstance(inside, Mapping | list) or part not in keys:
                break
            inside = cast("Any", inside)[part]
            location = (*location, part)
        raise SimulationError(f"{dotted(location)}: {first['msg']}", location) from error


def mesh_source_errors(
    source: Mapping[str, Any], space: Space, regions: Iterable[str], boundaries: Iterable[str]
) -> list[SimulationError]:
    """List what is wrong in the names of a mesh file's source, without opening the file.

    Parameters
    ----------
    source : Mapping of str to Any
        ``geometry.source`` as written, with its ``mesh`` key.
    space : Space
        The model's space.
    regions, boundaries : iterable of str
        The names the model declares. Those of the interfaces are checked elsewhere.

    Returns
    -------
    list of SimulationError
        One for each mistake, with its location.
    """
    errors: list[SimulationError] = []
    names = {"regions": set(regions), "boundaries": set(boundaries)}
    places: dict[tuple[tuple[float, ...], tuple[float, ...]], str] = {}
    for what in ("regions", "boundaries", "interfaces"):
        block = source.get(what)
        if not isinstance(block, Mapping):
            continue
        taken: dict[object, str] = {}
        for name, value in block.items():
            where = (*SOURCE, what, name)
            if what in names and (message := _twice(what, str(name), value, taken)):
                errors.append(SimulationError(message, where))
            if what in names and str(name) not in names[what]:
                errors.append(SimulationError(f"names undeclared {what}: {name}", where))
            if not isinstance(value, Mapping):
                continue
            if what == "regions":
                msg = (
                    "the regions of a mesh file are taken by the names of its groups; plane, "
                    "line and box are for boundaries and interfaces"
                )
                errors.append(SimulationError(msg, where))
                continue
            try:
                place = selector_limits(read_place(value, where), space, where)
            except SimulationError as error:
                errors.append(error)
                continue
            if what == "boundaries" and places.setdefault(place, str(name)) != str(name):
                msg = f"it selects the same facets as boundary {places[place]}"
                errors.append(SimulationError(msg, where))
    return errors
