"""Study context: what to solve and how to march in time.

A :class:`Study` is a sequence of steps (:class:`Stationary`, :class:`Transient`).
A transient step marches with a fixed step or adaptively (:class:`AdaptiveStepping`,
:class:`StepController`). Eigenvalue steps and parametric sweeps come later.
"""

from omphys.domain.study.adaptive import AdaptiveStepping, StepController, StepStatistics
from omphys.domain.study.settings import (
    CouplingSettings,
    CouplingStrategy,
    LinearSolver,
    SolverSettings,
    TimeScheme,
    TimeSpan,
)
from omphys.domain.study.study import Stationary, Step, Study, Transient

__all__ = [
    "AdaptiveStepping",
    "CouplingSettings",
    "CouplingStrategy",
    "LinearSolver",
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
