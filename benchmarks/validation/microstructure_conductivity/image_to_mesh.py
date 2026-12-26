"""Turn a segmented image into a mesh with regions: each pixel becomes triangles.

A value of the image is a phase. The mesh is a VTK file (``.vtk``) with the integer array
``phase`` on its cells: 1 for the smallest value of the image, 2 for the next, and so on. The
sides of the image have no names in the file: a model selects them by place. The interfaces
follow the edges of the pixels, in steps.

``x`` is the column and ``y`` the row of the pixel, from the first one: ``image[y, x]``. The
unit of length of the file is one pixel, so the model's ``unit`` is the size of a pixel.

    python image_to_mesh.py image.png mesh.vtk [--refine 2]

Needs NumPy, and Pillow to open the image.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import numpy.typing as npt


def triangles(
    image: npt.NDArray[np.integer], refine: int = 1
) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.int64], npt.NDArray[np.int64]]:
    """Split each pixel into ``refine`` x ``refine`` squares, and each square into two triangles.

    The diagonals alternate, so that no direction is preferred. Both opposite sides of the
    image get the same nodes, as a periodic condition needs.

    Returns
    -------
    points : (n, 2) array
        Coordinates, in pixels.
    cells : (m, 3) array
        Nodes of each triangle, counter-clockwise.
    phase : (m,) array
        1, 2, ... in the order of the values of the image.
    """
    if image.ndim != 2:
        msg = f"the image must have one value per pixel, not the shape {image.shape}"
        raise ValueError(msg)
    fine = np.kron(image, np.ones((refine, refine), dtype=image.dtype))
    rows, columns = fine.shape
    y, x = np.mgrid[0 : rows + 1, 0 : columns + 1]
    points = np.column_stack([x.ravel(), y.ravel()]) / refine
    node = np.arange(points.shape[0]).reshape(rows + 1, columns + 1)
    a, b = node[:-1, :-1].ravel(), node[:-1, 1:].ravel()
    c, d = node[1:, 1:].ravel(), node[1:, :-1].ravel()
    row, column = np.divmod(np.arange(rows * columns), columns)
    even = ((row + column) % 2 == 0)[:, None]
    first = np.where(even, np.column_stack([a, b, c]), np.column_stack([a, b, d]))
    second = np.where(even, np.column_stack([a, c, d]), np.column_stack([b, c, d]))
    cells = np.stack([first, second], axis=1).reshape(-1, 3)
    phase = np.unique(fine, return_inverse=True)[1].ravel() + 1
    return points, cells, np.repeat(phase, 2)


def write_vtk(
    path: Path,
    points: npt.NDArray[np.float64],
    cells: npt.NDArray[np.int64],
    phase: npt.NDArray[np.int64],
) -> None:
    """Write the triangles as a VTK unstructured grid, in text."""
    lines = ["# vtk DataFile Version 3.0", "segmented image", "ASCII", "DATASET UNSTRUCTURED_GRID"]
    lines.append(f"POINTS {len(points)} double")
    lines += [f"{x:.17g} {y:.17g} 0" for x, y in points.tolist()]
    lines.append(f"CELLS {len(cells)} {4 * len(cells)}")
    lines += [f"3 {a} {b} {c}" for a, b, c in cells.tolist()]
    lines.append(f"CELL_TYPES {len(cells)}")
    lines += ["5"] * len(cells)
    lines += [f"CELL_DATA {len(cells)}", "SCALARS phase int 1", "LOOKUP_TABLE default"]
    lines += [str(p) for p in phase.tolist()]
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def read_image(path: Path) -> npt.NDArray[np.uint8]:
    """Read the values of an image with one channel (black and white, grey, or a palette)."""
    from PIL import Image

    with Image.open(path) as image:
        if len(image.getbands()) != 1:
            msg = f"{path.name} has colours ({image.mode}); save one label per pixel"
            raise ValueError(msg)
        return np.array(image).astype(np.uint8)


def main() -> None:
    """Convert one image."""
    parser = argparse.ArgumentParser(description="Segmented image to a mesh with regions")
    parser.add_argument("image", type=Path)
    parser.add_argument("mesh", type=Path, help="the .vtk file to write")
    parser.add_argument("--refine", type=int, default=1, help="squares per side of a pixel")
    options = parser.parse_args()
    image = read_image(options.image)
    points, cells, phase = triangles(image, options.refine)
    write_vtk(options.mesh, points, cells, phase)
    print(f"{options.mesh}: {len(cells)} triangles, {len(points)} nodes")
    for number, value in enumerate(np.unique(image), start=1):
        share = float((image == value).mean())
        print(f"phase {number}: image value {value}, {100 * share:.2f} % of the area")


if __name__ == "__main__":
    main()
