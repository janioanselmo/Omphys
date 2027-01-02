"""Materials context: materials from any field and their properties.

Every property carries a unit, a bibliographic reference and, in the library,
a validity range (RF-07, RNF-04). A value is a constant, a table or an
expression (ADR 0045), or a symmetric tensor given in full or by principal
values and local axes (RF-08, ADR 0048).
"""

from omphys.domain.materials.material import Material, MaterialId, MaterialLibrary
from omphys.domain.materials.property import (
    SINGLE_TEMPERATURE_SLACK,
    ConstantModel,
    ExpressionModel,
    Extrapolation,
    LawUse,
    Property,
    TabulatedModel,
    ValidityRange,
)
from omphys.domain.materials.reference import Reference
from omphys.domain.materials.tensor import (
    PLANE_ORIENTATIONS,
    SPACE_ORIENTATIONS,
    TENSOR_MODELS,
    Angle2D,
    Axes3D,
    EulerZYX,
    Identity,
    Orientation,
    PrincipalModel,
    PropertyModel,
    ScalarModel,
    TensorModel,
    scalar_parts,
    symmetric_eigenvalues,
)

__all__ = [
    "PLANE_ORIENTATIONS",
    "SINGLE_TEMPERATURE_SLACK",
    "SPACE_ORIENTATIONS",
    "TENSOR_MODELS",
    "Angle2D",
    "Axes3D",
    "ConstantModel",
    "EulerZYX",
    "ExpressionModel",
    "Extrapolation",
    "Identity",
    "LawUse",
    "Material",
    "MaterialId",
    "MaterialLibrary",
    "Orientation",
    "PrincipalModel",
    "Property",
    "PropertyModel",
    "Reference",
    "ScalarModel",
    "TabulatedModel",
    "TensorModel",
    "ValidityRange",
    "scalar_parts",
    "symmetric_eigenvalues",
]
