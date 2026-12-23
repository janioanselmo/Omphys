"""Local mesh refinement (``mesh.refinements``, RF-05) as one Gmsh background field.

Each refinement asks for ``size`` in its zone and lets it grow linearly to the
size of the rest of the mesh over ``transition``:

- regions: a ``Constant`` field on them and a ``Threshold`` of the ``Distance``
  to their outer surface;
- boundaries: a ``Constant`` field on them and a ``Threshold`` of the
  ``Distance`` to them, flat up to ``distance``;
- a box: a ``Box`` field with that ``Thickness``.

The background field is their ``Min``. The zones are found from the physical
groups, so the same code serves every source built in Gmsh (primitives, shapes,
CAD and STL files). Without refinements nothing here runs. Gmsh is passed in by
the caller (infrastructure rule: imported lazily there).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from omphys.application.ports.documents import Location
from omphys.application.ports.simulation import SimulationError
from omphys.domain.geometry import MeshBox, MeshRefinement
from omphys.domain.model import SimulationModel
from omphys.domain.physics import Affine

GROWTH = 0.5
"""Growth of the cell size per unit of length in the default transition."""

MAX_CURVE_SAMPLES = 100_000
MAX_SURFACE_SAMPLES = 1000
"""Largest sampling of a curve, and of a surface in each direction, for ``Distance``.

A surface that needs more would have over a million cells of its own.
"""

SIDE_TOLERANCE = 0.05
"""Largest relative difference of the size at two paired points of a periodic constraint."""

_LISTS = ("PointsList", "CurvesList", "SurfacesList", "VolumesList")
_ENTITY = {0: "points", 1: "edges", 2: "faces", 3: "solids"}

Point = tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class Zone:
    """Where one refinement applies in the Gmsh model, and the sizes it asks for, in m.

    Parameters
    ----------
    refinement : MeshRefinement
        What the model file asks for.
    far : float
        Size of the rest of the mesh.
    transition : float
        Length over which the size grows from the zone's to ``far``.
    entities : tuple of (int, int)
        The zone's Gmsh entities (dimension, tag); empty for a box.
    skin : tuple of (int, int)
        The entities the distance is measured from; empty for a box.
    """

    refinement: MeshRefinement
    far: float
    transition: float
    entities: tuple[tuple[int, int], ...] = ()
    skin: tuple[tuple[int, int], ...] = ()

    @property
    def size(self) -> float:
        """Cell size in the zone, in m."""
        return self.refinement.size.meters

    @property
    def reach(self) -> float:
        """Distance from the boundaries up to which the size holds, in m."""
        given = self.refinement.distance
        return 0.0 if given is None else given.si_value

    def size_at_distance(self, distance: float) -> float:
        """Size asked for at a distance from the zone's entities (or box), in m."""
        grown = min(max(distance - self.reach, 0.0) / self.transition, 1.0)
        return self.size + grown * (self.far - self.size)

    def report(self) -> dict[str, Any]:
        """Describe the zone for the run manifest."""
        refinement = self.refinement
        entry: dict[str, Any] = {"size_m": self.size}
        if refinement.box is not None:
            entry["box_m"] = [list(refinement.box.low), list(refinement.box.high)]
        else:
            key = "regions" if refinement.regions else "boundaries"
            entry[key] = [str(n) for n in refinement.regions or refinement.boundaries]
            entry[_ENTITY[self.entities[0][0]]] = len(self.entities)
        if refinement.boundaries:
            entry["distance_m"] = self.reach
        entry["transition_m"] = self.transition
        return entry


def apply_refinements(gmsh: Any, model: SimulationModel) -> dict[str, Any]:
    """Set the background size field of ``model.mesh.refinements``.

    Call it before ``generate``, once the physical groups exist. The size then
    comes only from the field: Gmsh's sizes at points and their extension from
    the boundary into the interior are switched off.

    Returns
    -------
    dict
        What each refinement became, for the run manifest; empty without
        refinements (nothing is changed then).

    Raises
    ------
    SimulationError
        If a box lies outside the geometry, an interface has no facet, a size
        is above Gmsh's default (no ``max_size`` given), or the two sides of a
        periodic constraint would get different sizes.
    """
    refinements = model.mesh.refinements
    if not refinements:
        return {}
    bounds = gmsh.model.getBoundingBox(-1, -1)
    diagonal = math.dist(bounds[:3], bounds[3:])
    given = model.mesh.max_size
    far = diagonal / 10 if given is None else given.meters
    zones = [_zone(gmsh, model, r, far, bounds) for r in refinements]
    _check_periodic(gmsh, model, zones)
    field = gmsh.model.mesh.field
    parts = [tag for zone in zones for tag in _fields(gmsh, model, zone, diagonal)]
    smallest = field.add("Min")
    field.setNumbers(smallest, "FieldsList", parts)
    field.setAsBackgroundMesh(smallest)
    gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    gmsh.option.setNumber("Mesh.MeshSizeMax", far)
    return {str(zone.refinement.name): zone.report() for zone in zones}


# --------------------------------------------------------------------------- zones


def _zone(
    gmsh: Any,
    model: SimulationModel,
    refinement: MeshRefinement,
    far: float,
    bounds: Sequence[float],
) -> Zone:
    where: Location = ("mesh", "refinements", str(refinement.name))
    size = refinement.size.meters
    if model.mesh.max_size is None and size > far:
        msg = (
            f"mesh refinement {refinement.name}: its size ({size:g} m) is above the default size "
            f"of this geometry ({far:.3g} m, a tenth of its diagonal); give mesh.max_size"
        )
        raise SimulationError(msg, (*where, "size"))
    if refinement.transition is not None:
        transition = refinement.transition.si_value
    else:  # a size equal to ``far`` refines nothing, but the length must be positive
        transition = max((far - size) / GROWTH, size)
    if refinement.box is not None:
        low, high = _corners(refinement.box, math.inf)
        if any(
            hi < b_lo or lo > b_hi
            for lo, hi, b_lo, b_hi in zip(low, high, bounds[:3], bounds[3:], strict=True)
        ):
            msg = f"mesh refinement {refinement.name}: its box lies outside the geometry"
            raise SimulationError(msg, (*where, "box"))
        return Zone(refinement, far, transition)
    dim = model.geometry.space.dimension
    if refinement.regions:
        entities = [e for name in refinement.regions for e in _group(gmsh, dim, str(name))]
        skin = [
            (int(d), int(t))
            for d, t in gmsh.model.getBoundary(entities, combined=True, oriented=False)
        ]
    else:
        entities = [e for name in refinement.boundaries for e in _facets(gmsh, model, str(name))]
        skin = entities
    return Zone(refinement, far, transition, tuple(entities), tuple(dict.fromkeys(skin)))


def _group(gmsh: Any, dim: int, name: str) -> list[tuple[int, int]]:
    """Entities of the physical group of a region, a boundary or a restricted interface."""
    for d, tag in gmsh.model.getPhysicalGroups(dim):
        if gmsh.model.getPhysicalName(d, tag) == name:
            return [(dim, int(t)) for t in gmsh.model.getEntitiesForPhysicalGroup(dim, tag)]
    return []


def _facets(gmsh: Any, model: SimulationModel, name: str) -> list[tuple[int, int]]:
    """Entities of a boundary; an interface without a selector takes all between its regions."""
    dim = model.geometry.space.dimension
    boundary = model.geometry.boundary(name)
    if boundary.sides is None or boundary.restricted:
        return _group(gmsh, dim - 1, name)
    first, second = ({t for _, t in _group(gmsh, dim, str(side))} for side in boundary.sides)
    found = []
    for _, tag in gmsh.model.getEntities(dim - 1):
        up = {int(t) for t in gmsh.model.getAdjacencies(dim - 1, tag)[0]}
        if up & first and up & second:
            found.append((dim - 1, int(tag)))
    if not found:
        msg = (
            f"interface {name}: no facet between {boundary.sides[0]} and {boundary.sides[1]}; "
            "they share no facet"
        )
        raise SimulationError(msg, ("geometry", "interfaces", name))
    return found


def _corners(box: MeshBox, missing: float) -> tuple[Point, Point]:
    """Corners in three coordinates; those the space does not have go to ``missing``."""
    rest = 3 - len(box.low)
    low = (*box.low, *(-missing for _ in range(rest)))
    high = (*box.high, *(missing for _ in range(rest)))
    return (low[0], low[1], low[2]), (high[0], high[1], high[2])


# --------------------------------------------------------------------------- fields


def _fields(gmsh: Any, model: SimulationModel, zone: Zone, diagonal: float) -> list[int]:
    """Add the fields of a zone and return the tags to take the smallest of."""
    field = gmsh.model.mesh.field
    if zone.refinement.box is not None:
        low, high = _corners(zone.refinement.box, 10 * diagonal)
        tag = field.add("Box")
        for axis, lo, hi in zip("XYZ", low, high, strict=True):
            field.setNumber(tag, f"{axis}Min", lo)
            field.setNumber(tag, f"{axis}Max", hi)
        field.setNumber(tag, "VIn", zone.size)
        field.setNumber(tag, "VOut", zone.far)
        field.setNumber(tag, "Thickness", zone.transition)
        return [int(tag)]
    dim = zone.entities[0][0]
    constant = field.add("Constant")
    field.setNumbers(constant, _LISTS[dim], [t for _, t in zone.entities])
    field.setNumber(constant, "VIn", zone.size)
    field.setNumber(constant, "VOut", zone.far)
    tags = [int(constant)]
    groups: dict[int, list[int]] = {}
    for d, t in zone.skin:
        groups.setdefault(_sampling(gmsh, d, t, zone.size), []).append(t)
    for samples, entities in groups.items():
        distance = field.add("Distance")
        field.setNumbers(distance, _LISTS[zone.skin[0][0]], entities)
        field.setNumber(distance, "Sampling", samples)
        threshold = field.add("Threshold")
        field.setNumber(threshold, "InField", distance)
        field.setNumber(threshold, "SizeMin", zone.size)
        field.setNumber(threshold, "SizeMax", zone.far)
        field.setNumber(threshold, "DistMin", zone.reach)
        field.setNumber(threshold, "DistMax", zone.reach + zone.transition)
        tags.append(int(threshold))
    return tags


def _sampling(gmsh: Any, dim: int, tag: int, size: float) -> int:
    """Return the samples of an entity for ``Distance``, at most half a cell apart; a power of two.

    ``Distance`` measures to points sampled on curves and surfaces. Gmsh's
    default of 20 leaves gaps between them on a long edge, where the size would
    grow as if the edge were far.
    """
    if dim == 0:
        return 2
    if dim == 1:
        low, high = gmsh.model.getParametrizationBounds(1, tag)
        steps = 64
        flat = gmsh.model.getValue(
            1, tag, [low[0] + (high[0] - low[0]) * i / steps for i in range(steps + 1)]
        )
        points = [flat[i : i + 3] for i in range(0, len(flat), 3)]
        extent = sum(math.dist(a, b) for a, b in pairwise(points))
        most = MAX_CURVE_SAMPLES
    else:
        box = gmsh.model.getBoundingBox(dim, tag)
        extent = math.dist(box[:3], box[3:])
        most = MAX_SURFACE_SAMPLES
    wanted = max(2 * extent / size, 20.0)
    return int(min(2 ** math.ceil(math.log2(wanted)), most))


# --------------------------------------------------------------------------- periodic sides


def _check_periodic(gmsh: Any, model: SimulationModel, zones: Sequence[Zone]) -> None:
    """Raise unless the paired sides of every periodic constraint ask for the same sizes.

    Gmsh copies the mesh of the source side onto the target side (ADR 0052), so
    a zone that reaches the target only would be lost there without a word. The
    sizes are compared at points of the source side and their images: a grid,
    and the points nearest to the zones and to their images.

    Raises
    ------
    SimulationError
        If the sizes at two paired points differ.
    """
    dim = model.geometry.space.dimension
    if dim < 2:
        return
    for constraint in model.constraints:
        affine = constraint.transform.affine()
        inverse = _inverse(affine)
        sources = [e for n in constraint.source for e in _group(gmsh, dim - 1, str(n))]
        targets = [e for n in constraint.target for e in _group(gmsh, dim - 1, str(n))]
        points = [p for e in sources for p in _grid(gmsh, *e)]
        points += [p for z in zones for e in sources for p in _nearest(gmsh, z, *e)]
        points += [
            _moved(inverse, p) for z in zones for e in targets for p in _nearest(gmsh, z, *e)
        ]
        here = _sizes(gmsh, zones, points)
        there = _sizes(gmsh, zones, [_moved(affine, p) for p in points])
        for point, a, b in zip(points, here, there, strict=True):
            if abs(a - b) > SIDE_TOLERANCE * min(a, b):
                at = ", ".join(f"{c:.4g}" for c in point[:dim])
                msg = (
                    f"mesh.refinements ask for different sizes on the two sides of constraint "
                    f"{constraint.name}: {a:.3g} m at ({at}) m on "
                    f"{', '.join(map(str, constraint.source))} and {b:.3g} m at its image on "
                    f"{', '.join(map(str, constraint.target))}. Periodic sides share one mesh: "
                    "refine both sides alike"
                )
                raise SimulationError(msg, ("mesh", "refinements"))


def _moved(affine: Affine, point: Point) -> Point:
    x, y, z = point
    a = affine
    return (
        a[0] * x + a[1] * y + a[2] * z + a[3],
        a[4] * x + a[5] * y + a[6] * z + a[7],
        a[8] * x + a[9] * y + a[10] * z + a[11],
    )


def _inverse(affine: Affine) -> Affine:
    """Inverse of a rigid motion: the transposed rotation, and the translation taken back."""
    a = affine
    rotation = (a[0], a[4], a[8], a[1], a[5], a[9], a[2], a[6], a[10])
    shift = [
        -sum(rotation[3 * i + j] * a[4 * j + 3] for j in range(3)) for i in range(3)
    ]  # -R^T t
    r = rotation
    return (
        *(r[0], r[1], r[2], shift[0]),
        *(r[3], r[4], r[5], shift[1]),
        *(r[6], r[7], r[8], shift[2]),
        *(0.0, 0.0, 0.0, 1.0),
    )


def _grid(gmsh: Any, dim: int, tag: int) -> list[Point]:
    """Points of a side: 21 on an edge, 11 x 11 on a face (in its parameters)."""
    steps = 20 if dim == 1 else 10
    low, high = gmsh.model.getParametrizationBounds(dim, tag)
    axes = [
        [lo + (hi - lo) * i / steps for i in range(steps + 1)]
        for lo, hi in zip(low, high, strict=True)
    ]
    if dim == 1:
        parameters = [[u] for u in axes[0]]
    else:
        parameters = [[u, v] for u in axes[0] for v in axes[1]]
        parameters = [p for p in parameters if gmsh.model.isInside(2, tag, p, parametric=True)]
    return [_point(gmsh.model.getValue(dim, tag, p)) for p in parameters]


def _point(values: Sequence[float]) -> Point:
    return (float(values[0]), float(values[1]), float(values[2]))


def _nearest(gmsh: Any, zone: Zone, dim: int, tag: int) -> list[Point]:
    """Points of a side nearest to a zone's entities, or to its box's centre and corners."""
    occ = gmsh.model.occ
    if zone.refinement.box is None:
        return [_point(occ.getDistance(*e, dim, tag)[4:7]) for e in zone.entities]
    low, high = _corners(zone.refinement.box, 0.0)
    corners = {
        (x, y, z) for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])
    }
    centre = tuple((a + b) / 2 for a, b in zip(low, high, strict=True))
    found = _with_points(
        gmsh,
        [_point(centre), *sorted(corners)],
        lambda p: _point(occ.getDistance(0, p, dim, tag)[4:7]),
    )
    return found


def _sizes(gmsh: Any, zones: Iterable[Zone], points: Sequence[Point]) -> list[float]:
    """Return the size the zones ask for at each point, measured exactly with OpenCASCADE."""
    smallest = [math.inf] * len(points)
    for zone in zones:
        box = zone.refinement.box
        if box is not None:
            low, high = _corners(box, math.inf)
            distances = [_to_box(p, low, high) for p in points]
        else:
            entities = zone.entities
            distances = _with_points(
                gmsh,
                points,
                lambda p, entities=entities: min(  # type: ignore[misc]
                    float(gmsh.model.occ.getDistance(0, p, *e)[0]) for e in entities
                ),
            )
        smallest = [
            min(s, zone.size_at_distance(d)) for s, d in zip(smallest, distances, strict=True)
        ]
    return smallest


def _to_box(point: Point, low: Point, high: Point) -> float:
    gaps = (max(lo - c, c - hi, 0.0) for c, lo, hi in zip(point, low, high, strict=True))
    return math.hypot(*gaps)


def _with_points[T](gmsh: Any, points: Sequence[Point], use: Callable[[int], T]) -> list[T]:
    """Call ``use`` with an OpenCASCADE point at each place; the model never sees the points."""
    occ = gmsh.model.occ
    found = []
    for point in points:
        tag = int(occ.addPoint(*point))
        found.append(use(tag))
        occ.remove([(0, tag)])
    return found
