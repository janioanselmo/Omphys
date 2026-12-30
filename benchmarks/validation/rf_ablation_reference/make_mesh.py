"""Mesh the liver around the needle with Gmsh, fine at the ends of the bare tip.

Lengths in mm, x = r and y = z: the section of ``examples/bio/rf_ablation`` (20 mm by 40 mm, a
needle of radius 0.75 mm whose tip is at z = 15 mm, bare up to z = 25 mm). Region ``liver``;
boundaries ``active_tip``, ``side``, ``bottom`` and ``top``. The field is singular at the edge of
the needle's end and where the insulation starts: the size is ``--near`` there, ``--surface`` on the
rest of the bare tip, and grows to ``--far`` over 10 mm. ``--published`` takes the larger cylinder
of the published ablations (``published.yaml``): 60 mm by 120 mm, the tip bare from 50 to 70 mm.

Usage (FEM environment)::

    python make_mesh.py OUTPUT.msh [--near 0.01] [--surface 0.2] [--far 1.0] [--published]
"""

from __future__ import annotations

import argparse
from pathlib import Path

NEEDLE = 0.75  # radius
EXAMPLE = (20.0, 40.0, 15.0, 25.0)  # radius, height, needle's end, end of the bare part
PUBLISHED = (60.0, 120.0, 50.0, 70.0)
GROWTH = 10.0  # mm, distance over which the size grows to the largest


def build(
    path: Path,
    near: float,
    surface: float,
    far: float,
    section: tuple[float, float, float, float] = EXAMPLE,
) -> None:
    """Build, mesh and write the section."""
    import gmsh

    radius, height, tip, bare_end = section
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("ablation")
        geo = gmsh.model.geo
        corners = [
            (0.0, 0.0),
            (radius, 0.0),
            (radius, height),
            (NEEDLE, height),
            (NEEDLE, bare_end),
            (NEEDLE, tip),
            (0.0, tip),
        ]
        points = [geo.addPoint(r, z, 0) for r, z in corners]
        lines = [geo.addLine(a, b) for a, b in zip(points, points[1:] + points[:1], strict=True)]
        face = geo.addPlaneSurface([geo.addCurveLoop(lines)])
        geo.synchronize()
        bottom, side, top, _shaft, tip_side, tip_end, _axis = lines
        gmsh.model.addPhysicalGroup(2, [face], name="liver")
        groups = {
            "active_tip": [tip_side, tip_end],
            "side": [side],
            "bottom": [bottom],
            "top": [top],
        }
        for name, tags in groups.items():
            gmsh.model.addPhysicalGroup(1, tags, name=name)
        field = gmsh.model.mesh.field
        sizes = []
        for option, tags, smallest in (
            ("PointsList", points[4:6], near),
            ("CurvesList", [tip_side, tip_end], surface),
        ):
            distance = field.add("Distance")
            field.setNumbers(distance, option, tags)
            field.setNumber(distance, "Sampling", 200)
            size = field.add("Threshold")
            field.setNumber(size, "InField", distance)
            field.setNumber(size, "SizeMin", smallest)
            field.setNumber(size, "SizeMax", far)
            field.setNumber(size, "DistMin", 0.0)
            field.setNumber(size, "DistMax", GROWTH)
            sizes.append(size)
        smallest_size = field.add("Min")
        field.setNumbers(smallest_size, "FieldsList", sizes)
        field.setAsBackgroundMesh(smallest_size)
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
    parser.add_argument("--near", type=float, default=0.01, help="size at the singular ends, mm")
    parser.add_argument("--surface", type=float, default=0.2, help="size on the bare tip, mm")
    parser.add_argument("--far", type=float, default=1.0, help="largest size, mm")
    parser.add_argument("--published", action="store_true", help="the larger cylinder")
    args = parser.parse_args()
    section = PUBLISHED if args.published else EXAMPLE
    build(args.output, args.near, args.surface, args.far, section)


if __name__ == "__main__":
    main()
