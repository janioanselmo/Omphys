r"""A physics with contact interfaces inside a coupled group (ADR 0018, ADR 0020).

A condition of kind ``CONTACT`` (a thermal or electrical contact resistance) breaks
the field of its physics: one function per continuity group, on sub-meshes, solved as
one block system (:mod:`~omphys.infrastructure.fenicsx.blocks`). In a cluster
(:mod:`~omphys.infrastructure.fenicsx.coupled`) the member's field :attr:`u` is that
broken field on the whole mesh, in discontinuous Lagrange elements: what the other
physics and the coupling terms read (cell by cell, or as ``u('+')`` and ``u('-')`` on
an interface) and what relaxation, acceleration and the adaptive steps combine. It is
the state of the member; the groups' functions, the unknowns of its Newton's method,
are its restrictions, taken before each solve and gathered after it. Both transfers are
exact: on the cells of a group the broken field is continuous, of the same degree.

A coupling that writes into the member is asked for its terms once per group, with the
:class:`~omphys.infrastructure.fenicsx.blocks.GroupContext` of that group (whose
``dx`` covers the group only) and its test function; each term goes to that group's row.
Such a physics is solved segregated from the others, not in a monolithic block.
dolfinx and ufl are imported inside the methods.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx.blocks import (
    BrokenField,
    add_forms,
    bcs_by_block,
    block_action,
    contact_interfaces,
    split_blocks,
)
from omphys.infrastructure.fenicsx.context import LinearForms
from omphys.infrastructure.fenicsx.coupled import (
    _Bdf2,
    _Member,
    _pointwise,
    linearised_zero_norms,
    round_off_norms,
)
from omphys.infrastructure.fenicsx.coupling import RolePart
from omphys.infrastructure.fenicsx.level_support import Block
from omphys.infrastructure.fenicsx.nonlinear import NO_ROUND_OFF, NewtonSolver
from omphys.infrastructure.fenicsx.nonlocal_terms import refuse_nonlocal
from omphys.infrastructure.fenicsx.output import BrokenFieldOutput
from omphys.infrastructure.fenicsx.state import state_variables_of
from omphys.infrastructure.fenicsx.state_elimination import StateElimination
from omphys.infrastructure.fenicsx.supports import (
    Piece,
    RigidMotions,
    SupportCheck,
    supports_of_groups,
)


class BrokenMember(_Member):
    """One physics of a cluster whose field jumps across contact interfaces.

    The rows of its residual are its continuity groups' (:attr:`broken`); see the
    module docstring.
    """

    def build(self) -> None:
        """Build the forms of every group and of the contact, on the others' placeholders.

        Raises
        ------
        SimulationError
            For a formulation without ``contact``, state variables, a contact interface that
            separates nothing, or a vector field where
            :meth:`~omphys.domain.model.SimulationModel.broken_vector_refusals` refuses it.
        """
        import numpy as np
        import ufl
        from dolfinx import fem

        for reason in self.context.model.broken_vector_refusals(self.setup, self.step):
            raise SimulationError(reason.removeprefix(f"physics {self.label}: "))
        contact = getattr(self.formulation, "contact", None)
        if contact is None:
            msg = (
                "its FEniCSx formulation does not support conditions that break the field "
                "on an interface"
            )
            raise SimulationError(msg)
        context = self.context
        self.broken = BrokenField(context, contact_interfaces(self.setup))
        groups = self.broken.contexts
        self._share_fields()
        parts = [self.formulation.stationary(group, self.setup) for group in groups]
        name = parts[0].field_name
        self.spaces = [part.space for part in parts]
        self.solutions = [fem.Function(space, name=name) for space in self.spaces]
        self.old_solutions = [fem.Function(space) for space in self.spaces]
        self.tests = [ufl.TestFunction(space) for space in self.spaces]
        self.loads = [part.L for part in parts]
        self.own_matrix = [part.a for part in parts]
        """The bilinear form of each group, without the contact (:meth:`level_blocks`)."""
        self.bcs = bcs_by_block(self.spaces, [bc for part in parts for bc in part.bcs])
        self.row_terms: list[Any] = []
        for group, u in zip(groups, self.solutions, strict=True):
            terms = self.formulation.nonlinear(group, self.setup, u)
            self.row_terms.append(None if terms is None else terms.form)
            if terms is not None:
                self.guess = max(self.guess, terms.guess)
            refuse_nonlocal(self.formulation, group, self.setup, u, "with a contact interface")
            if isinstance(self.step, Transient) and state_variables_of(
                self.formulation, group, self.setup, u
            ):
                msg = "state variables are not available with a field broken on an interface"
                raise SimulationError(msg)
        by_region = {
            region: space
            for group, space in zip(groups, self.spaces, strict=True)
            for region in group.regions()
        }
        coupling = contact(context, self.setup, by_region)
        trials = [ufl.TrialFunction(space) for space in self.spaces]
        coupled = split_blocks(coupling, trials, self.tests)
        size = range(len(parts))
        self.matrix = [
            [add_forms(parts[i].a if i == j else None, coupled[i][j]) for j in size] for i in size
        ]
        self.row_storage: list[Any] = [None for _ in size]
        self.row_mass: list[Any] = [None for _ in size]
        if not self.quasi_static:
            storage_of = getattr(self.formulation, "storage", None)
            for i, (group, u) in enumerate(zip(groups, self.solutions, strict=True)):
                if storage_of is not None:
                    self.row_storage[i] = storage_of(group, self.setup, u)
                if self.row_storage[i] is None:
                    self.row_mass[i] = self.formulation.mass(group, self.setup, self.spaces[i])
            self.storage = next((s for s in self.row_storage if s is not None), None)
        self.row_couplings: list[list[Any]] = [[] for _ in size]
        self.cells = [
            (np.arange(len(parents), dtype=np.int32), parents)
            for parents in self.broken.parent_cells
        ]
        element = self.spaces[0].ufl_element()
        shape = tuple(element.reference_value_shape)
        whole = fem.functionspace(context.mesh, ("DG", element.embedded_superdegree, shape))
        self.u = fem.Function(whole, name=name)
        self.previous = fem.Function(whole)
        self.iterate = fem.Function(whole)
        # The cluster reads the space and the conditions here; the forms are the groups'.
        self.forms = LinearForms(name, whole, None, None, [bc for row in self.bcs for bc in row])

    def level_blocks(self) -> list[Block]:
        """Return the equation of each group without the contacts, which only join them."""
        import ufl

        return [
            Block(
                add_forms(ufl.action(own, u) - load, self.row_terms[i], *self.row_couplings[i]),
                u,
                u.function_space,
                self.bcs[i],
                self.broken.parent_cells[i],
            )
            for i, (own, u, load) in enumerate(
                zip(self.own_matrix, self.solutions, self.loads, strict=True)
            )
        ]

    guess: float = 0.0
    """Newton's starting value: the largest of the groups' nonlinear terms."""

    def _share_fields(self) -> None:
        """Give every group's context what the member's context knows of the other physics."""
        for group in self.broken.contexts:
            group.fields = self.context.fields
            group.state_fields = self.context.state_fields
            group.global_fields = self.context.global_fields
            group.notes = self.context.notes

    def replace(self, mapping: Mapping[Any, Any]) -> None:
        """Replace the placeholders by the members' functions in every group's forms."""
        import ufl

        known = dict(mapping)

        def replaced(form: Any) -> Any:
            return None if form is None else ufl.replace(form, known)

        self.matrix = [[replaced(block) for block in row] for row in self.matrix]
        self.loads = [replaced(form) for form in self.loads]
        self.row_terms = [replaced(form) for form in self.row_terms]
        self.row_storage = [replaced(form) for form in self.row_storage]
        self.row_mass = [replaced(form) for form in self.row_mass]

    def written_parts(self) -> list[tuple[int | None, RolePart]]:
        """One part per group, with the group's context, unknown and test function."""
        self._share_fields()
        return [
            (i, RolePart(self.label, group, self.solutions[i], self.tests[i], self.spaces[i]))
            for i, group in enumerate(self.broken.contexts)
        ]

    def add_coupling(self, form: Any, row: int | None) -> None:
        """Add a coupling term to the residual of a group."""
        assert row is not None
        self.row_couplings[row].append(form)

    def compile(
        self,
        old: Mapping[Any, Any],
        rate: Any,
        old_time: Any,
        theta: Any,
        options: Mapping[str, Any],
        elimination: StateElimination | None = None,
        bdf2: _Bdf2 | None = None,
    ) -> None:
        """Build the residual of every group (as :meth:`_Member.compile`) and the block solver.

        BDF2 is refused before (``SimulationModel.shared_step_refusals``). The member
        carries no state variable, but its forms may read one that is eliminated in another
        physics of the cluster (``elimination``, ADR 0042).
        """
        import ufl

        assert bdf2 is None
        self._share_fields()  # the functions solved, no longer placeholders
        before = dict(zip(self.solutions, self.old_solutions, strict=True))
        levels = {**old, **before, self.context.time: old_time}
        rows = []
        for i, action in enumerate(block_action(self.matrix, self.solutions)):
            spatial = add_forms(action, -self.loads[i], self.row_terms[i], *self.row_couplings[i])
            if self.quasi_static:
                rows.append(spatial)
                continue
            if self.row_storage[i] is not None:
                stored = self.row_storage[i]
                change = rate * (stored - ufl.replace(stored, {**old, **before}))
            else:
                mass = self.row_mass[i]
                change = rate * (
                    ufl.action(mass, self.solutions[i]) - ufl.action(mass, self.old_solutions[i])
                )
            if theta is None:
                rows.append(change + spatial)
            else:
                rows.append(change + theta * spatial + (1 - theta) * ufl.replace(spatial, levels))
        if elimination is not None:
            rows = [elimination.replace(row) for row in rows]
        self.residual = rows
        assert self.forms is not None
        self.newton = NewtonSolver(
            rows,
            self.solutions,
            self.forms.bcs,
            options,
            f"omphys_{self.stem}_",
            self.context.entity_maps,
            [group.dx() for group in self.broken.contexts],
            self.context.mesh,
            pointwise=_pointwise(elimination),
            match_quadrature=self.context.axisymmetric,
        )
        self._diff = None
        self._size = None

    def supports(self, motions: RigidMotions | None) -> SupportCheck | None:
        """Return the check of the supports of every group, the springs between them counted.

        No coupling writes into a broken field a term that depends on the field itself.
        """
        pieces = [
            Piece(space, bcs, cells=parents)
            for space, bcs, (_, parents) in zip(self.spaces, self.bcs, self.cells, strict=True)
        ]
        return supports_of_groups(self.context, motions, pieces, self.matrix)

    def _restrict(self) -> None:
        """Take the groups' functions, at both time levels, from the broken fields."""
        for targets, source in (
            (self.solutions, self.u),
            (self.old_solutions, self.previous),
        ):
            for target, (own, parents) in zip(targets, self.cells, strict=True):
                target.interpolate(source, cells0=parents, cells1=own)
                target.x.scatter_forward()

    def _gather(self) -> None:
        """Put the groups' functions into the broken field."""
        for solution, (own, parents) in zip(self.solutions, self.cells, strict=True):
            self.u.interpolate(solution, cells0=own, cells1=parents)
        self.u.x.scatter_forward()

    @property
    def prescribed(self) -> list[tuple[Any, Sequence[Any]]]:
        """Each group's function, with its Dirichlet conditions."""
        return list(zip(self.solutions, self.bcs, strict=True))

    def start(self, previous: Any, previous_velocity: Any = None) -> None:
        """Fill the field with the start of the step (see :meth:`_Member.start`)."""
        from omphys.infrastructure.fenicsx.backend import _start_broken

        del previous_velocity  # no inertia
        guess = self.guess if self.quasi_static else None
        _start_broken(self.solutions, self.broken, previous, guess)
        for solution in self.solutions:
            solution.x.scatter_forward()
        self._gather()
        if self.quasi_static:
            self.fix()

    def fix(self) -> None:
        """Put the Dirichlet values (at the current time) into the field."""
        self.context.refresh_conditions(start=True)
        self.impose()

    def impose(self) -> None:
        """Put the Dirichlet values as they are into the field."""
        self._restrict()
        for solution, bcs in zip(self.solutions, self.bcs, strict=True):
            for bc in bcs:
                bc.set(solution.x.array)
            solution.x.scatter_forward()
        self._gather()

    def solve(self, relaxation: float) -> None:
        """Solve the block system from the current field, the others frozen; relax the result."""
        assert self.newton is not None
        self.iterate.x.array[:] = self.u.x.array
        if self.context.refresh_conditions():
            self.impose()
        self._restrict()
        self.newton.solve()
        self._gather()
        if relaxation != 1.0:
            self.u.x.array[:] = relaxation * self.u.x.array + (1 - relaxation) * (
                self.iterate.x.array
            )

    def residual_norm(self, at_zero: bool = False, linearised: bool = False) -> float:
        """Norm of the residual of every group (see :meth:`_Member.residual_norm`)."""
        from dolfinx.fem.petsc import assign

        assert self.newton is not None
        self.context.refresh_conditions(start=True)
        self._restrict()
        problem = self.newton.problem
        x = problem.x
        residual = x.duplicate()
        try:
            assign(self.solutions, x)
            if linearised:
                return linearised_zero_norms(problem, x, [x.getLocalSize()])[0]
            if at_zero:
                x.set(0.0)
            problem.solver.computeFunction(x, residual)
            return float(residual.norm())
        finally:
            residual.destroy()
            self._restrict()  # the evaluation may leave its state in the functions

    def round_off(self) -> float:
        """Residual that is round-off of the terms in the field (:meth:`_Member.round_off`)."""
        from dolfinx.fem.petsc import assign

        assert self.newton is not None
        self._restrict()
        problem = self.newton.problem
        try:
            assign(self.solutions, problem.x)
            return round_off_norms(problem, problem.x, [problem.x.getLocalSize()])[0]
        finally:
            self._restrict()

    def is_round_off(self, norm: float) -> bool:
        """Whether ``norm`` may be round-off of the residual (:meth:`_Member.is_round_off`)."""
        from dolfinx.fem.petsc import assign

        assert self.newton is not None
        self._restrict()
        try:
            assign(self.solutions, self.newton.problem.x)
            return not norm > NO_ROUND_OFF * self.newton.change_of_free_values()[0]
        finally:
            self._restrict()

    @property
    def dofs(self) -> int:
        """Unknowns of every group, over the processes."""
        maps = [space.dofmap for space in self.spaces]
        return sum(m.index_map.size_global * m.index_map_bs for m in maps)

    def field_spaces(self) -> dict[str, Any]:
        """Space of the field in one group: the same element in all of them."""
        return {self.field_name: self.spaces[0]}

    def output(self, directory: Path) -> BrokenFieldOutput:
        """Files of the broken field: one per group (XDMF) or on the whole mesh (VTK)."""
        return BrokenFieldOutput(
            directory,
            self.stem,
            self.spaces,
            tuple(str(group[0]) for group in self.broken.groups),
            self.cells,
            self.context.mesh,
            self.field_name,
            self.context.model.output.formats,
        )

    @property
    def written(self) -> Any:
        """What :meth:`output` writes: the groups' functions at the current field."""
        self._restrict()
        return self.solutions

    def quantities(
        self, instant: float | None, flow_instant: float | None
    ) -> list[tuple[str, str, str, float, float | None, tuple[str, str] | None]]:
        """Boundary and interface quantities, as a field solved on its own reports them."""
        from omphys.infrastructure.fenicsx.backend import broken_quantities

        self._restrict()
        return broken_quantities(
            self.context,
            self.setup,
            self.formulation,
            self.broken,
            self.residual,
            self.bcs,
            self.tests,
            self.u,
            instant,
            flow_instant,
        )
