"""Domain of the solid module: the declarative solid mechanics physics interfaces.

Pure Python: never imports the FEM engine. The weak form lives in
``omphys_solid.infrastructure.fenicsx``.
"""

from omphys_solid.domain.solid_mechanics import (
    ELASTIC_INTERFACE,
    SOLID_MECHANICS,
    SOLID_MECHANICS_PLANE_STRESS,
    components,
)

__all__ = [
    "ELASTIC_INTERFACE",
    "SOLID_MECHANICS",
    "SOLID_MECHANICS_PLANE_STRESS",
    "components",
]
