"""FEniCSx formulations of the electric module: electric currents and electrostatics.

Translate the declarative ``ELECTRIC_CURRENTS`` and ``ELECTROSTATICS`` descriptions
into UFL weak forms. dolfinx/ufl are imported inside the functions that need them,
so the module installs and its unit tests run without the FEM engine.
"""

from omphys_electric.infrastructure.fenicsx.electrostatics import (
    ELECTROSTATICS_FENICSX,
    ElectrostaticsFenicsxFormulation,
)
from omphys_electric.infrastructure.fenicsx.formulation import (
    ELECTRIC_FENICSX,
    ElectricFenicsxFormulation,
)

__all__ = [
    "ELECTRIC_FENICSX",
    "ELECTROSTATICS_FENICSX",
    "ElectricFenicsxFormulation",
    "ElectrostaticsFenicsxFormulation",
]
