"""Readers of meshes written by other programs (ADR 0060): Abaqus, Nastran, VTK and XDMF.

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
NASTRAN_SUFFIXES = (".bdf", ".nas")
VTK_SUFFIXES = (".vtk", ".vtu")
XDMF_SUFFIXES = (".xdmf",)
CELL_DATA_SUFFIXES = (*VTK_SUFFIXES, *XDMF_SUFFIXES)
"""Files whose groups are the values of a cell array, which ``cell_data`` names."""

IMPORTED_SUFFIXES = (*ABAQUS_SUFFIXES, *NASTRAN_SUFFIXES, *CELL_DATA_SUFFIXES)
"""Files read here; Gmsh reads its own ``.msh``."""


def read_mesh(path: Path, cell_data: str | None = None) -> ImportedMesh:
    """Read a mesh file by its suffix, one of :data:`IMPORTED_SUFFIXES`.

    Parameters
    ----------
    path : Path
        The file.
    cell_data : str, optional
        VTK and XDMF files only: the cell array whose values are the groups.

    Raises
    ------
    MeshFileError
        If the file cannot be read, or has something that is not understood.
    """
    if path.suffix.lower() in VTK_SUFFIXES:
        from omphys.infrastructure.io.meshes.vtk_grid import read_vtk

        return read_vtk(path, cell_data)
    if path.suffix.lower() in XDMF_SUFFIXES:
        from omphys.infrastructure.io.meshes.xdmf_grid import read_xdmf

        return read_xdmf(path, cell_data)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        msg = f"cannot read {path.name}: {error}"
        raise MeshFileError(msg) from error
    if path.suffix.lower() in NASTRAN_SUFFIXES:
        from omphys.infrastructure.io.meshes.nastran import parse_nastran

        return parse_nastran(text, path.name)
    from omphys.infrastructure.io.meshes.abaqus import parse_abaqus

    return parse_abaqus(text, path.name)


__all__ = ["IMPORTED_SUFFIXES", "VTK_SUFFIXES", "ImportedMesh", "MeshFileError", "read_mesh"]
