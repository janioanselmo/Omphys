"""Cell sizes of an automatic mesh level (``mesh.level``, ADR 0075) as a Gmsh size field.

The level gives counts (:class:`~omphys.domain.geometry.LevelRule`); the sizes come from the
geometry, in two passes:

1. The geometry is meshed coarsely and measured: the thickness of each region behind the
   facets around it (a ray to the opposite side), the curvature of the sides, the width of
   the faces and the length of the edges. Each asks for a size at the nodes there, which
   grows away from them at the rate of the level.
2. The sizes on that mesh become the size field of the final one.

The cells are estimated from the same measures before meshing. Above the level's limit the
smallest sizes are raised until the estimate fits, and the report says so: a level never makes
a huge mesh by accident.

In 1D each segment (a layer) gets its own size and nothing is measured. The same code serves
every source built in Gmsh. Gmsh is passed in by the caller and numpy is imported inside the
functions (infrastructure rule).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.geometry import LevelRule
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.periodic import group

CELLS_PER_VOLUME = {1: 1.0, 2: 2.3, 3: 5.0}
"""Cells that Gmsh puts in the volume ``size ** dimension`` (measured in 3D)."""

COARSE_ALONG = 10
COARSE_AROUND = {2: 12, 3: 6}
"""Cells of the first pass along the diagonal of the body, and around a full circle."""

COARSE_GROWTH = 0.7
COARSE_SAMPLES = 40
"""Growth of the cells of the first pass, and the points on a side its distance is taken from."""

ONE_LAYER = {2: 0.9, 3: 1.4}
"""Cells in a layer thinner than a cell, relative to what its volume gives (measured)."""

COARSE_CELLS = 150_000
"""Most cells of the first pass near the bends, estimated before Gmsh makes them."""

NO_LENGTH = 1e-6
"""An edge shorter than this, relative to the diagonal, is a point: the pole of a sphere."""

LEAST_AROUND = 5
"""Least cells around a full circle: with fewer Gmsh cannot close a cylinder, and may not end."""

OVER_LIMIT = 2
"""How far :data:`LEAST_AROUND` may take the cells above the limit of the level."""

CONE_TIP = 4
"""How much finer the tip of a cone is than its base."""

MAX_RAYS = 1500
MIN_RAYS = 8
"""Facets from which the thickness of a region is measured: in all, and at least on each side."""

PARALLEL = 0.85
"""Least cosine between the two sides of a thin part: a corner is not one."""

EDGE_PRECISION = 1e-3
"""Precision of the number of cells along an edge.

Outside the coarse cells, on a curved edge, the field takes the size of the nearest node, which
jumps between two nodes: Gmsh's own 1e-9 takes minutes there, for a whole number of cells.
"""

_BLOCK = 2_000_000
"""Pairs handled at once, which bounds the memory."""

_WEIGHTS = {2: (0.47, 0.53), 3: (0.28, 0.33, 0.39)}
"""Where on a facet a ray starts: off its centre, so that it does not hit edges in line."""


@dataclass(frozen=True, slots=True)
class LevelSizes:
    """The sizes a level became on one geometry.

    Parameters
    ----------
    field : int
        Tag of the Gmsh field with the sizes.
    largest : float
        Size far from any detail, in m.
    report : dict
        What to write in the run manifest.
    """

    field: int
    largest: float
    report: dict[str, Any]


def level_sizes(gmsh: Any, model: SimulationModel, generate: int = 3) -> LevelSizes | None:
    """Measure the geometry and add the size field of ``mesh.level``; ``None`` without one.

    Call it once the physical groups exist; the model has no mesh afterwards. Gmsh's other
    sources of sizes are switched off. For the faces of a 3D geometry alone (``generate``
    below its dimension: the preview) nothing is measured, and they get the sizes of the first
    pass: their shape is what matters.
    """
    level = model.mesh.level
    if level is None:
        return None
    dimension = model.geometry.space.dimension
    rule = level.rule(dimension)
    # Where its first algorithm fails on a face Gmsh tries another, which may never end.
    gmsh.option.setNumber("Mesh.AlgorithmSwitchOnFailure", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    gmsh.option.setNumber("Mesh.LcIntegrationPrecision", EDGE_PRECISION)
    entities = [
        e for name in model.geometry.region_names for e in group(gmsh, dimension, str(name))
    ]
    bounds = _bounds(gmsh, entities)
    largest = math.dist(bounds[:3], bounds[3:]) / rule.along
    if generate < dimension:
        return _faces_alone(gmsh, entities, level.value, largest * rule.along)
    sizes = _segments if dimension == 1 else _details
    field, report = sizes(gmsh, model, entities, rule, largest)
    gmsh.option.setNumber("Mesh.MeshSizeMax", largest)
    gmsh.model.mesh.field.setAsBackgroundMesh(field)
    return LevelSizes(field, largest, {"name": level.value, "size_m": largest, **report})


def _faces_alone(
    gmsh: Any, entities: Sequence[tuple[int, int]], name: str, diagonal: float
) -> LevelSizes:
    """Sizes for the preview of a solid. Too many bends for the first pass keep the largest one."""
    bends, largest = _bends(gmsh, entities, diagonal), diagonal / COARSE_ALONG
    sizes = _asked(bends, COARSE_AROUND[2], largest)
    if sum(bends[e].cells(size, e[0], 3) for e, size in sizes.items()) > COARSE_CELLS:
        bends = {}
    gmsh.option.setNumber("Mesh.MeshSizeMax", largest)
    field = _near_bends(gmsh, bends, COARSE_AROUND[2], largest)
    gmsh.model.mesh.field.setAsBackgroundMesh(field)
    return LevelSizes(field, largest, {"name": name, "size_m": largest})


def _bounds(gmsh: Any, entities: Sequence[tuple[int, int]]) -> list[float]:
    boxes = [gmsh.model.getBoundingBox(*e) for e in entities]
    low = [min(b[i] for b in boxes) for i in range(3)]
    return [*low, *(max(b[i] for b in boxes) for i in range(3, 6))]


# --------------------------------------------------------------------------- 1D


def _segments(
    gmsh: Any,
    model: SimulationModel,
    entities: Sequence[tuple[int, int]],
    rule: LevelRule,
    largest: float,
) -> tuple[int, dict[str, Any]]:
    """Give each segment at least ``rule.across`` cells."""
    field = gmsh.model.mesh.field
    tags, cells, smallest = [], 0, largest
    for dim, tag in entities:
        box = gmsh.model.getBoundingBox(dim, tag)
        length = math.dist(box[:3], box[3:])
        count = max(rule.across, math.ceil(length / largest * (1 - 1e-9)))
        size = length / count
        constant = field.add("Constant")
        field.setNumbers(constant, "CurvesList", [tag])
        field.setNumber(constant, "VIn", size)
        field.setNumber(constant, "VOut", largest)
        field.setNumber(constant, "IncludeBoundary", 0)  # not at the end of the next segment
        tags.append(constant)
        cells += count
        smallest = min(smallest, size)
    least = field.add("Min")
    field.setNumbers(least, "FieldsList", tags)
    return int(least), {"smallest_size_m": smallest, "estimated_cells": cells}


# --------------------------------------------------------------------------- 2D and 3D


@dataclass(frozen=True, slots=True)
class _Coarse:
    """The coarse mesh of the first pass."""

    points: Any
    """Coordinates of the nodes, (node, 3)."""
    row: Any
    """Row in ``points`` of each Gmsh node tag."""

    def cells(self, gmsh: Any, dim: int, tag: int) -> Any:
        """Rows of the corners of the cells of an entity, (cell, corner)."""
        import numpy as np

        _, _, found = gmsh.model.mesh.getElements(dim, tag)
        flat = np.asarray(found[0] if found else [], dtype=np.int64)
        return self.row[flat].reshape(-1, dim + 1)

    def volumes(self, cells: Any) -> Any:
        """Length, area or volume of cells."""
        import numpy as np

        corners = self.points[cells]
        edges = corners[:, 1:] - corners[:, :1]
        if edges.shape[1] == 1:
            return np.linalg.norm(edges[:, 0], axis=1)
        if edges.shape[1] == 2:
            return np.linalg.norm(np.cross(edges[:, 0], edges[:, 1]), axis=1) / 2
        return np.abs(np.linalg.det(edges)) / 6

    def heights(self, cells: Any, volumes: Any) -> Any:
        """Smallest height of cells: ``dim`` times the volume over the largest facet."""
        import numpy as np

        dim = cells.shape[1] - 1
        facets = [
            self.volumes(np.delete(cells, corner, axis=1)) for corner in range(cells.shape[1])
        ]
        return dim * volumes / np.maximum(np.max(facets, axis=0), 1e-300)


def _details(
    gmsh: Any,
    model: SimulationModel,
    entities: Sequence[tuple[int, int]],
    rule: LevelRule,
    largest: float,
) -> tuple[int, dict[str, Any]]:
    """Measure the details of a 2D or 3D geometry and add the field of their sizes."""
    import numpy as np

    dim = entities[0][0]
    _coarse_mesh(gmsh, model, entities, largest * rule.along)
    tags, flat, _ = gmsh.model.mesh.getNodes()
    row = np.zeros(int(max(tags)) + 1, dtype=np.int64)
    row[np.asarray(tags).astype(np.int64)] = np.arange(len(tags))
    coarse = _Coarse(np.asarray(flat).reshape(-1, 3), row)

    thickness = np.full(len(coarse.points), np.inf)
    for entity in entities:
        _thin_parts(gmsh, coarse, entity, thickness)
    size = thickness / rule.across
    coarsest = np.full(len(size), np.inf)
    _curved_and_small(gmsh, coarse, entities, rule, largest, size, coarsest)
    size = np.minimum(size, largest)
    cells = np.concatenate([coarse.cells(gmsh, *e) for e in entities])
    size = _graded(model, coarse.points, cells, size, rule.growth, largest)
    coarsest = _graded(model, coarse.points, cells, coarsest, rule.growth, largest)
    volumes = coarse.volumes(cells)
    # A coarse cell beside a thin part has nodes on it and is not thin itself.
    thin = np.maximum(thickness[cells].min(axis=1), coarse.heights(cells, volumes))

    def raised(floor: float) -> Any:
        return np.maximum(size, np.minimum(floor, coarsest))

    def count(floor: float) -> float:
        return _estimate(raised(floor)[cells], thin, volumes, dim)

    finest = float(size[cells].min())
    estimate, report = count(finest), {}
    if estimate > rule.max_cells:
        report["limited"] = {
            "max_cells": rule.max_cells,
            "wanted_size_m": finest,
            "wanted_cells": round(estimate),
        }
        floor = _raised(count, finest, largest, rule.max_cells)
        estimate = count(floor)
        if estimate > OVER_LIMIT * rule.max_cells:
            raise _too_many(model, estimate, rule.max_cells)
        size = raised(floor)
    corners = coarse.points[cells]
    _drop_mesh(gmsh, entities)
    field = _field(gmsh, corners, size[cells])
    return field, {
        "smallest_size_m": float(size[cells].min()),
        "estimated_cells": round(estimate),
        **report,
    }


def _field(gmsh: Any, corners: Any, size: Any) -> int:
    """Add the field that interpolates the sizes on the cells of the coarse mesh."""
    import numpy as np

    kind = {3: "ST", 4: "SS"}[size.shape[1]]
    view = gmsh.view.add("mesh level")
    data = np.concatenate([corners.transpose(0, 2, 1).reshape(len(size), -1), size], axis=1)
    gmsh.view.addListData(view, kind, len(size), data.ravel())
    field = gmsh.model.mesh.field
    tag = field.add("PostView")
    field.setNumber(tag, "ViewTag", view)
    return int(tag)


def _too_many(model: SimulationModel, cells: float, most: int) -> SimulationError:
    level = model.mesh.level
    assert level is not None
    return SimulationError(
        f"mesh.level {level.value}: the curved details of the geometry are too small and too "
        f"long for this level: they need about {cells:,.0f} cells, for a limit of {most:,}. "
        "Leave the smallest ones out of the geometry, or give the sizes by hand "
        "(mesh.max_size with refinements)",
        ("mesh", "level"),
    )


def _coarse_mesh(
    gmsh: Any, model: SimulationModel, entities: Sequence[tuple[int, int]], diagonal: float
) -> None:
    """Mesh the geometry coarsely; more finely where Gmsh fails, as it does around many holes.

    The cells are small only at curved sides and short edges and grow away from them: between
    two details there are nodes for the size to grow and fall.

    Raises
    ------
    SimulationError
        If the details take too many cells already here, estimated before Gmsh makes any.
    RuntimeError
        With what Gmsh says of the last attempt.
    """
    dim = entities[0][0]
    mesh = gmsh.model.mesh
    bends = _bends(gmsh, entities, diagonal)
    # After an exception Gmsh stays busy and meshes nothing more: read the outcome instead.
    abort = gmsh.option.getNumber("General.AbortOnError")
    gmsh.option.setNumber("General.AbortOnError", 0)
    failure = ""
    try:
        for finer in (1, 2, 4):
            largest = diagonal / (finer * COARSE_ALONG)
            gmsh.option.setNumber("Mesh.MeshSizeMax", largest)
            around = finer * COARSE_AROUND[dim]
            sizes = _asked(bends, around, largest)
            cells = sum(bends[e].cells(size, e[0], dim) for e, size in sizes.items())
            if cells > COARSE_CELLS:
                raise RuntimeError(failure) if failure else _too_many(model, cells, COARSE_CELLS)
            mesh.field.setAsBackgroundMesh(_near_bends(gmsh, bends, around, largest))
            mesh.generate(dim)
            if all(len(mesh.getElements(*e)[0]) for e in entities):
                return
            failure = gmsh.logger.getLastError() or "Gmsh made no cells"
            _drop_mesh(gmsh, entities)
    finally:
        gmsh.option.setNumber("General.AbortOnError", abort)
    raise RuntimeError(failure)


def _is_discrete(gmsh: Any, entity: tuple[int, int]) -> bool:
    """Whether a side comes from the facets of an STL file.

    Gmsh cuts them into faces and edges of its own, whose length and curvature say nothing.
    """
    return str(gmsh.model.getType(*entity)).startswith("Discrete")


def _drop_mesh(gmsh: Any, entities: Sequence[tuple[int, int]]) -> None:
    """Drop the coarse mesh. The faces of an STL file keep theirs until Gmsh replaces it.

    Without it Gmsh 4.15 never ends meshing them again.
    """
    faces = [e for e in entities if e[0] == 2] or _boundary(gmsh, entities)
    gmsh.model.mesh.clear(entities if any(_is_discrete(gmsh, f) for f in faces) else [])


@dataclass(frozen=True, slots=True)
class _Bend:
    """How sharply a side of the geometry bends, measured before any mesh."""

    radius: float
    """Radius of the sharpest bend, or a sixth of the length of a shorter edge, in m."""
    extent: float
    """Length of an edge, area of a face."""

    def cells(self, size: float, side: int, dim: int) -> float:
        """Cells of the first pass that grow away from ``size`` on this side.

        The integral of the cells over the distance to a side of dimension ``side``, in a body
        of dimension ``dim``.
        """
        if side == dim - 1:  # a band on its two sides
            around = 2 * self.extent / ((dim - 1) * COARSE_GROWTH * size ** (dim - 1))
        else:  # an edge in 3D
            around = math.pi * self.extent / (COARSE_GROWTH**2 * size)
        return CELLS_PER_VOLUME[dim] * around


def _bends(
    gmsh: Any, entities: Sequence[tuple[int, int]], diagonal: float
) -> dict[tuple[int, int], _Bend]:
    """Measure the sides of the geometry, and in 3D their edges too."""
    sides = _boundary(gmsh, entities)
    if entities[0][0] == 3:
        sides = [*sides, *_boundary(gmsh, sides)]
    return {e: _bend(gmsh, e, diagonal) for e in sides if not _is_discrete(gmsh, e)}


def _bend(gmsh: Any, entity: tuple[int, int], diagonal: float) -> _Bend:
    """Measure the bend of an edge or a face.

    An edge without length, as the pole of a sphere or the tip of a cone, is a point: it does
    not bend. Taken for a detail, its size of nearly zero made Gmsh fill the memory.
    """
    import numpy as np

    dim, tag = entity
    straight = _Bend(math.inf, 0.0)
    try:
        extent = float(gmsh.model.occ.getMass(dim, tag))
        if extent <= (NO_LENGTH * diagonal) ** dim:
            return straight
        low, high = gmsh.model.getParametrizationBounds(dim, tag)
        steps = np.linspace(0.05, 0.95, 9)
        axes = [lo + (hi - lo) * steps for lo, hi in zip(low, high, strict=True)]
        at = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, dim)
        curvature = _curvature(gmsh, entity, at.ravel())
    except Exception:  # noqa: BLE001 - Gmsh raises plain Exception
        return straight
    radius = 1 / max(float(np.percentile(curvature, 90)), 1e-300)
    return _Bend(min(radius, extent / 6) if dim == 1 else radius, extent)


def _curvature(gmsh: Any, entity: tuple[int, int], at: Any) -> Any:
    """Curvature at the parameters ``at`` of a side, in 1/m.

    A cone's has no limit at its tip. There it is held at :data:`CONE_TIP` times that of the
    widest part; the edge of a cut cone still asks for its own size.
    """
    import numpy as np

    curvature = np.abs(np.asarray(gmsh.model.getCurvature(*entity, at)))
    if len(curvature) and gmsh.model.getType(*entity) == "Cone":
        curvature = np.minimum(curvature, CONE_TIP * curvature.min())
    return curvature


def _asked(
    bends: Mapping[tuple[int, int], _Bend], around: int, largest: float
) -> dict[tuple[int, int], float]:
    """Size of the first pass at the sides that bend."""
    sizes = {side: 2 * math.pi * bend.radius / around for side, bend in bends.items()}
    return {side: size for side, size in sizes.items() if size < largest}


def _near_bends(
    gmsh: Any, bends: Mapping[tuple[int, int], _Bend], around: int, largest: float
) -> int:
    """Add a field that is small at the bends and grows away from them up to ``largest``."""
    asked = _asked(bends, around, largest)
    field = gmsh.model.mesh.field
    groups: dict[tuple[int, int], list[int]] = {}
    for (side, tag), size in asked.items():  # one field for each factor of 1.5 between sizes
        step = math.ceil(math.log(largest / size) / math.log(1.5))
        groups.setdefault((side, step), []).append(tag)
    parts = [field.add("MathEval")]
    field.setString(parts[0], "F", repr(largest))
    for (side, step), tags in groups.items():
        size = largest / 1.5**step
        sides = {1: "CurvesList", 2: "SurfacesList"}[side]
        on = field.add("Constant")  # the distance is to points on the side, which may be far apart
        field.setNumbers(on, sides, tags)
        field.setNumber(on, "VIn", size)
        field.setNumber(on, "VOut", largest)
        distance = field.add("Distance")
        field.setNumbers(distance, sides, tags)
        field.setNumber(distance, "Sampling", COARSE_SAMPLES)
        parts += [on, field.add("MathEval")]
        field.setString(parts[-1], "F", f"{size!r} + {COARSE_GROWTH} * F{distance}")
    least = field.add("Min")
    field.setNumbers(least, "FieldsList", parts)
    return int(least)


def _raised(count: Callable[[float], float], finest: float, largest: float, most: float) -> float:
    """Smallest size, from ``finest`` to ``largest``, with at most ``most`` estimated cells."""
    if count(finest) <= most:
        return finest
    low, high = math.log(finest), math.log(largest)
    for _ in range(40):
        middle = (low + high) / 2
        low, high = (middle, high) if count(math.exp(middle)) > most else (low, middle)
    return math.exp(high)


def _estimate(size: Any, thin: Any, volumes: Any, dim: int) -> float:
    """Cells of a mesh with the sizes at the corners of the coarse cells.

    A part thinner than a cell still has one layer of them: there the count follows its area
    (:data:`ONE_LAYER`), not its volume. ``thin`` is the thickness at each coarse cell.
    """
    import numpy as np

    volumes = volumes * np.maximum(1.0, ONE_LAYER[dim] * size.mean(axis=1) / thin)
    return float(CELLS_PER_VOLUME[dim] * (volumes * _mean_inverse(size)).sum())


def _mean_inverse(size: Any) -> Any:
    """Mean of ``1 / size ** dim`` over simplices, exact for a size linear between the corners.

    By the formula of Hermite and Genocchi it is ``dim!`` times the divided difference, at the
    sizes of the corners, of a function whose derivative of order ``dim`` is ``size ** -dim``:
    ``-log`` in 2D and ``log / 2`` in 3D. A quadrature misses most of it when one corner is
    much finer than the others.
    """
    import numpy as np

    count = size.shape[1]
    apart = np.sort(size, axis=1) * (1 + 1e-3 * np.arange(count))  # equal sizes divide by zero
    difference = np.log(apart) * {3: -1.0, 4: 0.5}[count]
    for order in range(1, count):
        difference = np.diff(difference, axis=1) / (apart[:, order:] - apart[:, :-order])
    return difference[:, 0] * math.factorial(count - 1)


def _thin_parts(gmsh: Any, coarse: _Coarse, entity: tuple[int, int], thickness: Any) -> None:
    """Lower the thickness at the nodes of the sides of a region to the one of the region."""
    import numpy as np

    dim = entity[0]
    facets, owner = [], []
    for _, tag in gmsh.model.getBoundary([entity], combined=True, oriented=False):
        found = coarse.cells(gmsh, dim - 1, abs(tag))
        facets.append(found)
        owner.append(np.full(len(found), abs(tag)))
    if not facets:
        return
    rows = np.concatenate(facets)
    found = _thickness(coarse.points[rows], np.concatenate(owner))
    np.minimum.at(thickness, rows, found[:, None])


def _thickness(corners: Any, owner: Any) -> Any:
    """Distance through a region behind each facet, where the two sides are nearly parallel.

    A ray leaves each facet along its normal both ways. The side with an odd number of
    crossings is the inner one, by vote of the facets of an entity: Gmsh does not orient the
    faces of a solid with holes reliably. On an entity of many facets
    (:data:`MAX_RAYS`), the ones left out take the value of the nearest one.

    Parameters
    ----------
    corners : numpy.ndarray
        Coordinates of the facets around the region, (facet, corner, 3).
    owner : numpy.ndarray
        Entity of each facet.

    Returns
    -------
    numpy.ndarray
        The thickness; infinite where the opposite side is not parallel (:data:`PARALLEL`).
    """
    import numpy as np

    count = len(corners)
    first = corners[:, 1] - corners[:, 0]
    normal = (
        np.stack([first[:, 1], -first[:, 0], np.zeros(count)], axis=1)
        if corners.shape[1] == 2
        else np.cross(first, corners[:, 2] - corners[:, 0])
    )
    normal = normal / np.maximum(np.linalg.norm(normal, axis=1), 1e-300)[:, None]
    entities = np.unique(owner)
    each = max(MIN_RAYS, MAX_RAYS // len(entities))
    chosen = np.concatenate([_spread(np.flatnonzero(owner == e), each) for e in entities])
    start = np.einsum("fcx,c->fx", corners, np.asarray(_WEIGHTS[corners.shape[1]]))
    tiny = 1e-9 * float(np.ptp(corners.reshape(-1, 3), axis=0).max())
    ahead, facing = np.full((len(chosen), 2), np.inf), np.zeros((len(chosen), 2))
    odd = np.zeros((len(chosen), 2), dtype=bool)
    step = max(1, _BLOCK // count)
    for i in range(0, len(chosen), step):
        rays, block = chosen[i : i + step], slice(i, i + step)
        distance = _crossings(corners, start[rays], normal[rays])
        rows = np.arange(len(rays))
        distance[rows, rays] = np.nan  # the facet it starts from
        for way, sign in enumerate((1.0, -1.0)):
            signed = np.where(sign * distance > tiny, sign * distance, np.inf)
            nearest = signed.argmin(axis=1)
            ahead[block, way] = signed[rows, nearest]
            facing[block, way] = np.abs(np.einsum("fx,fx->f", normal[rays], normal[nearest]))
            odd[block, way] = np.isfinite(signed).sum(axis=1) % 2 == 1
    inner = np.zeros(len(chosen), dtype=np.int64)
    for tag in entities:
        mine = owner[chosen] == tag
        inner[mine] = int(np.count_nonzero(odd[mine, 1]) > np.count_nonzero(odd[mine, 0]))
    rows = np.arange(len(chosen))
    measured = np.where(facing[rows, inner] >= PARALLEL, ahead[rows, inner], np.inf)
    thickness = np.empty(count)
    for tag in entities:
        mine, seen = owner == tag, owner[chosen] == tag
        near = _nearest(start[chosen][seen], start[mine])
        thickness[mine] = measured[seen][near]
    return thickness


def _spread(rows: Any, most: int) -> Any:
    """At most ``most`` of the rows, spread over them."""
    import numpy as np

    count = len(rows)
    return rows[np.unique(np.linspace(0, count - 1, min(count, most)).astype(np.int64))]


def _crossings(corners: Any, start: Any, direction: Any) -> Any:
    """Signed distance along each line to each facet it crosses; NaN where it does not."""
    import numpy as np

    one = corners[:, 1] - corners[:, 0]
    with np.errstate(divide="ignore", invalid="ignore"):
        if corners.shape[1] == 2:
            x, y = (corners[None, :, 0, k] - start[:, None, k] for k in (0, 1))
            u, v = direction[:, None, 0], direction[:, None, 1]
            scale = u * one[:, 1] - v * one[:, 0]
            distance = (x * one[:, 1] - y * one[:, 0]) / scale
            along = (x * v - y * u) / scale
            hit = (along >= 0) & (along <= 1)
        else:
            two = corners[:, 2] - corners[:, 0]
            normal = np.cross(one, two)
            scale = -direction @ normal.T
            # With m = start - corner: distance = m . n / scale; the other two are triple
            # products, written as matrix products of what depends on the ray or the facet.
            level = start @ normal.T - np.einsum("fx,fx->f", corners[:, 0], normal)
            distance = level / scale
            moment = np.cross(start, direction)

            def side(edge: Any) -> Any:
                return direction @ np.cross(edge, corners[:, 0]).T - moment @ edge.T

            u, v = -side(two) / scale, side(one) / scale
            hit = (u >= 0) & (v >= 0) & (u + v <= 1)
    return np.where(hit, distance, np.nan)


def _nearest(points: Any, targets: Any) -> Any:
    """Index of the nearest of ``points`` to each target."""
    import numpy as np

    step = max(1, _BLOCK // len(points))
    return np.concatenate(
        [
            _distances(targets[i : i + step], points).argmin(axis=1)
            for i in range(0, len(targets), step)
        ]
    )


def _distances(first: Any, second: Any) -> Any:
    import numpy as np

    return np.sqrt(sum((first[:, None, k] - second[None, :, k]) ** 2 for k in range(3)))


def _boundary(gmsh: Any, entities: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    """Every entity around some of ``entities``, those between two of them too."""
    found = gmsh.model.getBoundary(entities, combined=False, oriented=False)
    return sorted({(int(d), abs(int(t))) for d, t in found})


def _curved_and_small(
    gmsh: Any,
    coarse: _Coarse,
    entities: Sequence[tuple[int, int]],
    rule: LevelRule,
    largest: float,
    size: Any,
    coarsest: Any,
) -> None:
    """Lower the size at curved sides, at short edges and on narrow faces.

    ``coarsest`` gets the largest size with which Gmsh can still mesh a curved side.
    """
    import numpy as np

    dim = entities[0][0]
    sides = _boundary(gmsh, entities)
    edges = sides if dim == 2 else _boundary(gmsh, sides)
    length = {e: float(coarse.volumes(coarse.cells(gmsh, *e)).sum()) for e in edges}
    for entity in dict.fromkeys((*sides, *edges)):
        tags, _, at = gmsh.model.mesh.getNodes(*entity, True, True)
        if not len(tags) or _is_discrete(gmsh, entity):
            continue
        try:
            curvature = _curvature(gmsh, entity, at)
        except Exception:  # noqa: BLE001 - Gmsh raises plain Exception
            curvature = np.zeros(0)
        if len(curvature) != len(tags):
            curvature = np.zeros(len(tags))
        rows = coarse.row[np.asarray(tags).astype(np.int64)]
        circle = 2 * math.pi / np.maximum(curvature, 1e-300)
        np.minimum.at(coarsest, rows, circle / LEAST_AROUND)
        asked = circle / rule.around
        if entity[0] == 1:
            if length[entity] > NO_LENGTH * largest:
                asked = np.minimum(asked, length[entity] / rule.on_edge)
        else:  # twice the area over the perimeter: the width of a narrow face
            around = sum(length[e] for e in _boundary(gmsh, [entity]))
            area = float(coarse.volumes(coarse.cells(gmsh, *entity)).sum())
            if around > 0 and area > 0:
                asked = np.minimum(asked, 2 * area / around / rule.across)
        np.minimum.at(size, rows, asked)


def _graded(
    model: SimulationModel, points: Any, cells: Any, size: Any, growth: float, largest: float
) -> Any:
    """Lower each size to what the smaller ones around it allow.

    The size grows along the edges of the coarse cells, inside the body. The sizes at the
    images of the points by the periodic constraints count too, so that the two sides, which
    share one mesh, ask for the same.
    """
    import numpy as np

    found = _grown(points, cells, size, growth)
    small = found < largest
    if not model.constraints or not small.any():
        return found
    images = []
    for constraint in model.constraints:
        forward = np.asarray(constraint.transform.affine()).reshape(4, 4)
        for matrix in (forward, np.linalg.inv(forward)):
            images.append(points[small] @ matrix[:3, :3].T + matrix[:3, 3])
    place = np.concatenate(images)
    near = np.tile(found[small], len(images))
    step = max(1, _BLOCK // len(near))
    for i in range(0, len(points), step):
        reached = (_distances(points[i : i + step], place) * growth + near).min(axis=1)
        found[i : i + step] = np.minimum(found[i : i + step], reached)
    return found


def _grown(points: Any, cells: Any, size: Any, growth: float) -> Any:
    """Sizes that differ by at most ``growth`` times the length of each edge of the cells."""
    import numpy as np

    corners = range(cells.shape[1])
    pairs = np.concatenate([cells[:, [a, b]] for a in corners for b in corners if a < b])
    pairs = np.unique(np.sort(pairs, axis=1), axis=0)
    first, second = pairs.T
    step = growth * np.linalg.norm(points[first] - points[second], axis=1)
    found = size.copy()
    for _ in range(len(points)):  # one edge further each time
        before = found.copy()
        np.minimum.at(found, first, before[second] + step)
        np.minimum.at(found, second, before[first] + step)
        if np.array_equal(before, found):
            break
    return found
