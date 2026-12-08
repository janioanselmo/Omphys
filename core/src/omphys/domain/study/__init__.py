"""Study context: what to solve and how to march in time.

A :class:`Study` is a sequence of steps (:class:`Stationary`, :class:`Transient`).
Eigenvalue steps, adaptive time stepping and parametric sweeps come later.
"""

from omphys.domain.study.settings import (
    CouplingStrategy,
    LinearSolver,
    SolverSettings,
    TimeScheme,
    TimeSpan,
)
from omphys.domain.study.study import Stationary, Step, Study, Transient

__all__ = [
    "CouplingStrategy",
    "LinearSolver",
    "SolverSettings",
    "Stationary",
    "Step",
    "Study",
    "TimeScheme",
    "TimeSpan",
    "Transient",
]
