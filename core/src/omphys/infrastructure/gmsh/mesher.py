"""``GeometryMesher`` adapter that picks the Gmsh builder from ``geometry.source``."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.cad import GmshCadMesher
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher


class GmshMesher:
    """Mesh a primitive (``source.primitive``) or a CAD file (``source.cad``) with Gmsh."""

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        """Build and mesh the geometry.

        Raises
        ------
        SimulationError
            If the source is missing, names neither kind, or cannot be built.
        """
        if source is not None and "cad" in source:
            return GmshCadMesher().mesh(model, source, base_dir)
        if source is not None and "primitive" in source:
            return GmshPrimitiveMesher().mesh(model, source, base_dir)
        msg = (
            "geometry.source is required to build the geometry: "
            "a primitive (primitive: box) or a CAD file (cad: part.step)"
        )
        raise SimulationError(msg)
