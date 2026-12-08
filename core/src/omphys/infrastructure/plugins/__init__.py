"""Discovery of modules and physics interfaces through Python entry points (ADR 0008, 0012)."""

from omphys.infrastructure.plugins.entry_points import ENTRY_POINT_GROUP, EntryPointModuleSource
from omphys.infrastructure.plugins.physics_catalog import (
    PHYSICS_ENTRY_POINT_GROUP,
    EntryPointPhysicsCatalog,
)

__all__ = [
    "ENTRY_POINT_GROUP",
    "PHYSICS_ENTRY_POINT_GROUP",
    "EntryPointModuleSource",
    "EntryPointPhysicsCatalog",
]
