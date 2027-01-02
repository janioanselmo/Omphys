"""``GeometryMesher`` adapter for STL surface meshes, through Gmsh (ADR 0014, notes).

An STL file is a triangulated surface without units. ``geometry.source.cad``
names it (recognised by the ``.stl`` suffix) or a list of them, ``unit`` is
required, and each closed shell becomes a solid of the model::

    geometry:
      space: 3d
      regions: [plate, insulation]
      boundaries: [heated, cooled]
      source:
        cad: [plate.stl, foam.stl]     # one STL file or several; relative to the model
        unit: mm                       # required: STL carries no unit
        feature_angle: 40 deg          # optional: facets meeting at a sharper angle split faces
        regions:                       # optional; by default a region takes the solids
          plate: Plate                 #   named like it (ASCII "solid <name>", else the file stem)
          insulation: {box: [[0 m, 0 m, 1 mm], [10 mm, 10 mm, 3 mm]]}
        boundaries:                    # faces have no names: select them by position
          heated: {plane: {z: 0 m}}
          cooled: {box: [[0 m, 0 m, 3 mm], [10 mm, 10 mm, 3 mm]]}

The facets are read here (ASCII or binary), their vertices merged, and every
solid checked: closed (each edge shared by two of its facets), consistently
orientable, not crossing itself, and not inside or across another solid
(checked where an edge passes through a facet, or a vertex lies inside
another closed surface). Solids touch only through
identical facets, which then become the faces between them. Gmsh then groups
the facets into faces by ``feature_angle`` (``classifySurfaces``), builds a
parametrisation of each (``createGeometry``), makes a volume of each closed
shell and meshes it: the surface nodes lie on the facets, so a curved part
stays faceted. ``mesh.max_size`` applies as for CAD files. Gmsh, dolfinx and mpi4py
are imported inside the functions.
"""

from __future__ import annotations

import hashlib
import math
import struct
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

from omphys.application.dto.convert import constant_angle
from omphys.application.dto.schema import ExpressionDoc, OneOrList, QuantityText
from omphys.application.dto.selectors import (
    BoxSelector,
    LineSelector,
    PlaneSelector,
    check_selector,
    check_selectors,
)
from omphys.application.ports.documents import Location
from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.domain.shared import DomainError
from omphys.infrastructure.engine import engine_missing
from omphys.infrastructure.gmsh.cad import (
    CadEntity,
    Selector,
    _select,
    describe,
    refuse_unmatched,
    selectors_by_name,
)
from omphys.infrastructure.gmsh.common import (
    GEOMETRIC_ORDER,
    GmshPlan,
    MissingFileError,
    apply_mesh_settings,
    check_mesh_settings,
    mesh_plan,
    model_tags,
    outer_boundary_names,
    tag_interfaces,
)
from omphys.infrastructure.gmsh.locations import (
    SOURCE,
    check_declared,
    in_source,
    located,
    malformed,
    meters,
)
from omphys.infrastructure.gmsh.session import start_gmsh

STL_SUFFIX = ".stl"

DEFAULT_FEATURE_ANGLE = 40.0
"""Default angle, in degrees, between facets above which they belong to different faces."""

Point = tuple[float, float, float]
Facet = tuple[int, int, int]


def is_stl(cad: Any) -> bool:
    """Whether ``geometry.source.cad`` names STL files (a ``.stl`` path or a list of them)."""
    names = [cad] if isinstance(cad, str) else cad
    return (
        isinstance(names, list)
        and bool(names)
        and all(isinstance(n, str) and Path(n).suffix.lower() == STL_SUFFIX for n in names)
    )


def _as_list(value: Any) -> Any:
    return [value] if isinstance(value, str) else value


class StlSource(BaseModel):
    """Closed surfaces in STL files as the geometry."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    cad: Annotated[list[str], BeforeValidator(_as_list), OneOrList, Field(min_length=1)]
    unit: str | None = None
    feature_angle: QuantityText | ExpressionDoc = f"{DEFAULT_FEATURE_ANGLE:g} deg"
    regions: dict[str, BoxSelector | str | list[str]] = Field(default_factory=dict)
    boundaries: dict[str, Selector] = Field(default_factory=dict)
    interfaces: dict[str, Selector] = Field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class StlFiles:
    """A checked STL source: the files, the scale to metres and the feature angle (rad)."""

    spec: StlSource
    paths: tuple[Path, ...]
    scale: float
    feature_angle: float


def _angle(value: QuantityText | ExpressionDoc) -> float:
    """Feature angle in radians: with its unit, or calculated, in radians."""
    try:
        angle = constant_angle(value)
        degrees = angle.to("deg")
    except DomainError as error:
        msg = f"geometry.source.feature_angle: {error}"
        raise SimulationError(msg, (*SOURCE, "feature_angle")) from error
    if not 0 < degrees < 180:
        msg = f"geometry.source.feature_angle must lie between 0 and 180 deg, not {degrees:g}"
        raise SimulationError(msg, (*SOURCE, "feature_angle"))
    return angle.si_value


def parse_stl_source(
    model: SimulationModel, source: Mapping[str, Any], base_dir: Path
) -> StlFiles:
    """Check an STL ``geometry.source`` against the model, without reading the files.

    Raises
    ------
    SimulationError
        If the source is malformed, the space is not 3d, ``unit`` is missing,
        a file is missing, a selector does not fit 3D or a name is not declared.
    """
    try:
        spec = StlSource.model_validate(source)
    except ValidationError as error:
        raise malformed(error, source) from error
    space = model.geometry.space
    if space is not Space.SOLID:
        msg = f"STL geometry needs space 3d, not {space.value} (STL files hold closed surfaces)"
        raise SimulationError(msg, ("geometry", "space"))
    if spec.unit is None:
        msg = "geometry.source.unit is required for STL files, which carry no unit (e.g. mm)"
        raise SimulationError(msg, (*SOURCE, "unit"))
    scale = meters(f"1 {spec.unit}", (*SOURCE, "unit"))
    for what, declared, given in (
        ("regions", model.geometry.region_names, spec.regions),
        ("boundaries", outer_boundary_names(model), spec.boundaries),
        ("interfaces", model.geometry.interface_names, spec.interfaces),
    ):
        check_declared(what, declared, given)
    for what, selectors in (
        ("regions", spec.regions),
        ("boundaries", spec.boundaries),
        ("interfaces", spec.interfaces),
    ):
        for name, selector in selectors.items():
            check_selector(selector, space, (*SOURCE, what, name))
    angle = _angle(spec.feature_angle)
    paths = []
    for index, name in enumerate(spec.cad):
        path = Path(name)
        if not path.is_absolute():
            path = base_dir / path
        if not path.is_file():
            msg = f"geometry.source.cad: file not found: {path}"
            raise MissingFileError(msg, in_source(source, "cad", index))
        paths.append(path)
    return StlFiles(spec, tuple(paths), scale, angle)


def _check_places(model: SimulationModel, spec: StlSource) -> None:
    """Raise unless the selectors have lengths and no two of them take the same."""
    blocks = selectors_by_name(model, spec.regions, spec.boundaries, spec.interfaces)
    check_selectors(blocks, model.geometry.space)


def _refuse_face_names(model: SimulationModel, spec: StlSource) -> None:
    """Raise if a boundary or an interface is taken by name, also by its own.

    Raises
    ------
    SimulationError
        The faces of an STL file have no names.
    """
    blocks = selectors_by_name(model, {}, spec.boundaries, spec.interfaces)
    for what, singular in (("boundaries", "boundary"), ("interfaces", "interface")):
        for name, selector in blocks[what].items():
            if isinstance(selector, str | list):
                msg = (
                    f"{singular} {name}: no STL face matches {describe(selector)!r} "
                    "(STL faces have no names: select them with plane or box)"
                )
                raise SimulationError(msg, (*SOURCE, what, name))


# --- Reading -----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StlSolid:
    """The facets of one ``solid`` block of an STL file, in the file's unit.

    Parameters
    ----------
    name : str
        Name after ``solid`` in an ASCII file; the file stem if there is none
        (and always for binary files).
    facets : tuple
        Three vertices per facet.
    """

    name: str
    facets: tuple[tuple[Point, Point, Point], ...]


def _is_binary(data: bytes) -> bool:
    if len(data) < 84:
        return False
    count: int = struct.unpack_from("<I", data, 80)[0]
    return 84 + 50 * count == len(data)


def read_stl(path: Path) -> list[StlSolid]:
    """Read the solids of an ASCII or binary STL file.

    Raises
    ------
    SimulationError
        If the file cannot be read, is malformed or has no facet.
    """
    try:
        data = path.read_bytes()
    except OSError as error:
        msg = f"cannot read {path.name}: {error}"
        raise SimulationError(msg) from error
    solids = _read_binary(data, path.stem) if _is_binary(data) else _read_ascii(data, path)
    solids = [s for s in solids if s.facets]
    if not solids:
        msg = f"{path.name} has no facet"
        raise SimulationError(msg)
    return solids


def _read_binary(data: bytes, stem: str) -> list[StlSolid]:
    (count,) = struct.unpack_from("<I", data, 80)
    facets = []
    for k in range(count):
        v = struct.unpack_from("<12f", data, 84 + 50 * k)
        facets.append(((v[3], v[4], v[5]), (v[6], v[7], v[8]), (v[9], v[10], v[11])))
    return [StlSolid(stem, tuple(facets))]


def _read_ascii(data: bytes, path: Path) -> list[StlSolid]:
    text = data.decode("ascii", errors="replace")
    solids: list[StlSolid] = []
    name: str | None = None
    facets: list[tuple[Point, Point, Point]] = []
    vertices: list[Point] = []
    lineno = 0

    def malformed(why: str) -> SimulationError:
        return SimulationError(f"{path.name}, line {lineno}: {why}")

    for lineno, line in enumerate(text.splitlines(), start=1):  # noqa: B007
        words = line.split()
        if not words:
            continue
        keyword = words[0].lower()
        if keyword == "solid":
            if name is not None:
                raise malformed("'solid' inside another solid (missing 'endsolid')")
            name = line.strip()[5:].strip() or path.stem
            facets = []
        elif keyword == "endsolid":
            if name is None:
                raise malformed("'endsolid' without 'solid'")
            solids.append(StlSolid(name, tuple(facets)))
            name = None
        elif keyword == "vertex":
            if name is None:
                raise malformed("'vertex' outside a solid")
            try:
                x, y, z = (float(w) for w in words[1:4])
            except ValueError as error:
                raise malformed(f"bad vertex {line.strip()!r}") from error
            vertices.append((x, y, z))
        elif keyword == "endloop":
            if len(vertices) != 3:
                raise malformed(f"a facet needs 3 vertices, found {len(vertices)}")
            facets.append((vertices[0], vertices[1], vertices[2]))
            vertices = []
        elif keyword not in ("facet", "outer", "endfacet"):
            raise malformed(f"unexpected {words[0]!r}; is it an STL file?")
    if name is not None:
        raise malformed(f"solid {name!r} has no 'endsolid'")
    return solids


# --- Checking ----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Shell:
    """A closed, connected surface of one solid: the volume it encloses.

    Parameters
    ----------
    solid : int
        Index of the solid it belongs to.
    facets : tuple of int
        Indices of its facets in ``StlGeometry.facets``.
    volume : float
        Enclosed volume, in m^3.
    """

    solid: int
    facets: tuple[int, ...]
    volume: float


@dataclass(frozen=True, slots=True)
class StlGeometry:
    """Checked STL solids in metres: merged vertices, facets, owners and closed shells.

    Parameters
    ----------
    names : tuple of str
        Name of each solid.
    points : tuple of Point
        Merged vertices, in m.
    facets : tuple of Facet
        Vertex indices of each facet (each facet once, also when two solids share it).
    owners : tuple of tuple of int
        Solids that own each facet: one for an outer facet, two for a facet between solids.
    shells : tuple of Shell
        Closed shells, each enclosing one body of a solid.
    """

    names: tuple[str, ...]
    points: tuple[Point, ...]
    facets: tuple[Facet, ...]
    owners: tuple[tuple[int, ...], ...]
    shells: tuple[Shell, ...]

    def solid_box(self, solid: int) -> tuple[Point, Point]:
        """Bounding box of a solid, in m."""
        used = {i for f, o in zip(self.facets, self.owners, strict=True) if solid in o for i in f}
        return _box([self.points[i] for i in used])

    def shell_box(self, shell: Shell) -> tuple[Point, Point]:
        """Bounding box of a shell, in m."""
        return _box([self.points[i] for f in shell.facets for i in self.facets[f]])

    def area(self, facets: Sequence[int]) -> float:
        """Total area of some facets, in m^2."""
        total = 0.0
        for f in facets:
            a, b, c = (self.points[i] for i in self.facets[f])
            total += 0.5 * _norm(_cross(_sub(b, a), _sub(c, a)))
        return total


def _sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a: Point, b: Point) -> Point:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a: Point, b: Point) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _norm(a: Point) -> float:
    return math.sqrt(_dot(a, a))


def _box(points: Sequence[Point]) -> tuple[Point, Point]:
    low = (min(p[0] for p in points), min(p[1] for p in points), min(p[2] for p in points))
    high = (max(p[0] for p in points), max(p[1] for p in points), max(p[2] for p in points))
    return low, high


def _where(point: Point) -> str:
    return "(" + ", ".join(f"{v:.6g}" for v in point) + ") m"


def assemble(solids: Sequence[StlSolid], scale: float) -> StlGeometry:
    """Merge the vertices of the solids (scaled to m) and check that they make closed bodies.

    Facets that collapse to a line or a point are dropped. A facet found in two
    solids is their common face.

    Raises
    ------
    SimulationError
        If a solid repeats a facet, a facet is in more than two solids, a solid
        is open (an edge with one facet) or non-manifold (an edge with more
        than two), its facets cannot be oriented consistently, or a solid lies
        inside or across another one.
    """
    raw = [p for s in solids for f in s.facets for p in f]
    low, high = _box(raw)
    diagonal = _norm(_sub(high, low)) or 1.0
    grid = 1e-9 * diagonal  # merge vertices closer than this (file unit)
    index: dict[tuple[int, int, int], int] = {}
    points: list[Point] = []

    def vertex(p: Point) -> int:
        key = (round(p[0] / grid), round(p[1] / grid), round(p[2] / grid))
        if key not in index:
            index[key] = len(points)
            points.append((p[0] * scale, p[1] * scale, p[2] * scale))
        return index[key]

    facet_index: dict[frozenset[int], int] = {}
    facets: list[Facet] = []
    owners: list[list[int]] = []
    oriented: list[list[tuple[int, Facet]]] = [[] for _ in solids]  # per solid: (facet, a b c)
    for s, solid in enumerate(solids):
        for corners in solid.facets:
            a, b, c = (vertex(p) for p in corners)
            if len({a, b, c}) < 3:
                continue
            key = frozenset((a, b, c))
            f = facet_index.get(key)
            if f is None:
                f = facet_index[key] = len(facets)
                facets.append((a, b, c))
                owners.append([])
            if s in owners[f]:
                msg = f"solid {solid.name} repeats the facet at {_where(points[a])}"
                raise SimulationError(msg)
            owners[f].append(s)
            if len(owners[f]) > 2:
                listed = ", ".join(solids[o].name for o in owners[f])
                msg = f"a facet at {_where(points[a])} is in more than two solids: {listed}"
                raise SimulationError(msg)
            oriented[s].append((f, (a, b, c)))
    shells: list[Shell] = []
    for s, solid in enumerate(solids):
        shells.extend(_shells(s, solid.name, oriented[s], points))
    names = [solid.name for solid in solids]
    _check_crossings(names, points, facets, owners)
    _check_disjoint(shells, names, points, facets)
    return StlGeometry(
        names=tuple(solid.name for solid in solids),
        points=tuple(points),
        facets=tuple(facets),
        owners=tuple(tuple(o) for o in owners),
        shells=tuple(shells),
    )


def _shells(
    solid: int, name: str, oriented: list[tuple[int, Facet]], points: list[Point]
) -> list[Shell]:
    """Split a solid's facets into closed shells, orient each and measure its volume.

    Raises
    ------
    SimulationError
        If an edge has one facet (open surface) or more than two (non-manifold),
        or the facets cannot be oriented consistently.
    """
    if not oriented:
        msg = f"solid {name} has no facet with three distinct vertices"
        raise SimulationError(msg)
    edges: dict[frozenset[int], list[int]] = defaultdict(list)
    for k, (_, (a, b, c)) in enumerate(oriented):
        for pair in ((a, b), (b, c), (c, a)):
            edges[frozenset(pair)].append(k)
    for edge, users in edges.items():
        if len(users) != 2:
            first = points[min(edge)]
            msg = (
                f"solid {name} is not closed (watertight): an edge at {_where(first)} has "
                f"{len(users)} facet(s), not 2; repair the STL file (close the holes)"
                if len(users) == 1
                else f"solid {name} is not manifold: an edge at {_where(first)} has "
                f"{len(users)} facets, not 2; split it into separate solids or repair it"
            )
            raise SimulationError(msg)
    flip = [False] * len(oriented)
    seen = [False] * len(oriented)
    shells = []
    for start in range(len(oriented)):
        if seen[start]:
            continue
        seen[start] = True
        stack, members = [start], [start]
        while stack:
            k = stack.pop()
            a, b, c = oriented[k][1]
            if flip[k]:
                a, b = b, a
            for u, v in ((a, b), (b, c), (c, a)):
                [other] = [n for n in edges[frozenset((u, v))] if n != k]
                x, y, z = oriented[other][1]
                if flip[other]:
                    x, y = y, x
                same_way = (u, v) in ((x, y), (y, z), (z, x))
                if not seen[other]:
                    seen[other] = True
                    flip[other] = flip[other] != same_way
                    stack.append(other)
                    members.append(other)
                elif same_way:
                    msg = (
                        f"solid {name} cannot be oriented (its facets make a one-sided "
                        f"surface near {_where(points[u])}); repair the STL file"
                    )
                    raise SimulationError(msg)
        volume = 0.0
        for k in members:
            p, q, r = (points[i] for i in oriented[k][1])
            signed = _dot(p, _cross(q, r)) / 6.0
            volume += -signed if flip[k] else signed
        shells.append(Shell(solid, tuple(sorted(oriented[k][0] for k in members)), abs(volume)))
    return shells


def winding_number(point: Point, triangles: Sequence[tuple[Point, Point, Point]]) -> float:
    """Generalised winding number of a closed surface around a point (1 inside, 0 outside).

    Sums the signed solid angles of the triangles (Van Oosterom and Strackee);
    the sign follows the orientation, so callers use its absolute value.
    """
    total = 0.0
    for p, q, r in triangles:
        a, b, c = _sub(p, point), _sub(q, point), _sub(r, point)
        la, lb, lc = _norm(a), _norm(b), _norm(c)
        numerator = _dot(a, _cross(b, c))
        denominator = la * lb * lc + _dot(a, b) * lc + _dot(a, c) * lb + _dot(b, c) * la
        total += 2.0 * math.atan2(numerator, denominator)
    return total / (4.0 * math.pi)


_SAMPLES = 16
"""Vertices of a shell tested against each other shell for overlap."""


def _check_disjoint(
    shells: Sequence[Shell], names: Sequence[str], points: Sequence[Point], facets: Sequence[Facet]
) -> None:
    """Raise if a vertex of one shell lies strictly inside another shell.

    Catches solids inside other solids (and cavities, which are not supported)
    and most overlaps; overlaps without a vertex inside the other solid make
    Gmsh fail later, with a message saying so.

    Raises
    ------
    SimulationError
        If a shell has a vertex inside another.
    """
    vertices = [sorted({i for f in s.facets for i in facets[f]}) for s in shells]
    boxes = [_box([points[i] for i in v]) for v in vertices]
    for j, outer in enumerate(shells):
        triangles = [
            (points[a], points[b], points[c]) for a, b, c in (facets[f] for f in outer.facets)
        ]
        low, high = boxes[j]
        own = set(vertices[j])
        for k, inner in enumerate(shells):
            if k == j:
                continue
            candidates = [
                points[i]
                for i in vertices[k]
                if i not in own and all(low[d] < points[i][d] < high[d] for d in range(3))
            ]
            step = max(1, len(candidates) // _SAMPLES)
            for p in candidates[::step][:_SAMPLES]:
                if abs(winding_number(p, triangles)) > 0.999:
                    a, b = names[outer.solid], names[inner.solid]
                    msg = (
                        f"solid {a} has a closed surface inside another one (a cavity), "
                        "which is not supported; make the cavity a separate solid"
                        if outer.solid == inner.solid
                        else f"solids {a} and {b} overlap: a vertex of {b} at {_where(p)} "
                        f"lies inside {a}; a point must belong to one solid only"
                    )
                    raise SimulationError(msg)


def segment_crosses(p: Point, q: Point, a: Point, b: Point, c: Point) -> bool:
    """Whether segment pq passes through the inside of triangle abc (Moeller and Trumbore).

    Touching (an end of the segment on the triangle, or the crossing on an edge
    of the triangle) and segments in the triangle's plane do not count.
    """
    tol = 1e-9
    d, e1, e2 = _sub(q, p), _sub(b, a), _sub(c, a)
    h = _cross(d, e2)
    det = _dot(e1, h)
    if abs(det) <= tol * _norm(d) * _norm(e1) * _norm(e2):
        return False
    s = _sub(p, a)
    u = _dot(s, h) / det
    if not tol < u < 1 - tol:
        return False
    k = _cross(s, e1)
    v = _dot(d, k) / det
    if v <= tol or u + v >= 1 - tol:
        return False
    t = _dot(e2, k) / det
    return tol < t < 1 - tol


def _check_crossings(
    names: Sequence[str],
    points: Sequence[Point],
    facets: Sequence[Facet],
    owners: Sequence[Sequence[int]],
) -> None:
    """Raise if an edge of the facets passes through a facet it does not touch.

    That is where two solids cross each other (overlap) or a solid crosses
    itself. Candidate pairs come from a uniform grid of about one edge length.

    Raises
    ------
    SimulationError
        If a solid intersects itself or another solid.
    """
    edges: dict[tuple[int, int], set[int]] = defaultdict(set)
    for f, (a, b, c) in enumerate(facets):
        for i, j in ((a, b), (b, c), (c, a)):
            edges[(min(i, j), max(i, j))].update(owners[f])
    lengths = [_norm(_sub(points[i], points[j])) for i, j in edges]
    size = max(sum(lengths) / len(lengths), 1e-300)
    low, _ = _box(points)

    def cells(corners: Sequence[Point]) -> list[tuple[int, int, int]]:
        lo, hi = _box(corners)
        x, y, z = (
            range(int((lo[d] - low[d]) // size), int((hi[d] - low[d]) // size) + 1)
            for d in range(3)
        )
        return [(i, j, k) for i in x for j in y for k in z]

    grid: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    for f, facet in enumerate(facets):
        for cell in cells([points[i] for i in facet]):
            grid[cell].append(f)
    for (i, j), solids in edges.items():
        p, q = points[i], points[j]
        tried: set[int] = set()
        for cell in cells([p, q]):
            for f in grid.get(cell, ()):
                if f in tried or i in facets[f] or j in facets[f]:
                    continue
                tried.add(f)
                ta, tb, tc = (points[n] for n in facets[f])
                if not segment_crosses(p, q, ta, tb, tc):
                    continue
                crossing = sorted({names[s] for s in set(owners[f]) | solids})
                msg = (
                    f"solid {crossing[0]} intersects itself near {_where(p)}; repair the STL file"
                    if len(crossing) == 1
                    else f"solids {' and '.join(crossing)} overlap: their surfaces cross near "
                    f"{_where(p)}; a point must belong to one solid only"
                )
                raise SimulationError(msg)


def load(stl: StlFiles, source: Mapping[str, Any] | None = None) -> StlGeometry:
    """Read and check the STL files of a source.

    ``source`` is the ``geometry.source`` block they come from, as written: it
    tells which entry of its ``cad`` names the file a problem is in.

    Raises
    ------
    SimulationError
        If a file cannot be read or the solids are not closed and disjoint.
    """
    solids = []
    for index, path in enumerate(stl.paths):
        with located(in_source(source, "cad", index)):
            solids.extend(read_stl(path))
    with located((*SOURCE, "cad")):  # the solids may come from several files
        return assemble(solids, stl.scale)


# --- Gmsh --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Faces:
    """Faces made by Gmsh's classification: facets, owners (solids) and shells of each."""

    facets: dict[int, list[int]]
    owners: dict[int, tuple[int, ...]]
    shells: dict[int, tuple[int, ...]]


def euler_characteristic(facets: Sequence[Facet]) -> int:
    """V - E + F of a set of facets: 1 for a disk, 0 for a tube or ring, 2 for a sphere."""
    vertices = {i for f in facets for i in f}
    edges = {frozenset(e) for a, b, c in facets for e in ((a, b), (b, c), (c, a))}
    return len(vertices) - len(edges) + len(facets)


def _classify(
    gmsh: Any, geometry: StlGeometry, angle: float, reparametrize: bool
) -> dict[int, list[int]]:
    """Give the facets to Gmsh and group them into faces; return the facets of each face.

    Facets of different owners (a solid, or the two solids they separate) go to
    different discrete surfaces, whose borders the classification keeps.
    """
    groups: dict[tuple[int, ...], list[int]] = defaultdict(list)
    for f, owner in enumerate(geometry.owners):
        groups[tuple(sorted(owner))].append(f)
    surfaces = {owner: gmsh.model.addDiscreteEntity(2) for owner in sorted(groups)}
    first = next(iter(surfaces.values()))
    gmsh.model.mesh.addNodes(
        2,
        first,
        list(range(1, len(geometry.points) + 1)),
        [c for p in geometry.points for c in p],
    )
    for owner, facets in groups.items():
        nodes = [i + 1 for f in facets for i in geometry.facets[f]]
        gmsh.model.mesh.addElementsByType(surfaces[owner], 2, [], nodes)
    gmsh.model.mesh.classifySurfaces(angle, True, reparametrize, math.pi)
    lookup = {frozenset(f): k for k, f in enumerate(geometry.facets)}
    members: dict[int, list[int]] = {}
    for _, tag in gmsh.model.getEntities(2):
        _, _, nodes = gmsh.model.mesh.getElements(2, tag)
        flat = [int(n) - 1 for n in nodes[0]] if len(nodes) else []
        members[tag] = [lookup[frozenset(flat[i : i + 3])] for i in range(0, len(flat), 3)]
    return members


def _build(gmsh: Any, geometry: StlGeometry, angle: float) -> tuple[_Faces, dict[int, int]]:
    """Give the facets to Gmsh, classify them into faces and make a volume of each shell.

    Faces are first split by the feature angle only; if one of them cannot be
    mapped onto a plane (it is not a disk, such as the side of a cylinder), the
    classification is redone letting Gmsh split faces until each can.

    Returns
    -------
    tuple
        The faces, and the Gmsh volume tag of each shell (by shell index).

    Raises
    ------
    SimulationError
        If a face made by Gmsh mixes facets of different solids.
    """
    name = gmsh.model.getCurrent()
    patches = _classify(gmsh, geometry, angle, reparametrize=False)
    if any(euler_characteristic([geometry.facets[f] for f in m]) != 1 for m in patches.values()):
        gmsh.model.remove()
        gmsh.model.add(name)
        patches = _classify(gmsh, geometry, angle, reparametrize=True)
    gmsh.model.mesh.createGeometry()

    shell_of: dict[tuple[int, int], int] = {}  # (solid, facet) -> shell
    for n, shell in enumerate(geometry.shells):
        for f in shell.facets:
            shell_of[(shell.solid, f)] = n
    faces = _Faces({}, {}, {})
    for tag, members in patches.items():
        kinds = {geometry.owners[f] for f in members}
        if len(kinds) != 1:  # pragma: no cover - Gmsh keeps the boundaries between groups
            msg = "Gmsh merged facets of different solids into one face; lower feature_angle"
            raise SimulationError(msg, (*SOURCE, "feature_angle"))
        [owner] = kinds
        shells = {tuple(sorted(shell_of[(s, f)] for s in owner)) for f in members}
        if len(shells) != 1:  # pragma: no cover - a face is connected
            msg = "Gmsh made a face that spans two closed surfaces"
            raise SimulationError(msg)
        faces.facets[tag] = members
        faces.owners[tag] = owner
        [faces.shells[tag]] = shells
    volumes: dict[int, int] = {}
    for n in range(len(geometry.shells)):
        loop = gmsh.model.geo.addSurfaceLoop(
            [tag for tag, shells in faces.shells.items() if n in shells]
        )
        volumes[n] = gmsh.model.geo.addVolume([loop])
    gmsh.model.geo.synchronize()
    return faces, volumes


def _solid_matches(name: str, selector: str | list[str]) -> bool:
    names = [selector] if isinstance(selector, str) else selector
    return name in names


def _select_solids(
    geometry: StlGeometry, selector: BoxSelector | str | list[str], tol: float, where: Location
) -> set[int]:
    if isinstance(selector, BoxSelector):
        a, b = (
            [meters(v, (*where, "box", c, i)) for i, v in enumerate(corner)]
            for c, corner in enumerate(selector.box)
        )
        lo = [min(x, y) - tol for x, y in zip(a, b, strict=True)]
        hi = [max(x, y) + tol for x, y in zip(a, b, strict=True)]
        chosen = set()
        for s in range(len(geometry.names)):
            low, high = geometry.solid_box(s)
            if all(lo[d] <= low[d] and high[d] <= hi[d] for d in range(3)):
                chosen.add(s)
        return chosen
    refuse_unmatched([selector] if isinstance(selector, str) else selector, geometry.names, where)
    return {s for s, name in enumerate(geometry.names) if _solid_matches(name, selector)}


def _map(
    gmsh: Any,
    stl: StlFiles,
    geometry: StlGeometry,
    faces: _Faces,
    volumes: Mapping[int, int],
    region_tags: Mapping[str, int],
    boundary_tags: Mapping[str, int],
    interfaces: Mapping[str, tuple[str, str, int]] | None = None,
) -> dict[str, Any]:
    """Create the physical groups; return the mapping report.

    ``interfaces`` has the restricted interfaces only (ADR 0020): their
    regions and tag; their group marks the faces between the two regions
    that the selector takes (the rest is found on the mesh).

    Raises
    ------
    SimulationError
        If a selector matches nothing or overlaps another, a solid has no
        region, a boundary takes faces between two solids, or an interface
        selector takes no face between its two regions.
    """
    spec = stl.spec
    low, high = _box(geometry.points)
    tol = 1e-6 * _norm(_sub(high, low))
    owner: dict[int, str] = {}
    regions_report: dict[str, Any] = {}
    available = ", ".join(sorted(set(geometry.names)))
    for name in region_tags:
        explicit = name in spec.regions
        selector: BoxSelector | str | list[str] = spec.regions.get(name, name)
        where: Location = (*SOURCE, "regions", name)
        chosen = _select_solids(geometry, selector, tol, where)
        shown: Any = describe(selector)
        if not chosen and not explicit and len(region_tags) == 1:
            shown, chosen = "(all solids)", set(range(len(geometry.names)))
        if not chosen:
            msg = (
                f"region {name}: no STL solid matches {shown!r}; "
                f"solids in the STL file(s): {available}"
            )
            raise SimulationError(msg, where)
        for s in sorted(chosen):
            if s in owner:
                msg = f"STL solid {geometry.names[s]} is in both regions {owner[s]} and {name}"
                raise SimulationError(msg, where)
            owner[s] = name
        shells = [n for n, shell in enumerate(geometry.shells) if shell.solid in chosen]
        gmsh.model.addPhysicalGroup(
            3, sorted(volumes[n] for n in shells), region_tags[name], name=name
        )
        regions_report[name] = {
            "selector": shown,
            "cad_names": sorted({geometry.names[s] for s in chosen}),
            "solids": len(shells),
            "volume_m3": sum(geometry.shells[n].volume for n in shells),
        }
    unassigned = [geometry.names[s] for s in range(len(geometry.names)) if s not in owner]
    if unassigned:
        msg = (
            f"STL solids without a region: {', '.join(unassigned)}; "
            "add them to a region in geometry.source"
        )
        raise SimulationError(msg, (*SOURCE, "regions"))

    candidates = dict.fromkeys(faces.owners, "")
    taken: dict[int, str] = {}
    boundaries_report: dict[str, Any] = {}
    for name in boundary_tags:
        selector_b: Selector = spec.boundaries.get(name, name)
        geometric = isinstance(selector_b, PlaneSelector | BoxSelector | LineSelector)
        where = (*SOURCE, "boundaries", name)
        chosen = (
            _select(gmsh, 2, selector_b, candidates, Space.SOLID, where) if geometric else set()
        )
        if not chosen:
            msg = f"boundary {name}: no STL face matches {describe(selector_b)!r}"
            if not geometric:
                msg += " (STL faces have no names: select them with plane or box)"
            raise SimulationError(msg, where)
        for tag in sorted(chosen):
            if tag in taken:
                msg = f"STL face #{tag} is in both boundaries {taken[tag]} and {name}"
                raise SimulationError(msg, where)
            if len(faces.owners[tag]) > 1:
                pair = " and ".join(geometry.names[s] for s in faces.owners[tag])
                msg = (
                    f"boundary {name} takes face #{tag}, which lies between solids {pair}; "
                    "boundaries are outer faces: declare a face between two regions under "
                    "geometry.interfaces"
                )
                raise SimulationError(msg, where)
            taken[tag] = name
        gmsh.model.addPhysicalGroup(2, sorted(chosen), boundary_tags[name], name=name)
        boundaries_report[name] = {
            "selector": describe(selector_b),
            "faces": len(chosen),
            "area_m2": sum(geometry.area(faces.facets[t]) for t in chosen),
        }
    for name, (first, second, tag) in (interfaces or {}).items():
        between = {
            t: ""
            for t, solids in faces.owners.items()
            if len(solids) == 2 and {owner[x] for x in solids} == {first, second}
        }
        selector_i = spec.interfaces[name]
        geometric = isinstance(selector_i, PlaneSelector | BoxSelector | LineSelector)
        where = (*SOURCE, "interfaces", name)
        chosen = _select(gmsh, 2, selector_i, between, Space.SOLID, where) if geometric else set()
        if not chosen:
            msg = (
                f"interface {name}: no STL face between {first} and {second} matches "
                f"{describe(selector_i)!r}"
            )
            if not geometric:
                msg += " (STL faces have no names: select them with plane or box)"
            raise SimulationError(msg, where)
        gmsh.model.addPhysicalGroup(2, sorted(chosen), tag, name=name)
    outer = [t for t, o in faces.owners.items() if len(o) == 1]
    files = [
        {"file": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in stl.paths
    ]
    report: dict[str, Any] = {"source": "cad", "format": "stl"}
    report.update(files[0] if len(files) == 1 else {"files": files})
    report.update(
        {
            "unit": spec.unit,
            "feature_angle_deg": math.degrees(stl.feature_angle),
            "regions": regions_report,
            "boundaries": boundaries_report,
            "unselected_outer_faces": len([t for t in outer if t not in taken]),
            "note": "STL geometry is faceted: the mesh follows the facets of the file",
        }
    )
    return report


class GmshStlMesher:
    """Read STL files, map their solids and faces to regions and boundaries, mesh them."""

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        """Build and mesh the STL geometry described by ``source``.

        Raises
        ------
        SimulationError
            If the source is invalid, a solid is open or overlaps another, a
            selector matches nothing or overlaps another, a solid has no
            region, or Gmsh cannot mesh the surfaces (e.g. they intersect).
        """
        plan = self.plan(model, source, base_dir)
        meshed = mesh_plan(plan, model)
        return tag_interfaces(meshed, model, model_tags(model)[2], plan.selectors)

    def plan(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> GmshPlan:
        """Check ``source`` and return how to build the named STL geometry in Gmsh.

        Raises
        ------
        SimulationError
            If the source is invalid or a mesh setting is not supported yet;
            the plan's ``build`` raises it for the problems found in the files.
        """
        if source is None:  # pragma: no cover - GmshMesher dispatches on "cad"
            msg = "geometry.source is required"
            raise SimulationError(msg)
        try:
            stl = parse_stl_source(model, source, base_dir)
        except MissingFileError:
            _check_places(model, StlSource.model_validate(source))
            raise
        _check_places(model, stl.spec)
        check_mesh_settings(model)
        if model.mesh.geometric_order != 1:
            msg = (
                "an STL surface is made of flat triangles, so curved cells cannot follow the "
                "shape it stands for: use geometric_order: 1, or a STEP, IGES or BREP file"
            )
            raise SimulationError(msg, GEOMETRIC_ORDER)
        region_tags, boundary_tags, interface_tags = model_tags(model)
        restricted = {
            name: (*_sides_of(model, name), interface_tags[name]) for name in stl.spec.interfaces
        }
        _refuse_face_names(model, stl.spec)

        def build(gmsh: Any, generate: int) -> dict[str, Any]:
            geometry = load(stl, source)
            gmsh.model.add(str(model.name))
            faces, volumes = _build(gmsh, geometry, stl.feature_angle)
            report = _map(
                gmsh, stl, geometry, faces, volumes, region_tags, boundary_tags, restricted
            )
            report.update(apply_mesh_settings(gmsh, model, generate))
            try:
                gmsh.model.mesh.generate(generate)
            except Exception as error:  # Gmsh raises a bare Exception
                msg = (
                    f"Gmsh could not mesh the STL geometry: {error}. The surfaces may "
                    "intersect themselves or each other, or touch without sharing "
                    "identical facets; repair the STL file(s)"
                )
                raise SimulationError(msg, (*SOURCE, "cad")) from error
            return report

        selectors = {name: describe(s) for name, s in stl.spec.interfaces.items()}
        return GmshPlan(3, build, selectors)


def _sides_of(model: SimulationModel, interface: str) -> tuple[str, str]:
    first, second = model.geometry.boundary(interface).sides or ("", "")
    return str(first), str(second)


def stl_inventory(
    path: Path, unit: str | None, angle: float = DEFAULT_FEATURE_ANGLE
) -> tuple[CadEntity, ...]:
    """List the solids (closed shells) and faces of an STL file, in metres.

    Raises
    ------
    SimulationError
        If the unit is missing, the file cannot be read or its solids are not
        closed and disjoint.
    """
    if not path.is_file():
        msg = f"file not found: {path}"
        raise SimulationError(msg)
    if unit is None:
        msg = "an STL file carries no unit; give one (e.g. --unit mm)"
        raise SimulationError(msg)
    scale = meters(f"1 {unit}", "unit")
    geometry = assemble(read_stl(path), scale)
    try:
        import gmsh
    except (ImportError, OSError) as error:  # OSError: the wheel misses a system library
        raise engine_missing(error) from error
    start_gmsh(gmsh)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("inventory")
        faces, _ = _build(gmsh, geometry, math.radians(angle))
        entities = [
            CadEntity(3, n, geometry.names[shell.solid], shell.volume, *geometry.shell_box(shell))
            for n, shell in enumerate(geometry.shells, start=1)
        ]
        for tag, members in sorted(faces.facets.items()):
            corners = [geometry.points[i] for f in members for i in geometry.facets[f]]
            owners = faces.owners[tag]
            between = tuple(geometry.names[s] for s in owners) if len(owners) == 2 else ()
            entities.append(CadEntity(2, tag, "", geometry.area(members), *_box(corners), between))
        return tuple(entities)
    finally:
        gmsh.finalize()
