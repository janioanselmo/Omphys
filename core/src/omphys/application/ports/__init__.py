"""Ports: abstract interfaces implemented by infrastructure adapters.

Available: ``ModuleSource``, ``DocumentReader``, ``PhysicsCatalog``,
``MaterialRepository``, ``GeometryMesher``, ``SolverBackend``, ``EigenSolver`` and
``ManifestWriter``.
"""

from omphys.application.ports.catalogs import MaterialRepository, PhysicsCatalog
from omphys.application.ports.documents import (
    DocumentError,
    DocumentReader,
    Location,
    SourceDocument,
)
from omphys.application.ports.eigen import EigenPairs, EigenRequest, EigenSolver
from omphys.application.ports.module_source import DiscoveredModule, ModuleSource
from omphys.application.ports.simulation import (
    BoundaryQuantity,
    FieldSummary,
    GeometryMesher,
    ManifestWriter,
    MeshedGeometry,
    ModeSummary,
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
    "EigenPairs",
    "EigenRequest",
    "EigenSolver",
    "FieldSummary",
    "GeometryMesher",
    "Location",
    "ManifestWriter",
    "MaterialRepository",
    "MeshedGeometry",
    "ModeSummary",
    "ModuleSource",
    "PhysicsCatalog",
    "ProbeSummary",
    "SimulationError",
    "SolveResult",
    "SolverBackend",
    "SourceDocument",
]
