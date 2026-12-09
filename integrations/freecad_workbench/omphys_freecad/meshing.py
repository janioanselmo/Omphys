"""Write the Gmsh input that meshes the analysis shape with named groups (ADR 0021).

ADR 0021 (answer 4): the add-on meshes the shape itself, with Gmsh, and writes
``mesh.msh`` with one *physical group* per material (a region, dimension 3) and
per supported boundary constraint (a boundary, dimension 2), named as in the
model file (:attr:`omphys_freecad.translator.Translation.groups`). The mesh
settings come from the user's ``Fem::FemMeshGmsh`` object (sizes, algorithms,
optimisation), so the mesh Omphys solves is the one the user asked for.

As FreeCAD's own Gmsh tool (``femmesh/gmshtools.py``) does, the shape is
exported as BREP and merged by a ``.geo`` script; FreeCAD's element numbers
(``Face3``, ``Solid2``) are Gmsh's entity tags for a merged BREP, so the groups
are written with those numbers. Gmsh runs in Omphys's environment (natively,
in WSL2 or in Docker, :func:`omphys_freecad.runner.gmsh_command`): FreeCAD's
Gmsh is not needed, and the Gmsh that meshes is the one Omphys reads with.

Only meshes of first order are written: Omphys raises the element degree on
the solver side (``ElementDegree``).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from omphys_freecad.translator import PhysicalGroup
from omphys_freecad.values import PropertyValueError, magnitude

GEO_FILE = "mesh.geo"
"""The Gmsh script, in the solver's working folder."""

BREP_FILE = "shape.brep"
"""The analysis shape, exported by FreeCAD next to the script."""

ALGORITHMS_2D = {
    "Automatic": 2,
    "MeshAdapt": 1,
    "Delaunay": 5,
    "Frontal": 6,
    "BAMG": 7,
    "DelQuad": 8,
    "Packing Parallelograms": 9,
    "Quasi-structured Quad": 11,
}
"""FreeCAD's ``Algorithm2D`` choices and Gmsh's ``Mesh.Algorithm`` numbers."""

ALGORITHMS_3D = {
    "Automatic": 1,
    "Delaunay": 1,
    "New Delaunay": 2,
    "Frontal": 4,
    "MMG3D": 7,
    "R-tree": 9,
    "HXT": 10,
}
"""FreeCAD's ``Algorithm3D`` choices and Gmsh's ``Mesh.Algorithm3D`` numbers."""

_ELEMENT = re.compile(r"^(?P<kind>Solid|Face)(?P<index>\d+)$")


@dataclass(frozen=True, slots=True)
class MeshSettings:
    """Gmsh settings read from the user's mesh object.

    Parameters
    ----------
    max_size : float, optional
        Largest element size in mm; 0 lets Gmsh choose.
    min_size : float, optional
        Smallest element size in mm.
    algorithm_2d : int, optional
        Gmsh ``Mesh.Algorithm``.
    algorithm_3d : int, optional
        Gmsh ``Mesh.Algorithm3D``.
    optimize : bool, optional
        Gmsh's tetrahedron optimiser (``Mesh.Optimize``).
    optimize_netgen : bool, optional
        Netgen's optimiser (``Mesh.OptimizeNetgen``).
    size_from_curvature : int, optional
        Elements per 2 pi radians of curvature; 0 turns it off.
    threads : int, optional
        Gmsh threads; 0 lets Gmsh choose.
    """

    max_size: float = 0.0
    min_size: float = 0.0
    algorithm_2d: int = 2
    algorithm_3d: int = 1
    optimize: bool = True
    optimize_netgen: bool = False
    size_from_curvature: int = 0
    threads: int = 0


def _length(obj: Any, prop: str, warnings: list[str]) -> float:
    value = getattr(obj, prop, 0.0)
    try:
        return max(magnitude(value, "mm"), 0.0)
    except PropertyValueError as error:
        warnings.append(f"Mesh {prop}: {error}; Gmsh chooses.")
        return 0.0


def mesh_settings(mesh: Any) -> tuple[MeshSettings, list[str]]:
    """Read :class:`MeshSettings` from a ``Fem::FemMeshGmsh`` object.

    Missing properties (a Netgen mesh object, an older FreeCAD) keep the
    defaults. Settings the add-on does not carry over are returned as warnings.

    Returns
    -------
    settings : MeshSettings
        The settings.
    warnings : list of str
        What was ignored.
    """
    warnings: list[str] = []
    label = str(getattr(mesh, "Label", "mesh"))
    kind = str(getattr(getattr(mesh, "Proxy", None), "Type", getattr(mesh, "TypeId", "")))
    if kind and kind != "Fem::FemMeshGmsh":
        warnings.append(
            f"Mesh {label} is a {kind}; Omphys meshes the shape with Gmsh and its default "
            "settings, not with this object's."
        )
    algorithm_2d = str(getattr(mesh, "Algorithm2D", "Automatic"))
    algorithm_3d = str(getattr(mesh, "Algorithm3D", "Automatic"))
    if algorithm_2d not in ALGORITHMS_2D or algorithm_3d not in ALGORITHMS_3D:
        warnings.append(
            f"Mesh {label}: algorithms {algorithm_2d!r}/{algorithm_3d!r} unknown; Automatic used."
        )
    for prop in ("RecombineAll", "Recombine3DAll"):
        if getattr(mesh, prop, False):
            warnings.append(
                f"Mesh {label}: {prop} (quadrilaterals or hexahedra) is ignored; Omphys meshes "
                "with tetrahedra."
            )
    if getattr(mesh, "MeshRegionList", None) or getattr(mesh, "MeshBoundaryLayerList", None):
        warnings.append(
            f"Mesh {label}: mesh regions and boundary layers are not carried over yet."
        )
    curvature = getattr(mesh, "MeshSizeFromCurvature", 0)
    settings = MeshSettings(
        max_size=_length(mesh, "CharacteristicLengthMax", warnings),
        min_size=_length(mesh, "CharacteristicLengthMin", warnings),
        algorithm_2d=ALGORITHMS_2D.get(algorithm_2d, 2),
        algorithm_3d=ALGORITHMS_3D.get(algorithm_3d, 1),
        optimize=bool(getattr(mesh, "OptimizeStd", True)),
        optimize_netgen=bool(getattr(mesh, "OptimizeNetgen", False)),
        size_from_curvature=int(curvature) if isinstance(curvature, int | float) else 0,
    )
    return settings, warnings


def _indices(references: Sequence[tuple[str, str]], kind: str, shape_name: str) -> list[int]:
    found: list[int] = []
    for owner, element in references:
        if shape_name and owner != shape_name:
            msg = (
                f"{owner}.{element} is not on the meshed shape {shape_name}; select the "
                "faces and solids of the mesh object's shape"
            )
            raise ValueError(msg)
        match = _ELEMENT.match(element)
        if match is None or match["kind"] != kind:
            msg = f"{element!r} is not a {kind.lower()} of the meshed shape"
            raise ValueError(msg)
        found.append(int(match["index"]))
    return sorted(set(found))


def _tags(indices: Sequence[int]) -> str:
    return "{" + ", ".join(str(index) for index in indices) + "}"


def geo_script(
    groups: Sequence[PhysicalGroup],
    solid_count: int,
    settings: MeshSettings | None = None,
    *,
    brep_file: str = BREP_FILE,
    mesh_file: str = "mesh.msh",
    shape_name: str = "",
) -> str:
    """Write the ``.geo`` script that meshes the shape and saves ``mesh_file``.

    Parameters
    ----------
    groups : sequence of PhysicalGroup
        The translation's groups: regions (dimension 3) and boundaries (2).
    solid_count : int
        Number of solids of the meshed shape (``len(shape.Solids)``); a region
        marked ``remaining`` takes the solids no other region takes.
    settings : MeshSettings, optional
        From :func:`mesh_settings`; Gmsh's defaults otherwise.
    brep_file, mesh_file : str, optional
        Paths relative to the script.
    shape_name : str, optional
        The ``Name`` of the meshed Part feature; when given, every reference
        must be on it (element numbers belong to one shape).

    Returns
    -------
    str
        The script; ``gmsh mesh.geo -parse_and_exit`` meshes and saves.

    Raises
    ------
    ValueError
        If a group refers to an element that is not a solid or face of the shape
        (or is on another shape), or a solid ends in no region.
    """
    settings = settings or MeshSettings()
    lines = [
        "// Written by the Omphys FreeCAD add-on: the analysis shape with one physical group",
        "// per material (region) and per thermal constraint (boundary), named as in model.yaml.",
        f'Merge "{brep_file}";',
        "",
    ]
    taken: set[int] = set()
    regions: list[tuple[PhysicalGroup, list[int]]] = []
    for group in groups:
        if group.dimension == 3:
            indices = _indices(group.references, "Solid", shape_name)
            taken.update(indices)
            regions.append((group, indices))
    remaining = [index for index in range(1, solid_count + 1) if index not in taken]
    for group, indices in regions:
        if group.remaining:
            indices = sorted({*indices, *remaining})
            remaining = []
        if any(index > solid_count for index in indices):
            msg = f"region {group.name} refers to a solid beyond the shape's {solid_count}"
            raise ValueError(msg)
        lines.append(f'Physical Volume("{group.name}") = {_tags(indices)};')
    if remaining:
        msg = f"solids {remaining} of the shape are in no region (no material)"
        raise ValueError(msg)
    for group in groups:
        if group.dimension == 2:
            faces = _indices(group.references, "Face", shape_name)
            lines.append(f'Physical Surface("{group.name}") = {_tags(faces)};')
    lines += [
        "",
        f"Mesh.CharacteristicLengthMax = {settings.max_size or 1e22:g};",
        f"Mesh.CharacteristicLengthMin = {settings.min_size:g};",
        f"Mesh.MeshSizeFromCurvature = {settings.size_from_curvature};",
        f"Mesh.Algorithm = {settings.algorithm_2d};",
        f"Mesh.Algorithm3D = {settings.algorithm_3d};",
        f"Mesh.Optimize = {int(settings.optimize)};",
        f"Mesh.OptimizeNetgen = {int(settings.optimize_netgen)};",
        "Mesh.ElementOrder = 1;",
        f"General.NumThreads = {settings.threads};",
        "// Only the elements of physical groups, in the format Omphys reads.",
        "Mesh.SaveAll = 0;",
        "Mesh.MshFileVersion = 4.1;",
        "Mesh 3;",
        f'Save "{mesh_file}";',
        "",
    ]
    return "\n".join(lines)


def solid_count(part: Any) -> int:
    """Return the number of solids of a Part feature (``part.Shape.Solids``)."""
    return len(getattr(getattr(part, "Shape", None), "Solids", ()) or ())


def export_brep(part: Any, path: Path) -> None:
    """Export a Part feature's shape, at its global placement, as BREP.

    As ``femmesh.gmshtools.GmshTools.write_part_file``: the shape of the
    feature, moved by its global placement (a body inside a part container).
    """
    shape = part.Shape
    get_placement = getattr(part, "getGlobalPlacement", None)
    if get_placement is not None:
        shape = shape.copy()
        shape.Placement = get_placement()
    shape.exportBrep(str(path))
