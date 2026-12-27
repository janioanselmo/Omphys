"""Matching meshes on the two sides of a periodic constraint (ADR 0052, decision 7).

Gmsh's ``mesh.setPeriodic`` copies the mesh of each source entity onto the
target entity the constraint's map sends it to, so the nodes of the two sides
pair one to one and every constrained degree of freedom has a single master.
:func:`match_sides` calls it before ``generate``, once the named boundaries are
physical groups; the same code serves primitives, combined shapes, CAD files and
FreeCAD documents.

A side may have many faces: one per region it cuts, copies of a shape, pieces of
a union. Each target face is paired with the source face whose image has the
same corners and edges, the same centre and the same area. A face without one is
looked at closer:

- if the image of the other side does not cover it, the two sides are not
  congruent: the build stops and names the face;
- if it does, the two sides are only divided differently (an inclusion that touches
  one of them). Those faces are meshed on their own, and the solver interpolates
  between their nodes, as it does for a mesh file.

Gmsh is passed in by the caller (infrastructure rule: imported lazily there).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from omphys.application.ports.documents import Location
from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.domain.physics import Affine, PeriodicConstraint, Translation

LOOSE = 1e-4
"""Relative difference allowed in the centre and the size of paired entities.

Their corners are compared closely; these two only tell apart entities with the same corners,
and OpenCASCADE integrates curved ones with an error.
"""

SIZE_DIFFERENCE = 1e-3
"""Largest relative difference of the areas (2D: lengths) of two sides divided differently."""

OCC_PRECISION = 1e-7
"""Distance (m) under which OpenCASCADE takes two points as one, after a boolean too."""

_ENTITY = {1: "edge", 2: "face"}

Point = tuple[float, float, float]


# --------------------------------------------------------------------------- shared helpers


def moved(affine: Affine, point: Sequence[float]) -> Point:
    """Apply an affine map to a point."""
    x, y, z = (float(c) for c in point[:3])
    return (
        affine[0] * x + affine[1] * y + affine[2] * z + affine[3],
        affine[4] * x + affine[5] * y + affine[6] * z + affine[7],
        affine[8] * x + affine[9] * y + affine[10] * z + affine[11],
    )


def inverse(affine: Affine) -> Affine:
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


def group(gmsh: Any, dim: int, name: str) -> list[tuple[int, int]]:
    """Entities of the physical group of a region, a boundary or a restricted interface."""
    for d, tag in gmsh.model.getPhysicalGroups(dim):
        if gmsh.model.getPhysicalName(d, tag) == name:
            return [(dim, int(t)) for t in gmsh.model.getEntitiesForPhysicalGroup(dim, tag)]
    return []


def grid(gmsh: Any, dim: int, tag: int) -> list[Point]:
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
    return [as_point(gmsh.model.getValue(dim, tag, p)) for p in parameters]


def as_point(values: Sequence[float]) -> Point:
    """Return the first three values as a point."""
    return (float(values[0]), float(values[1]), float(values[2]))


def with_points[T](gmsh: Any, points: Sequence[Point], use: Callable[[int], T]) -> list[T]:
    """Call ``use`` with an OpenCASCADE point at each place; the model never sees the points."""
    occ = gmsh.model.occ
    found = []
    for point in points:
        tag = int(occ.addPoint(*point))
        found.append(use(tag))
        occ.remove([(0, tag)])
    return found


# --------------------------------------------------------------------------- pairing


@dataclass(frozen=True, slots=True)
class _Entity:
    """An edge or a face of a side, with what tells it from the others."""

    dim: int
    tag: int
    size: float
    """Length (m) or area (m^2)."""
    centre: Point
    corners: tuple[Point, ...]
    edges: tuple[_Entity, ...] = ()
    """The edges around a face."""

    @classmethod
    def of(cls, gmsh: Any, dim: int, tag: int) -> _Entity:
        occ = gmsh.model.occ
        around = gmsh.model.getBoundary([(dim, tag)], combined=False, oriented=False)
        ends = around if dim == 1 else gmsh.model.getBoundary(around, False, False)
        points = sorted({int(t) for _, t in ends})
        return cls(
            dim,
            tag,
            float(occ.getMass(dim, tag)),
            as_point(occ.getCenterOfMass(dim, tag)),
            tuple(as_point(gmsh.model.getValue(0, t, [])) for t in points),
            tuple(cls.of(gmsh, 1, t) for t in sorted({int(t) for _, t in around}))
            if dim == 2
            else (),
        )

    def is_image(self, source: _Entity, affine: Affine, tol: float) -> bool:
        """Whether the map sends ``source`` onto this entity, corner by corner."""
        if len(self.corners) != len(source.corners) or len(self.edges) != len(source.edges):
            return False
        slack = tol + LOOSE * self.size ** (1 / self.dim)
        if math.dist(moved(affine, source.centre), self.centre) > slack:
            return False
        if abs(self.size - source.size) > LOOSE * self.size + tol * self.size ** (
            1 - 1 / self.dim
        ):
            return False
        images = [moved(affine, corner) for corner in source.corners]
        if any(min(math.dist(c, i) for i in images) > tol for c in self.corners):
            return False
        return len(self.edge_pairs(source, affine, tol)) == len(self.edges)

    def edge_pairs(self, source: _Entity, affine: Affine, tol: float) -> dict[int, int]:
        """Source edge of each edge around this face."""
        pairs: dict[int, int] = {}
        for edge in self.edges:
            for other in source.edges:
                if other.tag not in pairs.values() and edge.is_image(other, affine, tol):
                    pairs[edge.tag] = other.tag
                    break
        return pairs


class _Copies:
    """Which entity's mesh each one copies; none may end up copying itself."""

    def __init__(self) -> None:
        """Start with no copy."""
        self.of: dict[tuple[int, int], int] = {}

    def add(self, dim: int, target: int, source: int, edges: Mapping[int, int]) -> bool:
        """Record that ``target`` copies ``source``, edges too; refuse what Gmsh cannot take.

        An entity copies one other only (two physics may have different constraints on it), and
        Gmsh leaves a closed chain without a mesh.
        """
        if self.of.get((dim, target), source) != source:
            return False
        trial = {**self.of, (dim, target): source}
        if dim > 1:
            trial.update({(1, t): s for t, s in edges.items() if t != s})
        for d, start in trial:
            here, seen = start, {start}
            while (d, here) in trial:
                here = trial[d, here]
                if here in seen:
                    return False
                seen.add(here)
        self.of = trial
        return True


def match_sides(gmsh: Any, model: SimulationModel) -> dict[str, Any]:
    """Make the meshes of the source and target sides of every constraint match.

    Parameters
    ----------
    gmsh : module
        The Gmsh module, with the geometry synchronised and the boundaries as named
        physical groups; the mesh not generated yet.
    model : SimulationModel
        Its ``constraints`` name the sides.

    Returns
    -------
    dict
        ``{"periodic": {constraint: {"faces": n, "matching": m}}}``, the faces (2D:
        edges) of the target and those that copy the mesh of the source; empty without
        constraints and in 1D, where a side is a point.

    Raises
    ------
    SimulationError
        If the map does not send one side onto the other; the message names a face without
        a counterpart and gives the largest gap.
    """
    dim = model.geometry.space.dimension - 1
    if not model.constraints or dim < 1:
        return {}
    box = gmsh.model.getBoundingBox(-1, -1)
    diagonal = math.dist(box[:3], box[3:])
    tol = 1e-6 * diagonal + min(OCC_PRECISION, 1e-4 * diagonal)
    copies = _Copies()
    report: dict[str, Any] = {}
    for constraint in model.constraints:
        affine = constraint.transform.affine()
        sources = _side(gmsh, dim, constraint.source)
        targets = _side(gmsh, dim, constraint.target)
        pairs = _pairs(affine, sources, targets, tol)
        _refuse_uncovered(gmsh, constraint, sources, targets, pairs, tol)
        kept: dict[int, int] = {}
        by_tag = {entity.tag: entity for entity, _ in (*sources, *targets)}
        for target, source in pairs.items():
            edges = by_tag[target].edge_pairs(by_tag[source], affine, tol)
            back = {s: t for t, s in edges.items()}
            relative = 2 * tol / diagonal
            if copies.of.get((dim, source)) == target:
                pass  # another constraint has the inverse map: the source is the copy already
            elif copies.add(dim, target, source, edges):
                _set_periodic(gmsh, dim, target, source, affine, relative)
            elif copies.add(dim, source, target, back):  # which one is the copy is indifferent
                _set_periodic(gmsh, dim, source, target, inverse(affine), relative)
            else:
                continue
            kept[target] = source
        report[str(constraint.name)] = {f"{_ENTITY[dim]}s": len(targets), "matching": len(kept)}
    return {"periodic": report}


def _side(gmsh: Any, dim: int, names: Iterable[Any]) -> list[tuple[_Entity, str]]:
    """Entities of the boundaries of a side, each with the name of its boundary."""
    return [
        (_Entity.of(gmsh, dim, tag), str(name))
        for name in names
        for _, tag in group(gmsh, dim, str(name))
    ]


def _pairs(
    affine: Affine,
    sources: Sequence[tuple[_Entity, str]],
    targets: Sequence[tuple[_Entity, str]],
    tol: float,
) -> dict[int, int]:
    """Source entity of each target entity that is the image of one."""
    free = [entity for entity, _ in sources]
    pairs: dict[int, int] = {}
    for target, _ in targets:
        source = next((s for s in free if target.is_image(s, affine, tol)), None)
        if source is not None:
            pairs[target.tag] = source.tag
            free.remove(source)
    return pairs


def _set_periodic(
    gmsh: Any, dim: int, target: int, source: int, affine: Affine, relative: float
) -> None:
    """Call Gmsh with a tolerance (``relative`` to the diagonal) for what booleans leave.

    Its own, 1e-8 of the diagonal, is below the precision of OpenCASCADE in a small part.
    """
    before = gmsh.option.getNumber("Geometry.Tolerance")
    gmsh.option.setNumber("Geometry.Tolerance", max(before, relative))
    try:
        gmsh.model.mesh.setPeriodic(dim, [target], [source], list(affine))
    finally:
        gmsh.option.setNumber("Geometry.Tolerance", before)


def _refuse_uncovered(
    gmsh: Any,
    constraint: PeriodicConstraint,
    sources: Sequence[tuple[_Entity, str]],
    targets: Sequence[tuple[_Entity, str]],
    pairs: Mapping[int, int],
    tol: float,
) -> None:
    """Raise if part of a side has nothing at its image on the other one.

    The entities without a pair are measured, at points spread over them, from every
    entity of the other side.

    Raises
    ------
    SimulationError
        Naming the entity with the largest gap.
    """
    forward = constraint.transform.affine()
    backward = inverse(forward)
    paired = set(pairs.values())
    worst, blamed, other = 0.0, None, ""
    lonely = [
        (entity, name, backward, sources, constraint.source)
        for entity, name in targets
        if entity.tag not in pairs
    ] + [
        (entity, name, forward, targets, constraint.target)
        for entity, name in sources
        if entity.tag not in paired
    ]
    for entity, name, affine, opposite, names in lonely:
        gap = _gap(gmsh, entity, affine, [e.tag for e, _ in opposite])
        if gap > worst:
            worst, blamed, other = gap, (entity, name), _listing(names)
    kind = _ENTITY[lonely[0][0].dim] if lonely else ""
    where: Location = ("constraints", str(constraint.name))
    what = "translation" if isinstance(constraint.transform, Translation) else "rotation"
    opening = (
        f"constraint {constraint.name}: the {what} does not map {_listing(constraint.source)} "
        f"onto {_listing(constraint.target)}"
    )
    if blamed is not None and worst > tol:
        entity, name = blamed
        at = ", ".join(f"{c:.6g}" for c in entity.centre)
        msg = (
            f"{opening}; largest gap {worst:.6g} m: {kind} #{entity.tag} of {name}, centred at "
            f"({at}) m, has no counterpart on {other}"
        )
        raise SimulationError(msg, where)
    here, there = (sum(entity.size for entity, _ in side) for side in (sources, targets))
    if lonely and abs(here - there) > SIZE_DIFFERENCE * max(here, there):
        unit = "m" if kind == "edge" else "m^2"
        msg = (
            f"{opening}: they measure {here:.6g} {unit} and {there:.6g} {unit}, so part of "
            "one has no counterpart on the other"
        )
        raise SimulationError(msg, where)


def _gap(gmsh: Any, entity: _Entity, affine: Affine, opposite: Sequence[int]) -> float:
    """Largest distance from the image of an entity to the entities of the other side."""
    points = grid(gmsh, entity.dim, entity.tag)
    points += [p for edge in entity.edges if edge.size for p in grid(gmsh, 1, edge.tag)]
    occ = gmsh.model.occ
    return max(
        with_points(
            gmsh,
            [moved(affine, point) for point in points],
            lambda p: min(float(occ.getDistance(0, p, entity.dim, tag)[0]) for tag in opposite),
        ),
        default=0.0,
    )


def _listing(names: Iterable[Any]) -> str:
    return ", ".join(str(name) for name in names)
