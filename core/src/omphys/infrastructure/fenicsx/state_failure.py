"""State variables that may have stopped Newton's method, named in its error (ADR 0042).

Newton's method only says that it did not converge. When it ends the run,
:func:`with_state_faults` looks at the state variables of the model file that the equations read,
and names one only for what is measured in it: a value that is not finite, or one that is negative
between nodes where it is positive (:mod:`~omphys.infrastructure.fenicsx.below_nodes`). It looks at
what is known without the failed solve, and so not at an effect of it: the predictor that the forms
read at the end of the step or, for a variable solved with the field, its values at the start.
A run that does not fail does none of this.

dolfinx, ufl and numpy are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.shared import si_symbol
from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx.below_nodes import BelowNodes, stopped
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.nonlinear import NewtonFailedError
from omphys.infrastructure.fenicsx.user_state import (
    UserStateVariable,
    may_dip,
    read_between,
    read_by,
    user_states,
)

__all__ = ["PhysicsFailedError", "failed_physics", "newton_failed", "with_state_faults"]


class PhysicsFailedError(SimulationError):
    """The solve of some of the physics of a group failed.

    Parameters
    ----------
    message : str
        What happened, with the physics named.
    physics : sequence of str
        Their labels: one that is solved on its own, or all those solved in one system.
    location : tuple, optional
        As in :class:`SimulationError`.
    """

    def __init__(
        self, message: str, physics: Sequence[str], location: tuple[str | int, ...] = ()
    ) -> None:
        super().__init__(message, location)
        self.physics = tuple(physics)


def with_state_faults(error: SimulationError, contexts: Sequence[FenicsxContext]) -> str:
    """Return the message of an error, and the state variables that may explain it (collective).

    Parameters
    ----------
    error : SimulationError
        What stopped the solve. Its message is returned as it is unless Newton's method failed.
    contexts : sequence of FenicsxContext
        Those of the physics solved together, at the time of the failed solve.
    """
    said = str(error)
    if not newton_failed(error):
        return said
    labels = {str(context.setup.label) for context in contexts}
    found = [_fault(v, labels) for context in contexts for v in user_states(context)]
    return ". ".join([said, *(text for text in found if text)])


def failed_physics(error: BaseException | None) -> tuple[str, ...]:
    """Return the labels of the physics whose solve caused the error; none if it does not say."""
    found: tuple[str, ...] = ()
    while error is not None:
        if isinstance(error, PhysicsFailedError | NewtonFailedError) and error.physics:
            found = error.physics
        error = error.__cause__
    return found


def newton_failed(error: BaseException | None) -> bool:
    """Whether Newton's method caused the error, through the ones that add where and when."""
    while error is not None:
        if isinstance(error, NewtonFailedError):
            return True
        error = error.__cause__
    return False


def _fault(variable: UserStateVariable, labels: Iterable[str]) -> str:
    """Say what is wrong with the values of a variable; empty if nothing is or none reads it."""
    if not read_by(variable, labels):
        return ""
    context, spec = variable.context, variable.spec
    time = float(context.time.value)
    value = variable.function
    if isinstance(context.step, Transient):
        if variable.eliminated or variable.keeps_maximum:
            time = variable.recorded
        else:
            value = variable.predicted(context.time)
    physics = str(spec.physics)
    place = _not_finite(variable, value)
    if place is not None:
        return (
            f"State variable {variable.name} (physics {physics}), which the equations read, has a "
            f"value that is not a number (NaN) or is infinite at t = {time:g} s, at {place}. "
            "Look at its rate there: the exponential of a large number, a division by zero (ADR "
            "0042)"
        )
    if not may_dip(spec, variable.degree) or not read_between(variable, labels):
        return ""
    below = variable.below
    if below is None:  # a stationary step looks at nothing by itself
        pure = si_symbol(spec.unit) in ("", "1")
        below = BelowNodes(variable.function.function_space, variable.cells, pure=pure)
    dip = below.foresee(time, value).dip
    return "" if dip is None else stopped(variable.name, physics, variable.unit, dip)


def _not_finite(variable: UserStateVariable, value: Any) -> str | None:
    """Return a node where the UFL ``value`` is not finite, as text (collective)."""
    import numpy as np
    import ufl
    from dolfinx import fem

    context = variable.context
    mesh = context.mesh
    points = variable.function.function_space.element.interpolation_points
    values = fem.Expression(value, points).eval(mesh, variable.cells)
    bad = np.argwhere(~np.isfinite(values.reshape(len(variable.cells), -1)))
    position = fem.Expression(ufl.SpatialCoordinate(mesh), points)  # compiled on every process
    own = None
    if len(bad):
        cell, point = bad[0]
        at = position.eval(mesh, variable.cells[[cell]]).reshape(len(points), -1)[point]
        own = ", ".join(
            f"{name} = {x:.4g} m" for name, x in zip(context.coordinates, at, strict=False)
        )
    return next((text for text in mesh.comm.allgather(own) if text is not None), None)
