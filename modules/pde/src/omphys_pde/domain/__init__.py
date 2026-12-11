"""Domain of the PDE module: the coefficient, general and weak forms and ``configure`` (ADR 0026).

Pure Python: never imports the FEM engine. The UFL forms live in
``omphys_pde.infrastructure.fenicsx``.
"""

from omphys_pde.domain.coefficient_form import (
    BY_NAME,
    COEFFICIENTS,
    GENERAL,
    PDE,
    TABLES,
    WEAK,
    Coefficient,
    CoefficientForm,
    Coefficients,
    CoefficientValue,
    RegionCoefficients,
    configure,
    destination,
    reads_value,
    spec_of,
    weak_destination,
)

__all__ = [
    "BY_NAME",
    "COEFFICIENTS",
    "GENERAL",
    "PDE",
    "TABLES",
    "WEAK",
    "Coefficient",
    "CoefficientForm",
    "CoefficientValue",
    "Coefficients",
    "RegionCoefficients",
    "configure",
    "destination",
    "reads_value",
    "spec_of",
    "weak_destination",
]
