r"""Non-local residual terms in Newton's method (ADR 0022, §3).

A formulation with :class:`~omphys.infrastructure.fenicsx.context.NonlocalTerm` items
writes them in its ``nonlinear`` forms through coefficients (dolfinx constants or
functions) that ``update(u)`` computes from the whole field. Two ways to solve:

- **Exact residual, local Jacobian** (option B, the default):
  :func:`install_update` wraps the residual callback of a dolfinx
  ``NonlinearProblem`` so that SNES updates the coefficients from its current
  iterate before every residual evaluation (line search and convergence test
  included). The residual is the exact discrete one, so the converged answer
  is; the Jacobian is UFL's derivative with the coefficients held fixed, which
  makes Newton's method a quasi-Newton method (linear convergence).
- **Lagged** (option A, a fallback): :func:`solve_lagged` keeps the coefficients
  fixed during each Newton solve and repeats update and solve until they change
  by less than the study's relative tolerance (a fixed-point iteration).

Neither knows what the coefficients mean: the physics does (ADR 0022 keeps the
radiosity balance in the heat module). dolfinx and petsc4py are imported
lazily.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx.context import NonlocalTerm


def combined_update(terms: Sequence[NonlocalTerm]) -> Callable[[Any], None]:
    """Return ``update(u)`` calling every term's update, in order."""

    def update(u: Any) -> None:
        for term in terms:
            term.update(u)

    return update


def install_update(problem: Any, u: Any, update: Callable[[Any], None]) -> None:
    """Make SNES call ``update(u)`` at its iterate before every residual evaluation.

    Parameters
    ----------
    problem : dolfinx.fem.petsc.NonlinearProblem
        The problem whose SNES residual callback is wrapped.
    u : Any
        The function (or list of block functions) the forms are written on; it
        receives the iterate before ``update`` runs.
    update : callable
        The coefficients' update.
    """
    from dolfinx.fem.petsc import assign
    from petsc4py import PETSc

    snes = problem.solver
    vector, callback = snes.getFunction()
    function, args, kargs = callback

    def residual(solver: Any, x: Any, b: Any, *extra: Any, **named: Any) -> None:
        x.ghostUpdate(addv=PETSc.InsertMode.INSERT, mode=PETSc.ScatterMode.FORWARD)
        assign(x, u)
        update(u)
        function(solver, x, b, *extra, **named)

    snes.setFunction(residual, vector, args=args, kargs=kargs)


def _values(terms: Sequence[NonlocalTerm]) -> list[Any]:
    """Copy the local values of every coefficient (a constant's value, a function's array)."""
    import numpy as np

    values = []
    for term in terms:
        for c in term.coefficients:
            data = c.x.array if hasattr(c, "x") else c.value
            values.append(np.array(data, dtype=float, copy=True))
    return values


def coefficient_change(before: list[Any], after: list[Any], comm: Any) -> float:
    """Largest change of the coefficients relative to their largest size, over the processes."""
    from mpi4py import MPI

    change = max(
        (float(abs(a - b).max(initial=0.0)) for a, b in zip(after, before, strict=True)), default=0
    )
    size = max((float(abs(a).max(initial=0.0)) for a in after), default=0.0)
    change = comm.allreduce(change, op=MPI.MAX)
    size = comm.allreduce(size, op=MPI.MAX)
    return float(change / size) if size > 0 else float(change)


def solve_lagged(
    solve: Callable[[], int],
    terms: Sequence[NonlocalTerm],
    u: Any,
    tolerance: float,
    max_iterations: int,
    comm: Any,
) -> tuple[int, float]:
    """Iterate ``update`` and the Newton solve until the coefficients settle (option A).

    The coefficients must already be updated at the start of ``u``. Each
    iteration solves with them fixed, updates them from the result and measures
    their change (:func:`coefficient_change`).

    Parameters
    ----------
    solve : callable
        One Newton solve with the coefficients fixed; returns its iterations.
    terms : sequence of NonlocalTerm
        The lagged terms.
    u : Any
        The unknown the terms are updated from.
    tolerance : float
        Largest relative change of the coefficients at convergence.
    max_iterations : int
        Most iterations.
    comm : Any
        The mesh's communicator.

    Returns
    -------
    tuple of (int, float)
        Iterations made and the last relative change.

    Raises
    ------
    SimulationError
        If the coefficients still change by more than ``tolerance`` after
        ``max_iterations`` iterations.
    """
    update = combined_update(terms)
    change = float("inf")
    for iteration in range(1, max_iterations + 1):
        solve()
        before = _values(terms)
        update(u)
        change = coefficient_change(before, _values(terms), comm)
        if change <= tolerance:
            return iteration, change
    names = ", ".join(term.name for term in terms)
    msg = (
        f"the lagged iteration of {names} did not converge in {max_iterations} iterations "
        f"(last relative change {change:.3g}); use the exact residual (the default) or "
        "more iterations (solver.max_iterations)"
    )
    raise SimulationError(msg)


def refuse_nonlocal(formulation: Any, context: Any, setup: Any, u: Any, reason: str) -> None:
    """Raise if the formulation has non-local terms for this setup, which a path cannot solve.

    Raises
    ------
    SimulationError
        Naming the terms and ``reason`` (e.g. ``"in a coupled group (ADR 0018)"``).
    """
    terms_of = getattr(formulation, "nonlocal_terms", None)
    if terms_of is None:
        return
    terms = terms_of(context, setup, u)
    if terms:
        names = ", ".join(term.name for term in terms)
        msg = f"physics {setup.label}: {names} cannot be solved {reason} yet"
        raise SimulationError(msg)
