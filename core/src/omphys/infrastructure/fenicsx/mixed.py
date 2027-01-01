r"""The field of a physics solved with a mixed element, seen as a field of its own (ADR 0037).

A formulation may solve its field together with auxiliary unknowns in one mixed
function space, e.g. the displacement and the pressure of an incompressible
solid (Taylor-Hood P2-P1): its :class:`~omphys.infrastructure.fenicsx.context.LinearForms`
then names the sub-space of the field (``primary``). The backend solves the
mixed problem as any other (one function, one matrix, the same Newton's
method) and uses a :class:`FieldView` wherever it reads "the field": what it
writes, samples, summarises and checks against material tables is the primary
part, collapsed onto its own space; the reactions are those of the primary
part's equations. The auxiliary unknowns are reported by the formulation, as
derived fields. For a space that is not mixed the view is the identity.

The consistent reactions (:mod:`omphys.infrastructure.fenicsx.reaction`) need
the residual tested with the shape functions of the field only. For a mixed
test function :math:`(\mathbf{v}, q)` the view replaces it by
:math:`(\hat{\mathbf{v}}, 0)`, :math:`\hat{\mathbf{v}}` a test function of the
collapsed space: the residual of the momentum equations alone (the constraint
rows tested with :math:`q` drop out). The Dirichlet conditions are mapped to
the degrees of freedom of the collapsed space.

**With inertia** (generalized-alpha, ADR 0028) the two kinds of rows are balanced at different
instants (:class:`MixedSteps`): the equations of the field at :math:`t_{n+1-\alpha_f}`, with
the auxiliary unknown weighted as the field, and the constraint at the end of the step, so
that it does not drift. The auxiliary unknown has neither inertia nor rate, and its start is
found with the initial acceleration. dolfinx is imported inside the methods.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx.krylov import prepare_linear_solver

if TYPE_CHECKING:
    from omphys.domain.study import Transient
    from omphys.infrastructure.fenicsx.free_level import FreeLevel

ROUNDS = 3
"""Solves for the initial acceleration, each followed by a correction of the initial values."""

ADAPTIVE_START = 0.1
"""First step the start is found for, of the one given, when the steps adapt: an attempt that is
too long is made again shorter, but not the start."""

FILTERS = 3
"""Times the incompatible part of an initial velocity is filtered (:class:`MixedSteps`)."""


@dataclass(frozen=True, slots=True)
class _CollapsedCondition:
    """A Dirichlet condition's degrees of freedom in the collapsed space (``dof_indices``)."""

    dofs: Any

    def dof_indices(self) -> tuple[Any, int]:
        """Return the local degrees of freedom (unrolled) and their number, as dolfinx does."""
        return self.dofs, len(self.dofs)


class FieldView:
    """The primary field of a (possibly mixed) solution.

    Parameters
    ----------
    space : Any
        dolfinx function space of the solution (``LinearForms.space``).
    primary : int or None
        Sub-space of the field in a mixed space; ``None`` when ``space`` is the
        field's own space (the view is then the identity).
    name : str
        Name of the field (``LinearForms.field_name``), given to the functions
        the view returns.
    """

    def __init__(self, space: Any, primary: int | None, name: str) -> None:
        """Collapse the primary sub-space, if any, and keep its map into the mixed space."""
        import numpy as np

        self.mixed = primary is not None
        self.parent = space
        self.primary = primary
        self.name = name
        if primary is None:
            self.space = space
            self._map: Any = None
            self._shown: Any = None
            return
        from dolfinx import fem

        collapsed, dofs = space.sub(primary).collapse()
        self.space = collapsed
        self._map = np.asarray(dofs, dtype=np.int64).reshape(-1)
        self._shown = fem.Function(collapsed, name=name)

    @classmethod
    def whole(cls, function: Any) -> FieldView:
        """Return the view of a function that is the field."""
        return cls(function.function_space, None, function.name)

    def of(self, state: Any) -> Any:
        """Return the field of ``state``: itself, or its primary part (one reused function).

        The values are copied, ghosts included, so the result is ready to write
        or evaluate; it changes with the next call.
        """
        if not self.mixed:
            return state
        self._shown.x.array[:] = state.x.array[self._map]
        return self._shown

    @property
    def dofs(self) -> Any:
        """Local unknowns of a mixed solution that are the field's, as its own space has them."""
        return self._map

    def put(self, field: Any, state: Any) -> None:
        """Copy a function of the collapsed space into the primary part of ``state``."""
        if not self.mixed:
            state.x.array[:] = field.x.array
            return
        state.x.array[self._map] = field.x.array

    def owned(self, size: int) -> Any:
        """Return which of the ``size`` unknowns this process owns are the field's (booleans)."""
        import numpy as np

        primary = np.full(size, not self.mixed)
        if self.mixed:
            primary[self._map[self._map < size]] = True
        return primary

    def residual(self, residual: Any) -> Any:
        """Return the residual tested with the field's shape functions only (module docstring)."""
        if not self.mixed:
            return residual
        import ufl

        [test] = residual.arguments()
        v = ufl.TestFunction(self.space)
        parts = ufl.split(test)
        values: list[Any] = []
        for index, part in enumerate(parts):
            size = 1
            for extent in part.ufl_shape:
                size *= extent
            if index != self.primary:
                values.extend([0] * size)
            elif v.ufl_shape:
                values.extend(v[i] for i in range(size))
            else:
                values.append(v)
        return ufl.replace(residual, {test: ufl.as_vector(values)})

    def conditions(self, bcs: list[Any]) -> list[Any]:
        """Return the Dirichlet conditions on the primary part, by collapsed degrees of freedom."""
        if not self.mixed:
            return bcs
        import numpy as np

        index_map = self.parent.dofmap.index_map
        size = (index_map.size_local + index_map.num_ghosts) * self.parent.dofmap.index_map_bs
        inverse = np.full(size, -1, dtype=np.int64)
        inverse[self._map] = np.arange(self._map.size)
        mapped = []
        for bc in bcs:
            local = inverse[np.asarray(bc.dof_indices()[0], dtype=np.int64)]
            mapped.append(_CollapsedCondition(local[local >= 0].astype(np.int32)))
        return mapped


def first_step(step: Transient) -> float:
    """Return the time step, in s, that the start of an integration is found for."""
    given = step.span.step.si_value
    return given if step.adaptive is None else ADAPTIVE_START * given


def carry(previous: Any, state: Any) -> None:
    """Fill ``state`` with the result of a previous step, part by part in a mixed space.

    dolfinx does not interpolate a function of a mixed space whole.
    """
    if not state.function_space.ufl_element().is_mixed:
        state.interpolate(previous)
        return
    for index in range(state.function_space.num_sub_spaces):
        state.sub(index).interpolate(previous.sub(index).collapse())
    state.x.scatter_forward()


class MixedSteps:
    r"""What a generalized-alpha step needs of a mixed space (ADR 0028, ADR 0037).

    With :math:`A(u) + B^T p = F` the equations of the field and :math:`B u + C p = g` the
    constraint, :math:`C` zero for an incompressible material.

    **The rows.** The steppers balance everything at the generalized midpoint;
    :meth:`split` keeps that for the equations of the field and takes the constraint at
    :math:`t_{n+1}`: at the midpoint, what a start leaves in it would come back with a changed
    sign at each step.

    **The start** (:meth:`start`) gives the initial acceleration and :math:`p_0` together,

    .. math::

        M a_0 + B^T p_0 = F - A(u_0) - C_v v_0, \qquad
        B a_0 + \frac{C}{\tau^2} p_0 = \frac{g - B u_0}{\tau^2}, \qquad
        \tau^2 = \beta \Delta t^2.

    Where the step resolves the pressure waves, :math:`p_0` is that of the constraint, to
    :math:`O(\Delta t^2)`; where it does not, up to :math:`C = 0`, it is the pressure that
    keeps the acceleration compatible, without waves that no step follows. What is left of the
    constraint corrects :math:`u_0`, with :math:`M + \tau^2 A` in the place of :math:`M`, and the
    acceleration is found again (:data:`ROUNDS`): a displacement interpolated by the user is
    compatible only up to the mesh. Without :math:`A` the correction would strain a stiff part next
    to a soft one, and the forces of that strain grow with its stiffness.

    The initial velocity loses the part :math:`B v_0` that the step cannot follow as waves:
    a factor :math:`(1 + (h / c \Delta t)^2)^{-1}` of it, for the speed :math:`c` of the pressure
    waves and a cell :math:`h`, to the power :data:`FILTERS`.
    Values in equilibrium are left as they are. A nonlinear constraint adds its second rate at
    :math:`v_0` to the second equation; that of what a coupling writes is not known, so the
    first steps damp the pressure it gives. The acceleration of prescribed values that
    move (:meth:`prescribe`) is their own over the first step: started at zero, the pressure
    of an incompressible material would ring from it.

    Parameters
    ----------
    space : Any
        The mixed function space.
    primary : int
        Sub-space of the field.
    first : float
        First time step, in s (:func:`first_step`).
    level : FreeLevel, optional
        Finds the constant of the auxiliary unknown, if the problem leaves one free.
    """

    def __init__(
        self, space: Any, primary: int, first: float, level: FreeLevel | None = None
    ) -> None:
        """Find the auxiliary unknowns."""
        import numpy as np

        self.space = space
        self.primary = primary
        self.first = first
        self.level = level
        dofmap = space.dofmap
        self.owned = dofmap.index_map.size_local * dofmap.index_map_bs
        field = np.zeros(self.owned + dofmap.index_map.num_ghosts * dofmap.index_map_bs, bool)
        field[np.asarray(space.sub(primary).collapse()[1]).reshape(-1)] = True
        self.auxiliary = np.flatnonzero(~field)
        """Local degrees of freedom of the auxiliary unknowns, ghosts included."""

    def _keep(self, argument: Any, *, field: bool) -> Any:
        """Return an argument with only its field, or only its auxiliary unknowns."""
        import numpy as np
        import ufl

        values: list[Any] = []
        for index, part in enumerate(ufl.split(argument)):
            parts = [part[i] for i in np.ndindex(*part.ufl_shape)] if part.ufl_shape else [part]
            values += parts if (index == self.primary) is field else [0] * len(parts)
        return ufl.as_vector(values)

    def field_rows(self, form: Any) -> Any:
        """Return the equations of the field in a form."""
        return self._part(form, 0, field=True)

    def constraint(self, form: Any) -> Any:
        """Return the equations of the auxiliary unknown in a form."""
        return self._part(form, 0, field=False)

    def _part(self, form: Any, number: int, *, field: bool) -> Any:
        """Return a form with only a part of its test (0) or trial (1) function."""
        import ufl

        argument = next(a for a in form.arguments() if a.number() == number)
        return ufl.replace(form, {argument: self._keep(argument, field=field)})

    def split(self, middle: Any, end: Any) -> Any:
        """Return the equations of the field of ``middle`` with the constraint of ``end``."""
        return self.field_rows(middle) + self.constraint(end)

    def clear(self, *functions: Any) -> None:
        """Take the auxiliary part out of rates, which only the field has."""
        self.clear_arrays(*(function.x.array for function in functions))

    def clear_arrays(self, *rates: Any) -> None:
        """Do as :meth:`clear` with the local values of some rates."""
        for values in rates:
            values[self.auxiliary] = 0.0

    def conditions(self, bcs: Sequence[Any]) -> list[Any]:
        """Return the Dirichlet conditions of the field, which do the work of reactions."""
        import numpy as np

        kept = []
        for bc in bcs:
            dofs = np.asarray(bc.dof_indices()[0])
            kept.append(_CollapsedCondition(np.setdiff1d(dofs, self.auxiliary)))
        return kept

    def measured(self, values: Any) -> Any:
        """Return a copy of the owned ``values`` without those of the auxiliary unknown."""
        kept = values[: self.owned].copy()
        kept[self.auxiliary[self.auxiliary < self.owned]] = 0.0
        return kept

    def hold(self, state: Any) -> None:
        """Keep, in the next solve, the free constant of ``state``."""
        if self.level is not None:
            self.level.hold(state)

    def settle(self, state: Any) -> None:
        """Set the free constant of the solution."""
        if self.level is not None:
            self.level.settle(state)

    def prescribe(
        self,
        velocity: Any,
        acceleration: Any,
        bcs: Sequence[Any],
        time: Any,
        update: Callable[[], None] | None,
    ) -> None:
        r"""Fill the acceleration of the prescribed values, before :meth:`start`.

        :math:`2 (g(t_0 + \Delta t) - g(t_0) - \Delta t v_0) / \Delta t^2`, to
        :math:`O(\Delta t)`; ``update`` evaluates the conditions at the constant ``time``.
        """
        import numpy as np

        if update is None:
            return
        now = float(time.value)
        change = acceleration.x.array
        time.value = now + self.first
        update()
        for bc in bcs:
            bc.set(change)
        time.value = now
        update()
        start = change.copy()
        for bc in bcs:
            bc.set(start)
        moved = self.conditions(bcs)
        fixed = np.unique(np.concatenate([bc.dof_indices()[0] for bc in moved]))
        change[fixed] -= start[fixed] + self.first * velocity.x.array[fixed]
        change[fixed] *= 2 / self.first**2

    def start(
        self,
        mass: Any,
        load: Any,
        unknown: Any,
        velocity: Any,
        acceleration: Any,
        bcs: Sequence[Any],
        options: Mapping[str, Any],
        prefix: str,
        beta: float,
        maps: Any = None,
    ) -> None:
        """Fill the acceleration and the auxiliary unknown (class docstring).

        Parameters
        ----------
        mass : Any
            Bilinear form of the inertia.
        load : Any
            Minus the residual without inertia, damping included, built on ``unknown``.
        unknown, velocity, acceleration : Any
            Functions of the mixed space, with the initial values; those of the acceleration
            are the prescribed ones (:meth:`prescribe`).
        bcs : sequence
            The Dirichlet conditions.
        options, prefix
            PETSc options of the linear solver.
        beta : float
            Newmark's.
        maps : optional
            Entity maps of the forms.

        Raises
        ------
        SimulationError
            If the linear solver does not converge.
        """
        import numpy as np
        import ufl
        from dolfinx import default_scalar_type, fem
        from mpi4py import MPI

        self.hold(unknown)
        self.clear(velocity)
        tangent = ufl.derivative(-load, unknown, ufl.TrialFunction(self.space))
        inverse = 1 / (beta * self.first**2)  # 1/tau^2
        scale = fem.Constant(self.space.mesh, default_scalar_type(inverse))
        coupling = self._part(self.constraint(tangent), 1, field=True)  # B
        pressing = self._part(tangent, 1, field=False)  # B^T and C
        matrix = mass + self.field_rows(pressing) + scale * self.constraint(pressing) + coupling
        stiff = matrix + 1 / scale * self.field_rows(self._part(tangent, 1, field=True))
        saddle = _Saddle(self.space, fem.form(matrix, entity_maps=maps), bcs, options, prefix)
        correcting = None
        moving = fem.Function(self.space)
        try:
            comm = self.space.mesh.comm
            if comm.allreduce(bool(np.any(velocity.x.array)), op=MPI.LOR):
                found = velocity.x.array.copy()
                rate = fem.form(ufl.action(coupling, moving), entity_maps=maps)
                for _ in range(FILTERS):
                    moving.x.array[:] = found
                    self.clear(moving)
                    found = saddle.solve(rate)
                velocity.x.array[:] -= found
                self.clear(velocity)
            curved = self.constraint(load)  # the second rate of a nonlinear constraint
            for _ in range(2):
                curved = ufl.derivative(curved, unknown, velocity)
            rest = self.field_rows(load) + scale * self.constraint(load) + curved
            pulled = fem.Function(self.space)  # by the prescribed accelerations
            pulled.x.array[:] = acceleration.x.array
            self.clear(pulled)
            every = fem.form(rest - ufl.action(matrix, pulled), entity_maps=maps)
            left = fem.form(self.constraint(load), entity_maps=maps)
            correcting = _Saddle(
                self.space, fem.form(stiff, entity_maps=maps), bcs, options, prefix
            )
            for _ in range(ROUNDS):
                unknown.x.array[self.auxiliary] = 0.0
                acceleration.x.array[:] = saddle.solve(every)
                unknown.x.array[self.auxiliary] = acceleration.x.array[self.auxiliary]
                found = correcting.solve(left)
                found[self.auxiliary] *= inverse
                unknown.x.array[:] += found
            acceleration.x.array[:] += pulled.x.array
            self.clear(acceleration)
        finally:
            saddle.close()
            if correcting is not None:
                correcting.close()
        self.settle(unknown)


class _Saddle:
    """A matrix of :meth:`MixedSteps.start`, factorised once, zero at the prescribed values."""

    def __init__(
        self, space: Any, matrix: Any, bcs: Sequence[Any], options: Mapping[str, Any], prefix: str
    ) -> None:
        from dolfinx.fem.petsc import assemble_matrix
        from petsc4py import PETSc

        self.space, self.bcs = space, list(bcs)
        self.matrix = assemble_matrix(matrix, bcs=self.bcs)
        self.matrix.assemble()
        self.solver = PETSc.KSP().create(space.mesh.comm)
        self.solver.setOptionsPrefix(prefix)
        settings = PETSc.Options()
        for key, value in options.items():
            settings[f"{prefix}{key}"] = value
        self.solver.setFromOptions()
        for key in options:
            del settings[f"{prefix}{key}"]
        self.solver.setOperators(self.matrix)
        prepare_linear_solver(self.solver)

    def solve(self, load: Any) -> Any:
        """Return the solution for a compiled linear form, ghosts included."""
        from dolfinx import fem
        from dolfinx.fem.petsc import assemble_vector, assign, create_vector
        from petsc4py import PETSc

        vector = create_vector(self.space)
        solution = vector.duplicate()
        try:
            with vector.localForm() as local:
                local.set(0.0)
            assemble_vector(vector, load)
            vector.ghostUpdate(addv=PETSc.InsertMode.ADD_VALUES, mode=PETSc.ScatterMode.REVERSE)
            with vector.localForm() as local:
                for bc in self.bcs:
                    local.array[bc.dof_indices()[0]] = 0.0
            self.solver.solve(vector, solution)
            reason = self.solver.getConvergedReason()
            if reason < 0:
                msg = f"the initial acceleration did not converge (PETSc reason {reason})"
                raise SimulationError(msg)
            solution.ghostUpdate(addv=PETSc.InsertMode.INSERT, mode=PETSc.ScatterMode.FORWARD)
            result = fem.Function(self.space)
            assign(solution, result)
            result.x.scatter_forward()
            return result.x.array.copy()
        finally:
            vector.destroy()
            solution.destroy()

    def close(self) -> None:
        """Free the PETSc objects."""
        self.solver.destroy()
        self.matrix.destroy()
