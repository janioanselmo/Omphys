"""Materials context: materials from any field and their properties.

Every property carries a unit, a bibliographic reference and, in the library,
a validity range (RF-07, RNF-04). A value is a constant, a table or an
expression (ADR 0045); anisotropic properties come later (RF-08).
"""

from omphys.domain.materials.material import Material, MaterialId, MaterialLibrary
from omphys.domain.materials.property import (
    ConstantModel,
    ExpressionModel,
    Extrapolation,
    Property,
    PropertyModel,
    TabulatedModel,
    ValidityRange,
)
from omphys.domain.materials.reference import Reference

__all__ = [
    "ConstantModel",
    "ExpressionModel",
    "Extrapolation",
    "Material",
    "MaterialId",
    "MaterialLibrary",
    "Property",
    "PropertyModel",
    "Reference",
    "TabulatedModel",
    "ValidityRange",
]
