"""How many cells the sizes given by hand ask for, before Gmsh makes any (ADR 0075).

Read on a built geometry with physical groups, as the preview has it: the volume of the
regions over the volume of a cell, plus the cells of each refinement and of the band where its
size grows. It is a rough number, meant to stop a size typed in the wrong unit: thin parts and
short edges, which take more cells than their volume, are not counted.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.levels import CELLS_PER_VOLUME
from omphys.infrastructure.gmsh.periodic import group
from omphys.infrastructure.gmsh.refinement import Zone, refinement_zones

_told: ContextVar[Callable[[int], None] | None] = ContextVar("omphys_cells_told", default=None)


@contextmanager
def cells_told_to(tell: Callable[[int], None] | None) -> Iterator[None]:
    """Give ``tell`` the estimate of each geometry meshed inside the block, before it is meshed.

    The geometry is built and meshed in one go by each adapter, so this is how a run knows the
    number in time to warn (:func:`tell_cells`).
    """
    token = _told.set(tell)
    try:
        yield
    finally:
        _told.reset(token)


def tell_cells(gmsh: Any, model: SimulationModel) -> None:
    """Estimate the cells of the geometry just built, if :func:`cells_told_to` wants to know.

    An estimate that fails says nothing: it must not stop a run.
    """
    tell = _told.get()
    if tell is None or (model.mesh.level is not None and not model.mesh.refinements):
        return
    try:
        cells = estimate_cells(gmsh, model)
    except Exception:  # noqa: BLE001 - Gmsh raises plain Exception
        return
    tell(cells)


def estimate_cells(gmsh: Any, model: SimulationModel) -> int:
    """Estimate the cells of the current geometry with the sizes of ``model.mesh``.

    With ``mesh.level`` only the refinements count: the level keeps to a limit of its own.

    Raises
    ------
    SimulationError
        If a refinement does not fit the geometry.
    """
    dim = model.geometry.space.dimension
    entities = [e for name in model.geometry.region_names for e in group(gmsh, dim, str(name))]
    volume = {entity: _measure(gmsh, entity) for entity in entities}
    far = _far(gmsh, model)
    cells = 0.0 if model.mesh.level is not None else sum(volume.values()) / far**dim
    for zone in refinement_zones(gmsh, model, far):
        cells += _zone_cells(gmsh, zone, volume, dim)
    return max(round(CELLS_PER_VOLUME[dim] * cells), 1)


def estimate_facets(gmsh: Any, model: SimulationModel) -> float:
    """Triangles on the faces of a 3D geometry with the sizes given by hand; its cells in 2D, 1D.

    On the high side: the sides of a refined region count whole.
    """
    if model.geometry.space.dimension < 3:
        return estimate_cells(gmsh, model)
    far = _far(gmsh, model)
    faces = gmsh.model.getEntities(2)
    cells = sum(_measure(gmsh, face) for face in faces) / far**2
    for zone in refinement_zones(gmsh, model, far):
        sides = zone.skin or faces
        cells += sum(_measure(gmsh, side) for side in sides) / zone.size**2
    return CELLS_PER_VOLUME[2] * cells


def _far(gmsh: Any, model: SimulationModel) -> float:
    """Size of the cells away from the refinements, in m; Gmsh's own without ``max_size``."""
    bounds, mesh = gmsh.model.getBoundingBox(-1, -1), model.mesh
    if mesh.max_size is not None:
        return mesh.max_size.meters
    own = math.dist(bounds[:3], bounds[3:]) / 10
    return own if mesh.min_size is None else max(own, mesh.min_size.meters)


def _zone_cells(gmsh: Any, zone: Zone, volume: dict[tuple[int, int], float], dim: int) -> float:
    """Cells of a refinement and of the band around it, over :data:`CELLS_PER_VOLUME`."""
    total = sum(volume.values())
    if zone.refinement.box is not None:
        inside = math.prod(
            max(hi - lo, 0.0)
            for lo, hi in zip(zone.refinement.box.low, zone.refinement.box.high, strict=True)
        )
        return min(inside, total) / zone.size**dim
    inside = sum(volume.get(entity, 0.0) for entity in zone.entities)
    side = sum(_measure(gmsh, entity) for entity in zone.skin)
    band = zone.reach / zone.size**dim + _growing(zone, dim)
    return inside / zone.size**dim + min(side * band, total / zone.size**dim)


def _growing(zone: Zone, dim: int) -> float:
    """Integral of ``size ** -dim`` over the band where the size grows, per unit of side."""
    small, far = zone.size, zone.far
    if far <= small * (1 + 1e-9):
        return zone.transition / small**dim
    slope = (far - small) / zone.transition
    if dim == 1:
        return math.log(far / small) / slope
    return (small ** (1 - dim) - far ** (1 - dim)) / ((dim - 1) * slope)


def _measure(gmsh: Any, entity: tuple[int, int]) -> float:
    """Length, area or volume of an entity; of its box where Gmsh does not know (an STL file)."""
    if entity[0] == 0:
        return 1.0
    try:
        return float(gmsh.model.occ.getMass(*entity))
    except Exception:  # noqa: BLE001 - Gmsh raises plain Exception
        box = gmsh.model.getBoundingBox(*entity)
        sides = sorted((hi - lo for lo, hi in zip(box[:3], box[3:], strict=True)), reverse=True)
        return math.prod(sides[: entity[0]])
