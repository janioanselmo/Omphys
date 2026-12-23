"""Reader of VTK unstructured grids (``.vtk``, ``.vtu``) through VTK itself.

The groups are the values of an integer array of the cells: group ``3`` has the cells
where the array is 3. VTK has no names for them. A boundary is a group of cells one
dimension lower, in the same grid.

VTK (BSD-3-Clause) comes with PyVista in the engine's environment, and is imported inside
the functions.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from omphys.infrastructure.io.meshes.imported import (
    LINE,
    LINE3,
    TETRAHEDRON,
    TETRAHEDRON10,
    TRIANGLE,
    TRIANGLE6,
    VERTEX,
    Element,
    ImportedMesh,
    MeshFileError,
)

_KINDS = {
    1: VERTEX,
    3: LINE,
    5: TRIANGLE,
    10: TETRAHEDRON,
    21: LINE3,
    22: TRIANGLE6,
    24: TETRAHEDRON10,
}
"""VTK cell types that are simplices of order 1 or 2 (vertices first, then middle nodes)."""

_FLOATS = (10, 11)
"""VTK's numbers for float and double arrays."""


def read_vtk(path: Path, cell_data: str | None = None) -> ImportedMesh:
    """Read an unstructured grid; ``cell_data`` names the array of the groups.

    Without it the grid must have a single integer array on its cells.

    Raises
    ------
    MeshFileError
        If VTK is missing, the file is not an unstructured grid, a cell is of another
        type, or the array of the groups is missing or not clear.
    """
    grid = _read(path)
    values = _group_array(grid, path.name, cell_data)
    mesh = ImportedMesh("VTK unstructured grid")
    for i in range(grid.GetNumberOfPoints()):
        x, y, z = grid.GetPoint(i)
        mesh.points[i] = (float(x), float(y), float(z))
    for i in range(grid.GetNumberOfCells()):
        cell = grid.GetCell(i)
        kind = _KINDS.get(cell.GetCellType())
        if kind is None:
            msg = (
                f"{path.name}: cell {i} is a {cell.GetClassName()}; only points, lines, "
                "triangles and tetrahedra of first or second order are read"
            )
            raise MeshFileError(msg)
        points = cell.GetPointIds()
        nodes = tuple(int(points.GetId(k)) for k in range(points.GetNumberOfIds()))
        mesh.elements[i] = Element(kind, nodes)
        mesh.groups.setdefault(str(int(values.GetTuple1(i))), []).append(i)
    return mesh.check(path.name, *_count(path))


def _read(path: Path) -> Any:
    """Return the file's grid."""
    try:
        from vtkmodules.vtkIOLegacy import vtkUnstructuredGridReader
        from vtkmodules.vtkIOXML import vtkXMLUnstructuredGridReader
    except ImportError as error:
        msg = f"reading {path.name} needs VTK: install it with `pip install vtk` or conda"
        raise MeshFileError(msg) from error
    reader: Any
    if path.suffix.lower() == ".vtu":
        reader = vtkXMLUnstructuredGridReader()
    else:
        reader = vtkUnstructuredGridReader()
        reader.ReadAllScalarsOn()  # by default it reads only the first array
    errors: list[str] = []
    reader.AddObserver("ErrorEvent", lambda *_: errors.append("error"))
    reader.SetFileName(str(path))
    reader.Update()
    grid = reader.GetOutput()
    if errors or grid is None or not grid.GetNumberOfCells():
        msg = f"{path.name} is not a VTK unstructured grid with cells, or it is damaged"
        raise MeshFileError(msg)
    return grid


def _count(path: Path) -> tuple[int, int]:
    """Numbers of points and cells the file itself declares, to check what was read."""
    data = path.read_bytes()
    if path.suffix.lower() == ".vtu":
        pieces = re.findall(rb"<Piece\b[^>]*>", data)
        points, cells = (
            sum(int(n) for p in pieces for n in re.findall(name + rb'\s*=\s*"\s*(\d+)', p))
            for name in (rb"NumberOfPoints", rb"NumberOfCells")
        )
        return points, cells
    counts = []
    for name in (rb"POINTS", rb"CELL_TYPES"):
        found = re.search(rb"^" + name + rb"\s+(\d+)", data, flags=re.MULTILINE | re.IGNORECASE)
        counts.append(int(found.group(1)) if found else 0)
    return counts[0], counts[1]


def _group_array(grid: Any, name: str, wanted: str | None) -> Any:
    """Return the integer cell array that numbers the groups."""
    data = grid.GetCellData()
    arrays = [data.GetArray(i) for i in range(data.GetNumberOfArrays())]
    whole = {
        str(a.GetName()): a
        for a in arrays
        if a is not None
        and a.GetNumberOfComponents() == 1
        and a.GetDataType() not in _FLOATS
        and a.GetName() != "vtkGhostType"
    }
    listed = ", ".join(sorted(whole)) or "(none)"
    if wanted is None and len(whole) == 1:
        return next(iter(whole.values()))
    if wanted is None:
        msg = (
            f"{name}: the groups are the values of an integer array on the cells; name it in "
            f"cell_data (the file has: {listed})"
        )
        raise MeshFileError(msg)
    if wanted not in whole:
        msg = f"{name} has no integer cell array {wanted}; it has: {listed}"
        raise MeshFileError(msg)
    return whole[wanted]
