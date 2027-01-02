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
:class:`Finding` items; what a solved field may not look like is in its :data:`ResultRule`
functions (ADR 0086).
A physics whose field, units and conditions come from the model file (a
user-written PDE, ADR 0026) publishes a :class:`ConfigurablePhysics`, whose
``configure`` turns the model's :class:`EquationBlock` into a
:class:`ConfiguredPhysics` (an interface and an opaque specification).
Periodic conditions are model-level :class:`PeriodicConstraint` objects
(ADR 0052), shared by every physics on the paired boundaries.
Concrete physics (heat transfer, electric currents, solid mechanics, ...) live
in modules, never here, and their weak forms live in each module's
infrastructure (ADR 0008).
"""

from omphys.domain.physics.bodies import Body
from omphys.domain.physics.conditions import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    CarryingVelocity,
    Placement,
    Source,
    SourceType,
)
from omphys.domain.physics.configurable import (
    ConfigurablePhysics,
    Configure,
    ConfiguredPhysics,
    EquationBlock,
    EquationValue,
    PlacedSpecification,
    RecordedSpecification,
    SeparableSpecification,
    ValuedSpecification,
)
from omphys.domain.physics.constraints import (
    Affine,
    PeriodicConstraint,
    Rotation,
    Transform,
    Translation,
)
from omphys.domain.physics.damping import RayleighDamping
from omphys.domain.physics.discretization import (
    DEFAULT_DEGREE,
    Discretization,
    DiscretizationSection,
    SettingsError,
)
from omphys.domain.physics.events import Aggregate, Event, EventTimes, GlobalVariable
from omphys.domain.physics.interface import (
    MATERIAL_TEMPERATURE,
    RESERVED_FIELD_NAMES,
    Dynamics,
    Finding,
    ModelRule,
    PhysicsInterface,
    PhysicsSetup,
    PropertyRule,
    ResultRule,
    SetupRule,
    SetupValue,
    Severity,
    StepRule,
    ValuePath,
    check_initial_value,
    material_temperature_spec,
)
from omphys.domain.physics.options import PhysicsOption
from omphys.domain.physics.parameters import (
    ParameterInput,
    ParameterKind,
    Parameters,
    ParameterSpec,
    ParameterValue,
    check_parameters,
    dependence_listing,
)
from omphys.domain.physics.property_law import LawInput, PropertyLaw
from omphys.domain.physics.result_checks import (
    below_absolute_zero,
    below_zero,
    bounds_of,
    outside_the_data,
    temperatures_above_zero,
)
from omphys.domain.physics.solved import CoarseCells, FieldMeasures, SolvedField
from omphys.domain.physics.state import (
    DEFAULT_COUPLING_TOLERANCE,
    SourceState,
    StateCoupling,
    StateLaw,
    StateScheme,
    StateVariableSpec,
    affine_in,
)
from omphys.domain.physics.variables import (
    RIGID,
    FieldRank,
    FieldVariable,
    InitialCondition,
    InitialTarget,
    components_read,
    divergence_text,
    vector_components,
)

__all__ = [
    "DEFAULT_COUPLING_TOLERANCE",
    "DEFAULT_DEGREE",
    "MATERIAL_TEMPERATURE",
    "RESERVED_FIELD_NAMES",
    "RIGID",
    "Affine",
    "Aggregate",
    "Body",
    "BoundaryCondition",
    "BoundaryConditionKind",
    "BoundaryConditionType",
    "CarryingVelocity",
    "CoarseCells",
    "ConfigurablePhysics",
    "Configure",
    "ConfiguredPhysics",
    "Discretization",
    "DiscretizationSection",
    "Dynamics",
    "EquationBlock",
    "EquationValue",
    "Event",
    "EventTimes",
    "FieldMeasures",
    "FieldRank",
    "FieldVariable",
    "Finding",
    "GlobalVariable",
    "InitialCondition",
    "InitialTarget",
    "LawInput",
    "ModelRule",
    "ParameterInput",
    "ParameterKind",
    "ParameterSpec",
    "ParameterValue",
    "Parameters",
    "PeriodicConstraint",
    "PhysicsInterface",
    "PhysicsOption",
    "PhysicsSetup",
    "PlacedSpecification",
    "Placement",
    "PropertyLaw",
    "PropertyRule",
    "RayleighDamping",
    "RecordedSpecification",
    "ResultRule",
    "Rotation",
    "SeparableSpecification",
    "SettingsError",
    "SetupRule",
    "SetupValue",
    "Severity",
    "SolvedField",
    "Source",
    "SourceState",
    "SourceType",
    "StateCoupling",
    "StateLaw",
    "StateScheme",
    "StateVariableSpec",
    "StepRule",
    "Transform",
    "Translation",
    "ValuePath",
    "ValuedSpecification",
    "affine_in",
    "below_absolute_zero",
    "below_zero",
    "bounds_of",
    "check_initial_value",
    "check_parameters",
    "components_read",
    "dependence_listing",
    "divergence_text",
    "material_temperature_spec",
    "outside_the_data",
    "temperatures_above_zero",
    "vector_components",
]
