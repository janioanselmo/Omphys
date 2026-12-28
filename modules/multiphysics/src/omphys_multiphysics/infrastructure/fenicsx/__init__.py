"""FEniCSx terms of the couplings.

dolfinx/ufl are imported inside the functions that need them, so the module
installs and its unit tests run without the FEM engine.
"""

from omphys_multiphysics.infrastructure.fenicsx.electromagnetic import (
    ELECTROMAGNETIC_HEATING_FENICSX,
    ElectromagneticHeatingFenicsx,
)
from omphys_multiphysics.infrastructure.fenicsx.joule import (
    JOULE_HEATING_FENICSX,
    JouleHeatingFenicsx,
)
from omphys_multiphysics.infrastructure.fenicsx.thermal import (
    THERMAL_EXPANSION_FENICSX,
    ThermalExpansionFenicsx,
)

__all__ = [
    "ELECTROMAGNETIC_HEATING_FENICSX",
    "JOULE_HEATING_FENICSX",
    "THERMAL_EXPANSION_FENICSX",
    "ElectromagneticHeatingFenicsx",
    "JouleHeatingFenicsx",
    "ThermalExpansionFenicsx",
]
