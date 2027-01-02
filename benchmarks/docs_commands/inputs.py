"""Write a file that a guide takes for granted: ``python inputs.py bracket|ball FILE``.

``bracket`` is the STL of ``docs/how-to/mesh-an-stl-file.md``, a plate under its insulation, in
mm. ``ball`` stands for the mesh that 3D Slicer makes in ``solve-on-a-segmented-image.md``: a ball
of radius 3 mm in a block of 10 mm, with the numbers of the page on its cells, here in steps.
"""

from __future__ import annotations

import sys
from itertools import permutations, product
from pathlib import Path

CELLS = 12
"""Cells on a side of the block of ``ball``."""

Point = tuple[float, float, float]


def _box(low: Point, high: Point) -> list[tuple[Point, Point, Point]]:
    """Return the twelve facets of a box, outwards."""
    v = [
        (x, y, z) for z in (low[2], high[2]) for y in (low[1], high[1]) for x in (low[0], high[0])
    ]
    quads = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    return [t for a, b, c, d in quads for t in ((v[a], v[b], v[c]), (v[a], v[c], v[d]))]


def bracket() -> str:
    """Return the text of the STL file."""
    solids = {"plate": _box((0, 0, 0), (10, 10, 1)), "insulation": _box((0, 0, 1), (10, 10, 3))}
    lines = []
    for name, facets in solids.items():
        lines.append(f"solid {name}")
        for facet in facets:
            lines += ["facet normal 0 0 0", "outer loop"]
            lines += [f"vertex {x} {y} {z}" for x, y, z in facet]
            lines += ["endloop", "endfacet"]
        lines.append(f"endsolid {name}")
    return "\n".join(lines) + "\n"


def ball() -> str:
    """Return the text of the VTU file: each cube of a grid cut in six tetrahedra."""
    side = CELLS + 1
    step = 10.0 / CELLS
    points = [(x * step, y * step, z * step) for z, y, x in product(range(side), repeat=3)]
    cells, groups = [], []
    for corner in product(range(CELLS), repeat=3):
        centre = [(c + 0.5) * step - 5.0 for c in corner]
        inside = int(sum(c * c for c in centre) < 9.0)
        for order in permutations(range(3)):  # from one corner to the opposite, an axis at a time
            at = list(corner)
            nodes = [at[0] + side * (at[1] + side * at[2])]
            for axis in order:
                at[axis] += 1
                nodes.append(at[0] + side * (at[1] + side * at[2]))
            cells.append(nodes)
            groups.append(inside)

    def array(name: str, kind: str, values: list[str], more: str = "") -> str:
        return (
            f'<DataArray type="{kind}" Name="{name}" format="ascii"{more}>\n'
            + "\n".join(values)
            + "\n</DataArray>"
        )

    return "\n".join(
        [
            '<VTKFile type="UnstructuredGrid" version="0.1" byte_order="LittleEndian">',
            f'<UnstructuredGrid><Piece NumberOfPoints="{len(points)}" '
            f'NumberOfCells="{len(cells)}">',
            "<Points>",
            array(
                "Points",
                "Float64",
                [f"{x:.9g} {y:.9g} {z:.9g}" for x, y, z in points],
                ' NumberOfComponents="3"',
            ),
            "</Points><Cells>",
            array("connectivity", "Int64", [" ".join(map(str, c)) for c in cells]),
            array("offsets", "Int64", [str(4 * (i + 1)) for i in range(len(cells))]),
            array("types", "UInt8", ["10"] * len(cells)),
            "</Cells><CellData>",
            array("labels", "Int32", [str(g) for g in groups]),
            "</CellData></Piece></UnstructuredGrid></VTKFile>",
            "",
        ]
    )


if __name__ == "__main__":
    Path(sys.argv[2]).write_text({"bracket": bracket, "ball": ball}[sys.argv[1]](), "ascii")
