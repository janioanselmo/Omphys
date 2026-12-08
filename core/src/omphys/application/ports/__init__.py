"""Ports: abstract interfaces implemented by infrastructure adapters.

Available: ``ModuleSource``, ``DocumentReader``, ``PhysicsCatalog``,
``MaterialRepository``, ``GeometryMesher``, ``SolverBackend`` and ``ManifestWriter``.
"""

from omphys.application.ports.catalogs import MaterialRepository, PhysicsCatalog
from omphys.application.ports.documents import (
    DocumentError,
    DocumentReader,
    Location,
    SourceDocument,
)
from omphys.application.ports.module_source import DiscoveredModule, ModuleSource
from omphys.application.ports.simulation import (
    BoundaryQuantity,
    FieldSummary,
    GeometryMesher,
    ManifestWriter,
    MeshedGeometry,
    ProbeSummary,
    SimulationError,
    SolverBackend,
    SolveResult,
)

__all__ = [
    "BoundaryQuantity",
    "DiscoveredModule",
    "DocumentError",
    "DocumentReader",
    "FieldSummary",
    "GeometryMesher",
    "Location",
    "ManifestWriter",
    "MaterialRepository",
    "MeshedGeometry",
    "ModuleSource",
    "PhysicsCatalog",
    "ProbeSummary",
    "SimulationError",
    "SolveResult",
    "SolverBackend",
    "SourceDocument",
]
