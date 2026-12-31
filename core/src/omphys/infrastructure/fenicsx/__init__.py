"""FEniCSx adapter: implements the ``SolverBackend`` port.

Weak forms do not live here: each module publishes a :class:`FenicsxFormulation`
in the ``omphys.fenicsx`` entry-point group, and builds its forms from a
:class:`FenicsxContext` (ADR 0002, 0008, 0013). dolfinx is imported lazily.
"""

from omphys.infrastructure.fenicsx.backend import (
    FORMULATION_ENTRY_POINT_GROUP,
    FenicsxSolverBackend,
    load_formulation,
)
from omphys.infrastructure.fenicsx.combination import Combination
from omphys.infrastructure.fenicsx.components import divergence_note, velocity_read
from omphys.infrastructure.fenicsx.context import (
    BoundaryIntegrand,
    BoundaryQuantities,
    BoundaryReaction,
    Contact,
    DerivedField,
    DerivedFields,
    DiscreteGradient,
    FactoredJacobian,
    FenicsxContext,
    FenicsxFormulation,
    GeometricStiffness,
    LevelReport,
    LinearForms,
    LowRankJacobian,
    ModeQuantities,
    NonlinearTerms,
    Nonlocal,
    NonlocalTerm,
    StateQuantity,
    StateVariable,
    StateVariables,
    Storage,
    StoredEnergy,
)
from omphys.infrastructure.fenicsx.cosimulation import (
    COSIMULATION_ENTRY_POINT_GROUP,
    ExternalFunction,
    ExternalScalar,
    RegionExchange,
    StoppingParticipant,
    TimeWindowParticipant,
    WindowOutcome,
)
from omphys.infrastructure.fenicsx.matrices import MatrixReport
from omphys.infrastructure.fenicsx.near_nullspace import NearNullspaceModes
from omphys.infrastructure.fenicsx.streamline import (
    RATES_MAY_BE_FAR_OFF,
    StreamlineTest,
    largest_on_cells,
    streamline_test,
)
from omphys.infrastructure.fenicsx.supports import RigidMotions, RigidMotionsOf
from omphys.infrastructure.fenicsx.transient import (
    THETA,
    NewtonAlphaStepper,
    NewtonThetaStepper,
    ThetaStepper,
    integrate,
)

__all__ = [
    "COSIMULATION_ENTRY_POINT_GROUP",
    "FORMULATION_ENTRY_POINT_GROUP",
    "RATES_MAY_BE_FAR_OFF",
    "THETA",
    "BoundaryIntegrand",
    "BoundaryQuantities",
    "BoundaryReaction",
    "Combination",
    "Contact",
    "DerivedField",
    "DerivedFields",
    "DiscreteGradient",
    "ExternalFunction",
    "ExternalScalar",
    "FactoredJacobian",
    "FenicsxContext",
    "FenicsxFormulation",
    "FenicsxSolverBackend",
    "GeometricStiffness",
    "LevelReport",
    "LinearForms",
    "LowRankJacobian",
    "MatrixReport",
    "ModeQuantities",
    "NearNullspaceModes",
    "NewtonAlphaStepper",
    "NewtonThetaStepper",
    "NonlinearTerms",
    "Nonlocal",
    "NonlocalTerm",
    "RegionExchange",
    "RigidMotions",
    "RigidMotionsOf",
    "StateQuantity",
    "StateVariable",
    "StateVariables",
    "StoppingParticipant",
    "Storage",
    "StoredEnergy",
    "StreamlineTest",
    "ThetaStepper",
    "TimeWindowParticipant",
    "WindowOutcome",
    "divergence_note",
    "integrate",
    "largest_on_cells",
    "load_formulation",
    "streamline_test",
    "velocity_read",
]
