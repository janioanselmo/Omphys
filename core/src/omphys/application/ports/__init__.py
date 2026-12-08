"""Ports: abstract interfaces implemented by infrastructure adapters.

Available: ``ModuleSource``, ``DocumentReader``, ``PhysicsCatalog`` and
``MaterialRepository``.

Planned for phase 1 (see ``docs/explanation/architecture.md``): ``GeometrySource``,
``MeshGenerator``, ``SolverBackend`` and ``ResultWriter``.
"""

from omphys.application.ports.catalogs import MaterialRepository, PhysicsCatalog
from omphys.application.ports.documents import (
    DocumentError,
    DocumentReader,
    Location,
    SourceDocument,
)
from omphys.application.ports.module_source import DiscoveredModule, ModuleSource

__all__ = [
    "DiscoveredModule",
    "DocumentError",
    "DocumentReader",
    "Location",
    "MaterialRepository",
    "ModuleSource",
    "PhysicsCatalog",
    "SourceDocument",
]
