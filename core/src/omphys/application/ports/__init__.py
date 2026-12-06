"""Ports: abstract interfaces implemented by infrastructure adapters.

Available: ``ModuleSource``.

Planned for phase 1 (see ``docs/explanation/architecture.md``): ``GeometrySource``,
``MeshGenerator``, ``SolverBackend``, ``ModelRepository``, ``MaterialRepository``
and ``ResultWriter``.
"""

from omphys.application.ports.module_source import DiscoveredModule, ModuleSource

__all__ = ["DiscoveredModule", "ModuleSource"]
