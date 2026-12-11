"""``GeometryMesher`` adapter that picks the Gmsh builder from ``geometry.source``."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, Protocol

from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.cad import GmshCadMesher
from omphys.infrastructure.gmsh.common import GmshPlan
from omphys.infrastructure.gmsh.meshfile import GmshMeshFileReader
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.infrastructure.gmsh.stl import GmshStlMesher, is_stl


class GmshMesher:
    """Mesh a primitive (``source.primitive``) or a CAD file (``source.cad``), or read a mesh.

    ``source.cad`` naming STL files (``.stl``) goes to the STL mesher; a
    ready-made Gmsh mesh (``source.mesh``) is read as it is. The mesh carries
    ``base_dir`` (the model file's folder), for relative paths in physics settings.
    """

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
    """Return the adapter of the kind of ``geometry.source``: CAD, STL, mesh file or primitive.

    Raises
    ------
    SimulationError
        If the source is missing or names none of them.
    """
    if source is not None and "cad" in source and is_stl(source["cad"]):
        return GmshStlMesher()
    if source is not None and "cad" in source:
        return GmshCadMesher()
    if source is not None and "mesh" in source:
        return GmshMeshFileReader()
    if source is not None and "primitive" in source:
        return GmshPrimitiveMesher()
    msg = (
        "geometry.source is required to build the geometry: "
        "a primitive (primitive: box), a CAD file (cad: part.step or part.stl) "
        "or a Gmsh mesh (mesh: part.msh)"
    )
    raise SimulationError(msg)
