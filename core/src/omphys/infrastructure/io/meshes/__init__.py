"""Readers of meshes written by other programs (ADR 0060): Abaqus input files and VTK grids.

Each reader returns an :class:`~omphys.infrastructure.io.meshes.imported.ImportedMesh`:
points, simplices and named groups, in the file's own unit; the Gmsh adapter of mesh files
takes it from there (``infrastructure/gmsh/imported.py``). A reader takes a declared part of
its format: what it does not know and could change the mesh or the groups is refused with
its line, and what it skips is listed in the report.
"""

from __future__ import annotations

from pathlib import Path

from omphys.infrastructure.io.meshes.imported import ImportedMesh, MeshFileError

ABAQUS_SUFFIXES = (".inp",)
VTK_SUFFIXES = (".vtk", ".vtu")
IMPORTED_SUFFIXES = (*ABAQUS_SUFFIXES, *VTK_SUFFIXES)
"""Files read here; Gmsh reads its own ``.msh``."""


def read_mesh(path: Path, cell_data: str | None = None) -> ImportedMesh:
    """Read a mesh file by its suffix, one of :data:`IMPORTED_SUFFIXES`.

    Parameters
    ----------
    path : Path
        The file.
    cell_data : str, optional
        VTK files only: the cell array whose values are the groups.

    Raises
    ------
    MeshFileError
        If the file cannot be read, or has something that is not understood.
    """
    if path.suffix.lower() in VTK_SUFFIXES:
        from omphys.infrastructure.io.meshes.vtk_grid import read_vtk

        return read_vtk(path, cell_data)
    from omphys.infrastructure.io.meshes.abaqus import parse_abaqus

    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        msg = f"cannot read {path.name}: {error}"
        raise MeshFileError(msg) from error
    return parse_abaqus(text, path.name)


__all__ = ["IMPORTED_SUFFIXES", "VTK_SUFFIXES", "ImportedMesh", "MeshFileError", "read_mesh"]
