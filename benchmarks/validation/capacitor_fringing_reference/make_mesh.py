"""Mesh the half-section of the disc capacitor with Gmsh, fine at the singular corners.

Lengths in mm, x = r and y = z. Regions ``slab`` and ``air`` (the electrodes are left out,
ADR 0049); boundaries ``top``, ``bottom`` (whole surface of each electrode) and ``can``.
The element size is ``--near`` at the four edges of the electrodes and the two rims of the
slab, where the field is singular, and grows linearly to ``--far`` over 8 mm.

Usage (FEM environment)::

    python make_mesh.py OUTPUT.msh [--near 0.01] [--far 1.0]
"""

from __future__ import annotations

import argparse
from pathlib import Path

CAN = (0.0, 0.0, 40.0, 40.0)  # r0, z0, r1, z1
BOTTOM = (0.0, 14.0, 10.0, 15.0)
SLAB = (0.0, 15.0, 12.0, 17.0)
TOP = (0.0, 17.0, 10.0, 18.0)
CORNERS = (*((10.0, z) for z in (14.0, 15.0, 17.0, 18.0)), (12.0, 15.0), (12.0, 17.0))
GROWTH = 8.0  # mm, distance over which the size grows from near to far
TOLERANCE = 1e-6


def build(path: Path, near: float, far: float) -> None:
    """Build, mesh and write the half-section."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("capacitor")
        occ = gmsh.model.occ

        def rectangle(box: tuple[float, float, float, float]) -> tuple[int, int]:
            r0, z0, r1, z1 = box
            return (2, occ.addRectangle(r0, z0, 0, r1 - r0, z1 - z0))

        air, _ = occ.cut([rectangle(CAN)], [rectangle(BOTTOM), rectangle(TOP)])
        _, mapping = occ.fragment(air, [rectangle(SLAB)])
        occ.synchronize()
        slab = {tag for _, tag in mapping[-1]}
        rest = {tag for pieces in mapping[:-1] for _, tag in pieces} - slab
        gmsh.model.addPhysicalGroup(2, sorted(slab), name="slab")
        gmsh.model.addPhysicalGroup(2, sorted(rest), name="air")
        edges: dict[str, list[int]] = {"top": [], "bottom": [], "can": []}
        for _, tag in gmsh.model.getEntities(1):
            r, z, _ = occ.getCenterOfMass(1, tag)
            if r < TOLERANCE:
                continue  # the axis
            for name, (r0, z0, r1, z1) in (("top", TOP), ("bottom", BOTTOM), ("can", CAN)):
                within = r0 - TOLERANCE <= r <= r1 + TOLERANCE
                within &= z0 - TOLERANCE <= z <= z1 + TOLERANCE
                if within and min(abs(r - r1), abs(z - z0), abs(z - z1)) < TOLERANCE:
                    edges[name].append(tag)
        for name, tags in edges.items():
            gmsh.model.addPhysicalGroup(1, tags, name=name)
        points = [
            tag
            for _, tag in gmsh.model.getEntities(0)
            if any(
                abs(gmsh.model.getValue(0, tag, [])[0] - r) < TOLERANCE
                and abs(gmsh.model.getValue(0, tag, [])[1] - z) < TOLERANCE
                for r, z in CORNERS
            )
        ]
        if len(points) != len(CORNERS):
            raise RuntimeError(f"{len(points)} corners found, expected {len(CORNERS)}")
        field = gmsh.model.mesh.field
        distance = field.add("Distance")
        field.setNumbers(distance, "PointsList", points)
        size = field.add("Threshold")
        field.setNumber(size, "InField", distance)
        field.setNumber(size, "SizeMin", near)
        field.setNumber(size, "SizeMax", far)
        field.setNumber(size, "DistMin", 0.0)
        field.setNumber(size, "DistMax", GROWTH)
        field.setAsBackgroundMesh(size)
        for option in ("ExtendFromBoundary", "FromPoints", "FromCurvature"):
            gmsh.option.setNumber(f"Mesh.MeshSize{option}", 0)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def main() -> None:
    """Parse the arguments and build the mesh."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output", type=Path)
    parser.add_argument("--near", type=float, default=0.01, help="size at the corners, mm")
    parser.add_argument("--far", type=float, default=1.0, help="largest size, mm")
    args = parser.parse_args()
    build(args.output, args.near, args.far)


if __name__ == "__main__":
    main()
