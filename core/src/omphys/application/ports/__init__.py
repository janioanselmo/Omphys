"""Ports: abstract interfaces implemented by infrastructure adapters.

Available: ``ModuleSource``, ``DocumentReader``, ``PhysicsCatalog``,
``MaterialRepository``, ``GeometryMesher``, ``SolverBackend``, ``EigenSolver``,
``ManufacturedSolver``, ``ManifestWriter``, ``GeometryPreviewer`` and ``PreviewWriter``.
"""

from omphys.application.ports.catalogs import (
    MaterialRepository,
    PhysicsCatalog,
    TraceableMaterials,
)
from omphys.application.ports.documents import (
    DocumentError,
    DocumentParser,
    DocumentReader,
    Location,
    SourceDocument,
)
from omphys.application.ports.eigen import (
    EigenPairs,
    EigenProblem,
    EigenRequest,
    EigenSolver,
    ModalMass,
    ModeQuantity,
)
from omphys.application.ports.module_source import DiscoveredModule, ModuleSource
from omphys.application.ports.preview import (
    FaceSides,
    GeometryPreview,
    GeometryPreviewer,
    PreviewWriter,
)
from omphys.application.ports.simulation import (
    BoundaryQuantity,
    FieldSummary,
    GeometryMesher,
    ManifestWriter,
    ManufacturedErrors,
    ManufacturedSolver,
    MeshedGeometry,
    ModeSummary,
    ProbeSummary,
    RegionQuantity,
    SimulationError,
    SolverBackend,
    SolveResult,
)

__all__ = [
    "BoundaryQuantity",
    "DiscoveredModule",
    "DocumentError",
    "DocumentParser",
    "DocumentReader",
    "EigenPairs",
    "EigenProblem",
    "EigenRequest",
    "EigenSolver",
    "FaceSides",
    "FieldSummary",
    "GeometryMesher",
    "GeometryPreview",
    "GeometryPreviewer",
    "Location",
    "ManifestWriter",
    "ManufacturedErrors",
    "ManufacturedSolver",
    "MaterialRepository",
    "MeshedGeometry",
    "ModalMass",
    "ModeQuantity",
    "ModeSummary",
    "ModuleSource",
    "PhysicsCatalog",
    "PreviewWriter",
    "ProbeSummary",
    "RegionQuantity",
    "SimulationError",
    "SolveResult",
    "SolverBackend",
    "SourceDocument",
    "TraceableMaterials",
]
