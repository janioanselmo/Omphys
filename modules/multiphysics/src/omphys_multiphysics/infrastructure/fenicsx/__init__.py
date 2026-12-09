"""FEniCSx terms of the couplings.

dolfinx/ufl are imported inside the functions that need them, so the module
installs and its unit tests run without the FEM engine.
"""

from omphys_multiphysics.infrastructure.fenicsx.joule import (
    JOULE_HEATING_FENICSX,
    JouleHeatingFenicsx,
)

__all__ = ["JOULE_HEATING_FENICSX", "JouleHeatingFenicsx"]
