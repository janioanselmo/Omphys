"""Physics context: abstractions only.

A module describes its physics declaratively with a :class:`PhysicsInterface`
(field variables, boundary condition types, source types and the material
properties it reads, the element degrees it offers). A model configures it
with a :class:`PhysicsSetup`, which is validated against the interface; its
:class:`Discretization` holds the element degree the model chose (ADR 0017)
and the physics' own numerical settings (:class:`DiscretizationSection`).
Parameter values are constants or, where a parameter allows it
(``varies_in``), expressions and tables (ADR 0015); identifier parameters
take a name (ADR 0022). Rules that need several conditions or the model's
space are :data:`SetupRule` functions of the interface, returning
:class:`Finding` items.
Concrete physics (heat transfer, electric currents, solid mechanics, ...) live
in modules, never here, and their weak forms live in each module's
infrastructure (ADR 0008).
"""

from omphys.domain.physics.conditions import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    Placement,
    Source,
    SourceType,
)
from omphys.domain.physics.damping import RayleighDamping
from omphys.domain.physics.discretization import (
    DEFAULT_DEGREE,
    Discretization,
    DiscretizationSection,
    SettingsError,
)
from omphys.domain.physics.interface import (
    Dynamics,
    Finding,
    PhysicsInterface,
    PhysicsSetup,
    SetupRule,
    SetupValue,
    Severity,
    check_initial_value,
)
from omphys.domain.physics.parameters import (
    ParameterInput,
    ParameterKind,
    Parameters,
    ParameterSpec,
    ParameterValue,
    check_parameters,
    dependence_listing,
)
from omphys.domain.physics.variables import FieldRank, FieldVariable, InitialCondition

__all__ = [
    "DEFAULT_DEGREE",
    "BoundaryCondition",
    "BoundaryConditionKind",
    "BoundaryConditionType",
    "Discretization",
    "DiscretizationSection",
    "Dynamics",
    "FieldRank",
    "FieldVariable",
    "Finding",
    "InitialCondition",
    "ParameterInput",
    "ParameterKind",
    "ParameterSpec",
    "ParameterValue",
    "Parameters",
    "PhysicsInterface",
    "PhysicsSetup",
    "Placement",
    "RayleighDamping",
    "SettingsError",
    "SetupRule",
    "SetupValue",
    "Severity",
    "Source",
    "SourceType",
    "check_initial_value",
    "check_parameters",
    "dependence_listing",
]
