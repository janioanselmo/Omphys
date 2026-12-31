"""``GeometryMesher`` adapter that picks the Gmsh builder from ``geometry.source``."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, Protocol

from omphys.application.ports.progress import NullProgress, ProgressReporter
from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.application.use_cases.mesh_levels import many_cells_warning
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.cad import GmshCadMesher
from omphys.infrastructure.gmsh.common import GmshPlan, build_mesh, model_tags, optimizable
from omphys.infrastructure.gmsh.csg import GmshCsgMesher
from omphys.infrastructure.gmsh.estimate import cells_told_to
from omphys.infrastructure.gmsh.freecad import GmshFreeCadMesher
from omphys.infrastructure.gmsh.locations import SOURCE
from omphys.infrastructure.gmsh.meshfile import GmshMeshFileReader
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.infrastructure.gmsh.quality import mesh_quality
from omphys.infrastructure.gmsh.session import start_gmsh
from omphys.infrastructure.gmsh.stl import GmshStlMesher, is_stl


class GmshMesher:
    """Mesh a primitive, combined shapes, a CAD file or a FreeCAD document, or read a mesh.

    ``source.cad`` naming STL files (``.stl``) goes to the STL mesher; a
    ready-made Gmsh mesh (``source.mesh``) is read as it is. The mesh carries
    ``base_dir`` (the model file's folder), for relative paths in physics settings.

    Parameters
    ----------
    progress : ProgressReporter, optional
        Receives a ``warning`` before the mesh is made, when its sizes ask for very many cells.
        Under MPI only the process that meshes sends it.
    """

    def __init__(self, progress: ProgressReporter | None = None) -> None:
        self._progress = progress if progress is not None else NullProgress()

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        """Build and mesh the geometry.

        Raises
        ------
        SimulationError
            If the source is missing, names neither kind, or cannot be built.
        """
        return replace(self._mesh(model, source, base_dir), base_dir=base_dir)

    def _mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        """Pick the builder and mesh."""

        def tell(cells: int) -> None:
            if many := many_cells_warning(cells, level=model.mesh.level is not None):
                self._progress.emit("warning", {"message": many})

        with cells_told_to(tell):
            return builder_for(source).mesh(model, source, base_dir)


class GmshBuilder(Protocol):
    """A Gmsh adapter of one kind of ``geometry.source``."""

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        """Build, mesh and distribute the geometry (dolfinx)."""
        ...

    def plan(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> GmshPlan:
        """Check the source and return how to build the named geometry in Gmsh."""
        ...


def builder_for(source: Mapping[str, Any] | None) -> GmshBuilder:
    """Return the adapter of the kind of ``geometry.source`` (``cad``, ``freecad``, ``mesh``...).

    Raises
    ------
    SimulationError
        If the source is missing or names none of them.
    """
    if source is not None and "cad" in source and is_stl(source["cad"]):
        return GmshStlMesher()
    if source is not None and "cad" in source:
        return GmshCadMesher()
    if source is not None and "freecad" in source:
        return GmshFreeCadMesher()
    if source is not None and "mesh" in source:
        return GmshMeshFileReader()
    if source is not None and "primitive" in source:
        return GmshPrimitiveMesher()
    if source is not None and "shapes" in source:
        return GmshCsgMesher()
    msg = (
        "geometry.source is required to build the geometry: "
        "a primitive (primitive: box), shapes combined by booleans (shapes: ...), "
        "a CAD file (cad: part.step or part.stl), a FreeCAD document (freecad: part.FCStd) "
        "or a mesh file (mesh: part.msh)"
    )
    raise SimulationError(msg, SOURCE)


class GmshQualityInspector:
    """Mesh a model's geometry with Gmsh alone, as a run does, and measure its cells (RF-04).

    No dolfinx, MPI or PETSc: the mesh is built in this process and dropped.
    """

    def quality(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> Mapping[str, Any]:
        """Return the quality report of :func:`~omphys.infrastructure.gmsh.quality.mesh_quality`.

        With ``mesh.level`` it also has ``level``, the sizes that the level became; and
        ``cuts_nothing``, the shapes that a difference takes away without removing anything.

        Raises
        ------
        SimulationError
            If the source is invalid or cannot be built, or Gmsh is missing.
        """
        plan = builder_for(source).plan(model, source, base_dir)
        try:
            import gmsh
        except (ImportError, OSError) as error:  # OSError: the wheel misses a system library
            name = (error.name if isinstance(error, ImportError) else None) or str(error)
            msg = f"measuring the mesh needs Gmsh ({name} is not installed)"
            raise SimulationError(msg) from error
        region_tags, _, _ = model_tags(model)
        start_gmsh(gmsh)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            try:
                report = build_mesh(gmsh, plan, model)
            except SimulationError:
                raise
            except Exception as error:
                msg = f"Gmsh failed: {error}"
                raise SimulationError(msg) from error
            quality = mesh_quality(
                gmsh,
                plan.dimension,
                region_tags,
                scale=plan.scale,
                optimized=model.mesh.optimize if optimizable(plan) else None,
            )
            return {**quality, **{k: report[k] for k in ("level", "cuts_nothing") if k in report}}
        finally:
            gmsh.finalize()
