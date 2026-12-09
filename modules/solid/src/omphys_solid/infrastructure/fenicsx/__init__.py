"""FEniCSx formulation of solid mechanics.

Translates the declarative solid mechanics descriptions into UFL weak forms.
dolfinx/ufl are imported inside the functions that need them, so the module
installs and its unit tests run without the FEM engine.
"""

from omphys_solid.infrastructure.fenicsx.formulation import (
    SOLID_FENICSX,
    SOLID_PLANE_STRESS_FENICSX,
    SolidFenicsxFormulation,
)

__all__ = ["SOLID_FENICSX", "SOLID_PLANE_STRESS_FENICSX", "SolidFenicsxFormulation"]
