r"""Write the axisymmetric mesh of a layered spherical cell in a box (stage 2b of the benchmark).

The geometry, in the (r, z) half plane of a ``2d_axisymmetric`` model::

    z = +H/2  +-----------------------------+  top
              |                             |
              |   medium     __             |
              |          ,-'    '-.         |
       axis   |  wall --/ ,----.   \         |  outer (r = r_domain)
       r = 0  |  membr. | | cyto |  |       |
              |           \ '----'  /        |
              |           '-.__.-'          |
              |                             |
    z = -H/2  +-----------------------------+  bottom

a sphere of radius ``R`` centred at the origin with two concentric shells, from
the outside in: a wall of thickness ``d_w`` and a membrane of thickness ``d_m``;
inside, the cytoplasm. Each shell is meshed with a structured (transfinite)
grid: ``n_layers`` elements across its thickness and ``n_theta`` along the half
circle (both halves of the sphere are split at the equator, z = 0, because a
Gmsh circle arc must span less than pi). The medium and the cytoplasm are meshed
with triangles whose size grows from the arc spacing of the cell, ``pi R /
n_theta``, at the shells, by ``growth`` per element, up to ``h_far``.

Physical groups: regions ``medium``, ``wall``, ``membrane``, ``cytoplasm``;
boundaries ``top``, ``bottom``, ``outer`` and ``axis``. Lengths are written in
the unit of the arguments (micrometres in the benchmark: the model reads the file
with ``unit: um``), which keeps the coordinates of nanometre layers well above
Gmsh's geometric tolerance.

``level`` sets a mesh of a refinement study: ``n_layers = 5 * 2**level``,
``n_theta = 60 * 2**level``, ``h_far / 2**level``. Every refinement keeps the
nodes of the coarser arcs, so the angles ``k * 3 degrees`` are mesh nodes on
every level from 0 on (probes there sit on vertices of the polygonal circles).

Usage (any Python with the ``gmsh`` package)::

    python build_micro_mesh.py OUT.msh R d_w d_m r_domain H LEVEL [h_far]
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REGIONS = ("medium", "wall", "membrane", "cytoplasm")
BOUNDARIES = ("top", "bottom", "outer", "axis")


@dataclass(frozen=True)
class CellGeometry:
    """Lengths of the layered cell and its box, in one unit (the file's)."""

    radius: float
    wall: float
    membrane: float
    r_domain: float
    height: float

    @property
    def radii(self) -> tuple[float, float, float]:
        """Outer radius of the wall, of the membrane and of the cytoplasm."""
        r1 = self.radius - self.wall
        return self.radius, r1, r1 - self.membrane


@dataclass(frozen=True)
class MeshLevel:
    """Resolution of a mesh: shells' layers, half-circle segments, far size, growth."""

    n_layers: int
    n_theta: int
    h_far: float
    growth: float = 1.15

    @classmethod
    def of(cls, level: int, h_far: float) -> MeshLevel:
        """Return the mesh of refinement ``level`` (0, 1, 2, ...) with ``h_far`` at level 0."""
        factor = 2**level
        return cls(5 * factor, 60 * factor, h_far / factor)


def build(path: Path, geometry: CellGeometry, level: MeshLevel) -> dict[str, int]:
    """Mesh the layered cell in its box and write ``path`` (Gmsh 4.1); return counts.

    Returns the number of triangles per region.
    """
    import gmsh

    if level.n_theta % 2:
        msg = "n_theta must be even (the half circle is split at the equator)"
        raise ValueError(msg)
    r0, r1, r2 = geometry.radii
    if not 0 < r2 < r1 < r0 < min(geometry.r_domain, geometry.height / 2):
        msg = "the layers must be positive and the cell inside the box"
        raise ValueError(msg)
    half = geometry.height / 2
    initialised = gmsh.isInitialized()
    if not initialised:
        gmsh.initialize(interruptible=False)
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.clear()
    gmsh.model.add("layered_cell")
    try:
        counts = _mesh(gmsh, geometry, level, (r0, r1, r2), half)
        gmsh.option.setNumber("Mesh.MshFileVersion", 4.1)
        path.parent.mkdir(parents=True, exist_ok=True)
        gmsh.write(str(path))
    finally:
        gmsh.clear()
        if not initialised:
            gmsh.finalize()
    return counts


def _mesh(
    gmsh: Any,
    geometry: CellGeometry,
    level: MeshLevel,
    radii: tuple[float, float, float],
    half: float,
) -> dict[str, int]:
    geo = gmsh.model.geo
    centre = geo.addPoint(0, 0, 0)
    # Points on the axis (north, south) and on the equator, per radius, outside in.
    north = [geo.addPoint(0, r, 0) for r in radii]
    south = [geo.addPoint(0, -r, 0) for r in radii]
    equator = [geo.addPoint(r, 0, 0) for r in radii]
    upper = [geo.addCircleArc(n, centre, e) for n, e in zip(north, equator, strict=True)]
    lower = [geo.addCircleArc(e, centre, s) for e, s in zip(equator, south, strict=True)]
    # Radial segments of the shells: on the axis (north and south) and on the equator.
    axis_n = [geo.addLine(north[i + 1], north[i]) for i in range(2)]
    axis_s = [geo.addLine(south[i], south[i + 1]) for i in range(2)]
    eq = [geo.addLine(equator[i], equator[i + 1]) for i in range(2)]
    shells: list[list[int]] = []
    for i in range(2):  # 0: wall (between radii 0 and 1), 1: membrane (1 and 2)
        top_loop = geo.addCurveLoop([axis_n[i], upper[i], eq[i], -upper[i + 1]])
        bottom_loop = geo.addCurveLoop([-eq[i], lower[i], axis_s[i], -lower[i + 1]])
        shells.append([geo.addPlaneSurface([top_loop]), geo.addPlaneSurface([bottom_loop])])
    # Cytoplasm: two quarter disks.
    cyto_axis_n = geo.addLine(centre, north[2])
    cyto_axis_s = geo.addLine(south[2], centre)
    cyto_eq = geo.addLine(equator[2], centre)
    cytoplasm = [
        geo.addPlaneSurface([geo.addCurveLoop([cyto_axis_n, upper[2], cyto_eq])]),
        geo.addPlaneSurface([geo.addCurveLoop([-cyto_eq, lower[2], cyto_axis_s])]),
    ]
    # Medium: the box minus the cell.
    corners = [
        geo.addPoint(0, -half, 0),
        geo.addPoint(geometry.r_domain, -half, 0),
        geo.addPoint(geometry.r_domain, half, 0),
        geo.addPoint(0, half, 0),
    ]
    bottom = geo.addLine(corners[0], corners[1])
    outer = geo.addLine(corners[1], corners[2])
    top = geo.addLine(corners[2], corners[3])
    axis_top = geo.addLine(corners[3], north[0])
    axis_bottom = geo.addLine(south[0], corners[0])
    medium_loop = geo.addCurveLoop([bottom, outer, top, axis_top, upper[0], lower[0], axis_bottom])
    medium = geo.addPlaneSurface([medium_loop])
    geo.synchronize()

    mesh = gmsh.model.mesh
    quarter = level.n_theta // 2
    for arc in (*upper, *lower):
        mesh.setTransfiniteCurve(arc, quarter + 1)
    for segment in (*axis_n, *axis_s, *eq):
        mesh.setTransfiniteCurve(segment, level.n_layers + 1)
    for surface in (*shells[0], *shells[1]):
        mesh.setTransfiniteSurface(surface)

    h_cell = math.pi * radii[0] / level.n_theta
    field = mesh.field
    distance = field.add("Distance")
    field.setNumbers(distance, "CurvesList", [upper[0], lower[0], upper[2], lower[2]])
    field.setNumber(distance, "Sampling", 4 * quarter)
    threshold = field.add("Threshold")
    field.setNumber(threshold, "InField", distance)
    field.setNumber(threshold, "SizeMin", h_cell)
    field.setNumber(threshold, "SizeMax", level.h_far)
    field.setNumber(threshold, "DistMin", 0.0)
    # A geometric growth from h_cell to h_far spans (h_far - h_cell) / (growth - 1).
    field.setNumber(threshold, "DistMax", (level.h_far - h_cell) / (level.growth - 1))
    field.setAsBackgroundMesh(threshold)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)
    gmsh.option.setNumber("Mesh.Algorithm", 6)

    model = gmsh.model
    groups = {
        "medium": [medium],
        "wall": shells[0],
        "membrane": shells[1],
        "cytoplasm": cytoplasm,
    }
    for name, surfaces in groups.items():
        model.addPhysicalGroup(2, surfaces, name=name)
    model.addPhysicalGroup(1, [top], name="top")
    model.addPhysicalGroup(1, [bottom], name="bottom")
    model.addPhysicalGroup(1, [outer], name="outer")
    axis = [axis_top, axis_bottom, *axis_n, *axis_s, cyto_axis_n, cyto_axis_s]
    model.addPhysicalGroup(1, axis, name="axis")
    mesh.generate(2)
    counts = {}
    for name, surfaces in groups.items():
        counts[name] = sum(sum(len(t) for t in mesh.getElements(2, s)[1]) for s in surfaces)
    return counts


def main(argv: list[str]) -> None:
    """Command line: ``OUT.msh R d_w d_m r_domain H LEVEL [h_far]`` (one length unit)."""
    if len(argv) not in (7, 8):
        sys.exit(__doc__)
    out = Path(argv[0])
    radius, wall, membrane, r_domain, height = (float(v) for v in argv[1:6])
    level = int(argv[6])
    h_far = float(argv[7]) if len(argv) == 8 else height / 15
    counts = build(
        out, CellGeometry(radius, wall, membrane, r_domain, height), MeshLevel.of(level, h_far)
    )
    print(f"wrote {out}: {sum(counts.values())} triangles {counts}")


if __name__ == "__main__":
    main(sys.argv[1:])
