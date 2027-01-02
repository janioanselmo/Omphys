"""Which outer faces of a CSG geometry each boundary takes (ADR 0046).

A boundary lists sides of shapes (``cube.zmax``). OpenCASCADE merges the aligned faces of a
union into one, so a face of the result may lie on a side entirely, in part, or on several
of them. Each face (2D: edge; 1D: point) is compared with each listed side by points: points
of the face tested against the side, and points of the side tested against the face, which
finds a side much smaller than the face. The boundary takes a face that one of its sides
covers. A face covered only in part is never ignored: it is reported in
:attr:`Sides.unclear`, for the caller to split it or refuse it.

:func:`list_sides` asks the same of every side of every shape, for the preview: which sides
hold each face, named or not (ADR 0066).

Gmsh is used through the module passed in.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from omphys.application.ports.preview import FaceSides

Point = Sequence[float]
Reference = tuple[str, str]
"""A shape's name and one of its sides."""

EDGE_LOOSENESS = 100.0
"""Points on the rim of a face may be this many tolerances off a side."""
_EXACT_CURVES = ("Line", "Circle", "Ellipse")
"""Curves of a rim worth checking: every side ends at one of these. OpenCASCADE approximates
the other curves, where two curved faces meet: they may be 1e-2 m off a 1 m sphere."""
OVERLAP_SLACK = 2e-7
"""Slack of a partial overlap, in m: just above OpenCASCADE's fixed precision, so that a
curve that only touches a face is not taken for one that lies on it."""
OVERLAP_TOLERANCE = 1e-4
"""The same relative to the size of the face, for small ones."""
SMALL_SIZE = 0.05
"""Most that a point may be off a side, relative to the size of the face compared with it."""
PRECISION = 2e-7
"""Least that a point may be off a side, in m: OpenCASCADE takes points 1e-7 m outside a face
as inside it, whatever the size of the face."""
_FLAT = ("Line", "Plane")
_CURVED = ("Circle", "Ellipse", "Cylinder", "Sphere", "Cone", "Torus")
"""Gmsh's names of curves and surfaces; the others may be either."""
STEP = 0.01
"""Distance between the points of a cluster, relative to the face or side. A cluster lies on
a surface only if all its points do, so faces that cross or touch it are not taken."""


class SideShape(Protocol):
    """What this module needs of a shape."""

    def on_side(self, side: str, point: Sequence[float], tol: float) -> bool:
        """Whether a point lies on a side."""
        ...

    def side_point(self, side: str, u: float, v: float) -> tuple[float, float, float]:
        """Point of a side at the fractions ``u`` and ``v`` of its extent."""
        ...

    def is_flat(self, side: str) -> bool | None:
        """Whether a side is a straight line or a plane; ``None`` when Gmsh may take it for one."""
        ...

    def side_box(self, side: str) -> tuple[list[float], list[float]]:
        """Lowest and highest corner of a box that contains a side."""
        ...


def _fractions(count: int) -> list[float]:
    """Return ``count`` fractions of [0, 1], evenly spread but on no round value."""
    return [(k + 0.4367) / count for k in range(count)]


class _Side:
    """A listed side with clusters of points spread over it and a box that contains it."""

    def __init__(self, shape: SideShape, side: str, dim: int) -> None:
        self.shape, self.side = shape, side
        self.flat = shape.is_flat(side)
        self.clusters: list[list[Point]] = []
        count = {0: 1, 1: 100, 2: 9}[dim]
        for u in _fractions(count):
            for v in _fractions(count) if dim == 2 else [0.0]:
                cluster: list[Point] = [
                    shape.side_point(side, u, v),
                    shape.side_point(side, u + STEP, v),
                ]
                if dim == 2:
                    cluster.append(shape.side_point(side, u, v + STEP))
                self.clusters.append(cluster)
        self.low, self.high = shape.side_box(side)

    def on(self, point: Point, tol: float) -> bool:
        """Whether a point lies on the side."""
        return self.shape.on_side(self.side, point, tol)

    def meets(self, entity: _Entity, tol: float) -> bool:
        """Whether the kinds of surface can coincide and the boxes share enough extent."""
        if self.flat is not None and entity.kind in (_CURVED if self.flat else _FLAT):
            return False
        boxes = zip(self.low, self.high, entity.low, entity.high, strict=True)
        shared = [min(b, d) - max(a, c) for a, b, c, d in boxes]
        long = [x > tol for x in shared]
        return bool(min(shared) >= -tol and sum(long) >= entity.dim)


@dataclass(slots=True)
class _Entity:
    """A face, edge or point of the result, with points on it."""

    dim: int
    tag: int
    low: list[float]
    high: list[float]
    clusters: list[list[list[float]]]
    rim: list[list[float]]
    size: float
    kind: str = ""

    @property
    def points(self) -> list[list[float]]:
        """First point of each cluster."""
        return [cluster[0] for cluster in self.clusters]


@dataclass(slots=True)
class Sides:
    """The faces each boundary takes.

    Parameters
    ----------
    chosen : dict
        Outer faces of each boundary, in ascending order.
    inner : dict
        How many faces between two regions lie on the sides of each boundary.
    missing : list of (str, Reference)
        Boundary and side with no face at all, outer or between two regions.
    shared : list of (int, str, str)
        Faces covered by the sides of two boundaries.
    unclear : list of (int, str, Reference)
        Outer faces that no single side of a boundary covers, or that another boundary
        covers in part: the face, the boundary and the side that covers part of it.
    joint : bool
        Whether every face in ``unclear`` is covered by the sides of one boundary together;
        these faces are in ``chosen`` too.
    """

    chosen: dict[str, list[int]] = field(default_factory=dict)
    inner: dict[str, int] = field(default_factory=dict)
    missing: list[tuple[str, Reference]] = field(default_factory=list)
    shared: list[tuple[int, str, str]] = field(default_factory=list)
    unclear: list[tuple[int, str, Reference]] = field(default_factory=list)
    joint: bool = True


def _closeness(entity: _Entity, tol: float) -> float:
    """Return the distance, in m, within which the points of this entity lie on a side.

    That of the model, ``tol``, is at least 1e-6 m: as long as the side of a hole of 1 um,
    whose four sides then all lay on each other.
    """
    return min(tol, max(PRECISION, SMALL_SIZE * entity.size))


def find_sides(
    gmsh: Any,
    dim: int,
    owner: Mapping[int, str],
    shapes: Mapping[str, SideShape],
    boundaries: Mapping[str, Sequence[Reference]],
    tol: float,
) -> Sides:
    """Compare every face of the current model with every listed side.

    Parameters
    ----------
    gmsh : module
        Gmsh, with the regions built and synchronised.
    dim : int
        Dimension of the regions; faces have one less.
    owner : mapping
        Region of each entity of dimension ``dim``.
    shapes, boundaries : mapping
        The shapes, and the sides each boundary lists.
    tol : float
        Distance, in m, within which a point lies on a side; less for a small face
        (:func:`_closeness`).
    """
    found = Sides(chosen={name: [] for name in boundaries}, inner=dict.fromkeys(boundaries, 0))
    sides = {
        reference: _Side(shapes[reference[0]], reference[1], dim - 1)
        for references in boundaries.values()
        for reference in references
    }
    seen: set[tuple[str, Reference]] = set()
    for _, tag in gmsh.model.getEntities(dim - 1):
        above = [owner[int(t)] for t in gmsh.model.getAdjacencies(dim - 1, tag)[0]]
        if len(above) > 1 and len(set(above)) == 1:
            continue  # a seam between two pieces of one region
        entity = _entity(gmsh, dim - 1, int(tag))
        near = _closeness(entity, tol)
        covering: dict[str, list[Reference]] = {}
        touching: dict[str, list[Reference]] = {}
        for name, references in boundaries.items():
            for reference in references:
                side = sides[reference]
                if not side.meets(entity, near):
                    continue
                if _covers(entity, [side], near):
                    covering.setdefault(name, []).append(reference)
                elif _overlaps(gmsh, entity, side):
                    touching.setdefault(name, []).append(reference)
        seen.update(
            (n, r) for part in (covering, touching) for n, refs in part.items() for r in refs
        )
        if len(above) > 1:
            for name in {**covering, **touching}:
                found.inner[name] += 1
            continue
        first = next(iter(covering), None)
        for name in list(covering)[1:]:
            found.shared.append((entity.tag, str(first), name))
        unclear = {name: refs for name, refs in touching.items() if name not in covering}
        if first is not None:
            found.chosen[first].append(entity.tag)
        if not unclear:
            continue
        found.unclear.extend((entity.tag, name, refs[0]) for name, refs in unclear.items())
        [name, *others] = unclear
        together = [sides[reference] for reference in unclear[name]]
        if first is None and not others and _covers(entity, together, near):
            found.chosen[name].append(entity.tag)
        else:
            found.joint = False
    found.missing = [
        (name, reference)
        for name, references in boundaries.items()
        for reference in references
        if (name, reference) not in seen
    ]
    return found


def list_sides(
    gmsh: Any,
    dim: int,
    owner: Mapping[int, str],
    shapes: Mapping[str, SideShape],
    sides: Mapping[str, Sequence[str]],
    tol: float,
) -> tuple[FaceSides, ...]:
    """Say which sides of the shapes hold each face of the current model.

    Parameters
    ----------
    gmsh, dim, owner, shapes, tol
        As in :func:`find_sides`; the regions of ``owner`` come in the order to list them.
    sides : mapping
        The names of the sides of each shape.

    Returns
    -------
    tuple of FaceSides
        Every outer face and every face between two regions, by entity.
    """
    every = [
        (f"{name}.{side}", _Side(shapes[name], side, dim - 1))
        for name, names in sides.items()
        for side in names
    ]
    order = list(dict.fromkeys(owner.values()))
    listed = []
    for _, tag in gmsh.model.getEntities(dim - 1):
        above = [owner[int(t)] for t in gmsh.model.getAdjacencies(dim - 1, tag)[0]]
        regions = tuple(sorted(set(above), key=order.index))
        if len(above) > 1 and len(regions) == 1:
            continue  # a seam between two pieces of one region
        entity = _entity(gmsh, dim - 1, int(tag))
        close = _closeness(entity, tol)
        near = [(name, side) for name, side in every if side.meets(entity, close)]
        whole = [(name, side) for name, side in near if _covers(entity, [side], close)]
        part = [
            (name, side)
            for name, side in near
            if (name, side) not in whole and _overlaps(gmsh, entity, side)
        ]
        listed.append(
            FaceSides(
                entity=entity.tag,
                sides=tuple(name for name, _ in whole),
                regions=regions,
                size=float(gmsh.model.occ.getMass(dim - 1, tag)) if dim > 1 else 1.0,
                partial=tuple(name for name, _ in part),
                joint=not whole and _covers(entity, [side for _, side in part], close),
            )
        )
    return tuple(listed)


def _covers(entity: _Entity, sides: Sequence[_Side], tol: float) -> bool:
    """Whether every point of an entity lies on one of some sides."""

    def on(point: Point, slack: float) -> bool:
        return any(side.on(point, slack) for side in sides)

    return all(on(p, tol) for p in entity.points) and all(
        on(p, EDGE_LOOSENESS * tol) for p in entity.rim
    )


def _overlaps(gmsh: Any, entity: _Entity, side: _Side) -> bool:
    """Whether an entity and a side share more than isolated points and lines."""
    if entity.dim == 0:
        return False  # a point is covered or it is not
    slack = min(OVERLAP_SLACK, OVERLAP_TOLERANCE * entity.size)
    return any(all(side.on(p, slack) for p in cluster) for cluster in entity.clusters) or any(
        all(_contains(gmsh, entity, p, slack) for p in cluster) for cluster in side.clusters
    )


def _contains(gmsh: Any, entity: _Entity, point: Point, tol: float) -> bool:
    """Whether a point lies on an entity of the model, trimming included."""
    if any(
        not low - tol <= x <= high + tol
        for x, low, high in zip(point, entity.low, entity.high, strict=True)
    ):
        return False
    model, dim, tag = gmsh.model, entity.dim, entity.tag
    uv = [float(v) for v in model.getParametrization(dim, tag, list(point))]
    if math.dist(point, model.getValue(dim, tag, uv)) > tol:
        return False
    if dim == 1:
        low, high = model.getParametrizationBounds(1, tag)
        return bool(low[0] <= uv[0] <= high[0])
    return bool(model.isInside(dim, tag, uv, parametric=True))


def _entity(gmsh: Any, dim: int, tag: int) -> _Entity:
    """Return an entity with its box and points spread over it."""
    model = gmsh.model
    if dim == 0:
        point = [float(v) for v in model.getValue(0, tag, [])]
        return _Entity(0, tag, point, point, [[point]], [], 0.0)
    box = [float(v) for v in model.getBoundingBox(dim, tag)]
    low, high = (list(map(float, ends)) for ends in model.getParametrizationBounds(dim, tag))
    size = math.dist(box[:3], box[3:])
    kind = str(model.getType(dim, tag))

    def values(uv: Sequence[Sequence[float]], of: tuple[int, int] = (dim, tag)) -> Any:
        flat = [float(v) for v in model.getValue(*of, [x for pair in uv for x in pair])]
        return [flat[k : k + 3] for k in range(0, len(flat), 3)]

    if dim == 1:
        span = high[0] - low[0]
        starts = [low[0] + f * span for f in _fractions(100)]
        points = values([[x] for u in starts for x in (u, u + STEP * span)])
        clusters = [points[k : k + 2] for k in range(0, len(points), 2)]
        return _Entity(1, tag, box[:3], box[3:], clusters, values([low, high]), size, kind)
    spans = [b - a for a, b in zip(low, high, strict=True)]
    inside: list[list[float]] = []
    for count in (9, 40):
        for fu in _fractions(count):
            for fv in _fractions(count):
                u, v = low[0] + fu * spans[0], low[1] + fv * spans[1]
                cluster = [[u, v], [u + STEP * spans[0], v], [u, v + STEP * spans[1]]]
                if model.isInside(2, tag, [u, v], parametric=True):
                    inside += cluster
        if len(inside) >= 9:
            break
    points = values(inside) if inside else []
    clusters = [points[k : k + 3] for k in range(0, len(points), 3)]
    if not clusters:
        centre = [float(v) for v in model.occ.getCenterOfMass(2, tag)]
        clusters = [[centre]]
    rim = []
    for d, curve in model.getBoundary([(2, tag)], combined=False, oriented=False):
        if model.getType(d, curve) not in _EXACT_CURVES:
            continue
        start, end = (float(ends[0]) for ends in model.getParametrizationBounds(d, curve))
        rim += values([[start + k / 8 * (end - start)] for k in range(9)], (d, curve))
    return _Entity(2, tag, box[:3], box[3:], clusters, rim, size, kind)
