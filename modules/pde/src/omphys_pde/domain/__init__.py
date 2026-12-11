"""Domain of the PDE module: the coefficient and general forms and ``configure`` (ADR 0026).

Pure Python: never imports the FEM engine. The weak form lives in
``omphys_pde.infrastructure.fenicsx``.
"""

from omphys_pde.domain.coefficient_form import (
    BY_NAME,
    COEFFICIENTS,
    GENERAL,
    PDE,
    TABLES,
    Coefficient,
    CoefficientForm,
    Coefficients,
    CoefficientValue,
    RegionCoefficients,
    configure,
    destination,
    spec_of,
)

__all__ = [
    "BY_NAME",
    "COEFFICIENTS",
    "GENERAL",
    "PDE",
    "TABLES",
    "Coefficient",
    "CoefficientForm",
    "CoefficientValue",
    "Coefficients",
    "RegionCoefficients",
    "configure",
    "destination",
    "spec_of",
]
