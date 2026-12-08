"""Physics context: abstractions only.

A module describes its physics declaratively with a :class:`PhysicsInterface`
(field variables, boundary condition types, source types and the material
properties it reads). A model configures it with a :class:`PhysicsSetup`,
which is validated against the interface. Parameter values are constants or,
where a parameter allows it (``varies_in``), expressions and tables (ADR 0015).
Concrete physics (heat transfer, electric currents, solid mechanics, ...) live
in modules, never here, and their weak forms live in each module's
infrastructure (ADR 0008).
"""

from omphys.domain.physics.conditions import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    Source,
    SourceType,
)
from omphys.domain.physics.interface import (
    PhysicsInterface,
    PhysicsSetup,
    SetupValue,
    check_initial_value,
)
from omphys.domain.physics.parameters import (
    Parameters,
    ParameterSpec,
    ParameterValue,
    check_parameters,
    dependence_listing,
)
from omphys.domain.physics.variables import FieldRank, FieldVariable, InitialCondition

__all__ = [
    "BoundaryCondition",
    "BoundaryConditionKind",
    "BoundaryConditionType",
    "FieldRank",
    "FieldVariable",
    "InitialCondition",
    "ParameterSpec",
    "ParameterValue",
    "Parameters",
    "PhysicsInterface",
    "PhysicsSetup",
    "SetupValue",
    "Source",
    "SourceType",
    "check_initial_value",
    "check_parameters",
    "dependence_listing",
]
