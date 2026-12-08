"""Newton's method for nonlinear problems, with PETSc SNES.

The backend builds the residual ``F(u; v)`` from a formulation's linear forms
and its :class:`~omphys.infrastructure.fenicsx.context.NonlinearTerms`; the
Jacobian is derived by UFL. dolfinx is imported lazily.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.study import SolverSettings


def newton_options(settings: SolverSettings, linear: Mapping[str, Any]) -> dict[str, Any]:
    """PETSc SNES options: Newton with line search, the study's tolerances and linear solver."""
    return {
        "snes_type": "newtonls",
        "snes_linesearch_type": "bt",
        "snes_rtol": settings.relative_tolerance,
        "snes_atol": settings.absolute_tolerance,
        "snes_max_it": settings.max_iterations,
        **linear,
    }


class NewtonSolver:
    """Solve ``F(u; v) = 0`` for a dolfinx function ``u``, starting from its current value.

    Parameters
    ----------
    residual : Any
        UFL form ``F(u; v)``.
    u : Any
        The unknown; holds the initial guess and receives the solution.
    bcs : sequence
        Dirichlet conditions.
    options : Mapping
        PETSc options (see :func:`newton_options`).
    prefix : str
        PETSc options prefix, unique per solve.
    """

    def __init__(
        self,
        residual: Any,
        u: Any,
        bcs: Sequence[Any],
        options: Mapping[str, Any],
        prefix: str,
    ) -> None:
        """Compile the residual and its Jacobian."""
        from dolfinx.fem.petsc import NonlinearProblem

        self.problem = NonlinearProblem(
            residual, u, bcs=list(bcs), petsc_options=dict(options), petsc_options_prefix=prefix
        )

    def solve(self) -> int:
        """Run Newton's method; return the number of iterations.

        Raises
        ------
        SimulationError
            If it does not converge.
        """
        self.problem.solve()
        snes = self.problem.solver
        reason = snes.getConvergedReason()
        iterations = int(snes.getIterationNumber())
        if reason <= 0:
            msg = (
                f"Newton's method did not converge in {iterations} iterations "
                f"(PETSc reason {reason}); try a smaller time step, a closer initial "
                "value or more iterations (solver.max_iterations)"
            )
            raise SimulationError(msg)
        return iterations
