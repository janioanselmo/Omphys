r"""Time integration of a physics with the θ scheme.

A formulation gives ``a(u, v)``, ``L(v)`` (from ``stationary``) and ``m(u, v)``
(from ``mass``) for :math:`m(\partial_t u, v) + a(u, v) = L(v)`. One step from
:math:`t_n` to :math:`t_{n+1} = t_n + \Delta t` solves

.. math::

    \frac{m(u^{n+1}, v)}{\Delta t} + \theta\, a(u^{n+1}, v)
    = \frac{m(u^n, v)}{\Delta t} - (1 - \theta)\, a(u^n, v)
    + \theta L(v; t_{n+1}) + (1 - \theta) L(v; t_n)

with θ = 1 (backward Euler) or θ = ½ (Crank-Nicolson). The matrix is assembled
once and its factorisation reused; only a shorter last step assembles it again.
Dirichlet data are constant in time for now. dolfinx is imported lazily.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from itertools import pairwise
from types import TracebackType
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.study import TimeScheme, Transient
from omphys.infrastructure.fenicsx.context import FenicsxContext, LinearForms

THETA = {TimeScheme.BACKWARD_EULER: 1.0, TimeScheme.CRANK_NICOLSON: 0.5}
"""Weight of the new time level in each scheme."""

_SAME_STEP = 1e-12


class ThetaStepper:
    """Advance one physics in time; use it as a context manager to free PETSc objects.

    Parameters
    ----------
    forms : LinearForms
        ``a``, ``L`` and the Dirichlet conditions, from the formulation.
    mass : Any
        UFL bilinear form ``m(u, v)``, from the formulation.
    time : Any
        The dolfinx constant that ``L`` uses for the time (``FenicsxContext.time``).
    state : Any
        dolfinx function with :math:`u^n`; each step overwrites it with :math:`u^{n+1}`.
    theta : float
        1 for backward Euler, 0.5 for Crank-Nicolson.
    petsc_options : Mapping
        PETSc options of the linear solver.
    prefix : str
        PETSc options prefix, unique per solve.
    """

    def __init__(
        self,
        forms: LinearForms,
        mass: Any,
        time: Any,
        state: Any,
        theta: float,
        petsc_options: Mapping[str, Any],
        prefix: str,
    ) -> None:
        """Compile the forms and set up the solver."""
        import ufl
        from dolfinx import default_scalar_type, fem
        from dolfinx.fem.petsc import create_vector
        from petsc4py import PETSc

        mesh = forms.space.mesh
        self.time = time
        self.state = state
        self.bcs = forms.bcs
        self.prefix = prefix
        self.options = dict(petsc_options)
        self.rate = fem.Constant(mesh, default_scalar_type(1.0))  # 1/dt, in 1/s
        self.old_time = fem.Constant(mesh, default_scalar_type(0.0))
        rate = self.rate  # UFL multiplies forms by constants but does not divide them
        lhs = rate * mass + theta * forms.a
        rhs = rate * ufl.action(mass, state) + forms.L
        if theta != 1:  # a zero multiple of a form is not allowed in UFL
            old_load = ufl.replace(forms.L, {time: self.old_time})
            rhs = (
                rate * ufl.action(mass, state)
                - (1 - theta) * ufl.action(forms.a, state)
                + theta * forms.L
                + (1 - theta) * old_load
            )
        self.lhs = fem.form(lhs)
        self.rhs = fem.form(rhs)
        self.solution = fem.Function(forms.space)
        self.vector = create_vector(forms.space)
        self.matrix: Any = None
        self.assembled_for: float | None = None
        self.solver = PETSc.KSP().create(mesh.comm)
        self.solver.setOptionsPrefix(prefix)
        options = PETSc.Options()
        for key, value in self.options.items():
            options[f"{prefix}{key}"] = value
        self.solver.setFromOptions()
        for key in self.options:
            del options[f"{prefix}{key}"]

    def __enter__(self) -> ThetaStepper:
        """Return the stepper."""
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Free the PETSc objects."""
        self.close()

    def close(self) -> None:
        """Free the PETSc objects."""
        self.solver.destroy()
        self.vector.destroy()
        if self.matrix is not None:
            self.matrix.destroy()

    def _assemble_matrix(self, dt: float) -> None:
        from dolfinx.fem.petsc import assemble_matrix

        self.rate.value = 1 / dt
        if self.matrix is not None:
            self.matrix.destroy()
        self.matrix = assemble_matrix(self.lhs, bcs=self.bcs)
        self.matrix.assemble()
        self.solver.setOperators(self.matrix)
        self.assembled_for = dt

    def advance(self, new_time: float, dt: float) -> Any:
        """Solve for the state at ``new_time`` (s), one step ``dt`` (s) after the current one.

        Returns
        -------
        Any
            The state function, now holding :math:`u^{n+1}`.

        Raises
        ------
        SimulationError
            If the linear solver does not converge.
        """
        from dolfinx.fem.petsc import apply_lifting, assemble_vector, set_bc
        from petsc4py import PETSc

        if self.assembled_for is None or abs(dt - self.assembled_for) > _SAME_STEP * dt:
            self._assemble_matrix(dt)
        self.old_time.value = new_time - dt
        self.time.value = new_time
        with self.vector.localForm() as local:
            local.set(0.0)
        assemble_vector(self.vector, self.rhs)
        apply_lifting(self.vector, [self.lhs], [self.bcs])
        self.vector.ghostUpdate(addv=PETSc.InsertMode.ADD_VALUES, mode=PETSc.ScatterMode.REVERSE)
        set_bc(self.vector, self.bcs)
        self.solver.solve(self.vector, self.solution.x.petsc_vec)
        reason = self.solver.getConvergedReason()
        if reason < 0:
            msg = f"linear solver did not converge at t = {new_time:g} s (PETSc reason {reason})"
            raise SimulationError(msg)
        self.solution.x.scatter_forward()
        self.state.x.array[:] = self.solution.x.array
        return self.state


def integrate(
    context: FenicsxContext,
    forms: LinearForms,
    mass: Any,
    state: Any,
    step: Transient,
    petsc_options: Mapping[str, Any],
    prefix: str,
    write: Callable[[float, Any], None] | None = None,
) -> Any:
    """Integrate a physics over a transient step, from the initial ``state``.

    Parameters
    ----------
    context : FenicsxContext
        Context of the physics; its ``time`` follows the integration.
    forms, mass
        As in :class:`ThetaStepper`.
    state : Any
        dolfinx function holding the initial value; it ends with the final one.
    step : Transient
        Time span, scheme and output frequency.
    petsc_options : Mapping
        PETSc options of the linear solver.
    prefix : str
        PETSc options prefix, unique per solve.
    write : callable, optional
        Called with ``(time, state)`` at the start, every ``output_every`` steps
        and at the end.

    Returns
    -------
    Any
        ``state``, at the end of the step.
    """
    times = step.span.times
    last = len(times) - 1
    context.time.value = times[0]
    if write is not None:
        write(times[0], state)
    theta = THETA[step.scheme]
    with ThetaStepper(forms, mass, context.time, state, theta, petsc_options, prefix) as stepper:
        for number, (old, new) in enumerate(pairwise(times), start=1):
            stepper.advance(new, new - old)
            if write is not None and (number % step.output_every == 0 or number == last):
                write(new, state)
    return state
