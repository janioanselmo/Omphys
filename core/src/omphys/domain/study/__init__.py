"""Study context: what to solve and how to march in time.

A :class:`Study` is a sequence of steps (:class:`Stationary`, :class:`Transient`,
:class:`Eigenfrequency`, :class:`Eigenvalue`, :class:`Buckling`). A transient step
marches with a fixed step or adaptively (:class:`AdaptiveStepping`,
:class:`StepController`); the eigenvalue steps give natural frequencies, decay
rates or buckling load factors and their modes (ADR 0028, ADR 0051).
Parametric sweeps live in :mod:`omphys.domain.sweep` (ADR 0031).
"""

from omphys.domain.study.adaptive import AdaptiveStepping, StepController, StepStatistics
from omphys.domain.study.settings import (
    SEVERAL_FIELDS_SCHEMES,
    BlockSolver,
    CouplingAcceleration,
    CouplingSettings,
    CouplingStrategy,
    EigenSolverSettings,
    FieldSplitSettings,
    FieldSplitType,
    LinearSolver,
    LineSearch,
    SolverSettings,
    TimeScheme,
    TimeSpan,
)
from omphys.domain.study.study import (
    Buckling,
    Eigenfrequency,
    EigenStep,
    Eigenvalue,
    Normalization,
    Prestress,
    Stationary,
    Step,
    Study,
    Transient,
)

__all__ = [
    "SEVERAL_FIELDS_SCHEMES",
    "AdaptiveStepping",
    "BlockSolver",
    "Buckling",
    "CouplingAcceleration",
    "CouplingSettings",
    "CouplingStrategy",
    "EigenSolverSettings",
    "EigenStep",
    "Eigenfrequency",
    "Eigenvalue",
    "FieldSplitSettings",
    "FieldSplitType",
    "LineSearch",
    "LinearSolver",
    "Normalization",
    "Prestress",
    "SolverSettings",
    "Stationary",
    "Step",
    "StepController",
    "StepStatistics",
    "Study",
    "TimeScheme",
    "TimeSpan",
    "Transient",
]
