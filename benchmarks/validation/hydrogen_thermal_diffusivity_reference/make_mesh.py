"""Mesh of the unit square: n x n squares, each cut by the diagonal from (0, 0) to (1, 1).

The same mesh as FEniCS's ``UnitSquareMesh(n, n)``, which the FESTIM V&V book uses, written
by Gmsh with the names of the model's region and boundaries::

    python make_mesh.py square.msh [--cells 100]
"""

from __future__ import annotations

import argparse
from pathlib import Path


def build(path: Path, cells: int) -> None:
    """Write the mesh to ``path``."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        geo = gmsh.model.geo
        corners = [geo.addPoint(x, y, 0) for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))]
        lines = [geo.addLine(corners[i], corners[(i + 1) % 4]) for i in range(4)]
        surface = geo.addPlaneSurface([geo.addCurveLoop(lines)])
        for line in lines:
            geo.mesh.setTransfiniteCurve(line, cells + 1)
        geo.mesh.setTransfiniteSurface(surface, "Right", corners)
        geo.synchronize()
        for line, name in zip(lines, ("bottom", "right", "top", "left"), strict=True):
            gmsh.model.addPhysicalGroup(1, [line], name=name)
        gmsh.model.addPhysicalGroup(2, [surface], name="square")
        gmsh.model.mesh.generate(2)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def main() -> None:
    """Read the command line and write the mesh."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", type=Path)
    parser.add_argument("--cells", type=int, default=100, help="squares per side")
    arguments = parser.parse_args()
    build(arguments.path, arguments.cells)


if __name__ == "__main__":
    main()
