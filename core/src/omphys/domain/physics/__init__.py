"""Physics context: abstractions only.

A module describes its physics declaratively with a :class:`PhysicsInterface`
(field variables, boundary condition types, source types and the material
properties it reads). A model configures it with a :class:`PhysicsSetup`,
which is validated against the interface. Concrete physics (heat transfer,
electric currents, solid mechanics, ...) live in modules, never here, and
their weak forms live in each module's infrastructure (ADR 0008).
"""

from omphys.domain.physics.conditions import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    Source,
    SourceType,
)
from omphys.domain.physics.interface import PhysicsInterface, PhysicsSetup
from omphys.domain.physics.parameters import Parameters, ParameterSpec, check_parameters
from omphys.domain.physics.variables import FieldRank, FieldVariable, InitialCondition

__all__ = [
    "BoundaryCondition",
    "BoundaryConditionKind",
    "BoundaryConditionType",
    "FieldRank",
    "FieldVariable",
    "InitialCondition",
    "ParameterSpec",
    "Parameters",
    "PhysicsInterface",
    "PhysicsSetup",
    "Source",
    "SourceType",
    "check_parameters",
]
