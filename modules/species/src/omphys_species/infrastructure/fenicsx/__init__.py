"""FEniCSx formulation of species transport.

Translates the declarative ``SPECIES_TRANSPORT`` description into UFL weak forms.
dolfinx/ufl are imported inside the functions that need them, so the module
installs and its unit tests run without the FEM engine.
"""

from omphys_species.infrastructure.fenicsx.formulation import (
    SPECIES_FENICSX,
    SpeciesFenicsxFormulation,
)

__all__ = ["SPECIES_FENICSX", "SpeciesFenicsxFormulation"]
