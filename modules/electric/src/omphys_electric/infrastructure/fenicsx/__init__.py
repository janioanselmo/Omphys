"""FEniCSx formulation of electric currents.

Translates the declarative ``ELECTRIC_CURRENTS`` description into UFL weak forms.
dolfinx/ufl are imported inside the functions that need them, so the module
installs and its unit tests run without the FEM engine.
"""

from omphys_electric.infrastructure.fenicsx.formulation import (
    ELECTRIC_FENICSX,
    ElectricFenicsxFormulation,
)

__all__ = ["ELECTRIC_FENICSX", "ElectricFenicsxFormulation"]
