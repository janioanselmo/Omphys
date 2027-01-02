r"""A physics with several fields inside a coupled group (ADR 0018, ADR 0033).

The flow of a fluid whose buoyancy or viscosity depends on the temperature it carries:
its velocity and its pressure are one member of a segregated group
(:mod:`~omphys.infrastructure.fenicsx.coupled`), solved together by the Newton's method of
:mod:`~omphys.infrastructure.fenicsx.fields`, the other members held. In a
stationary step the first solve starts from the linear part of the equations (Stokes
flow), as when such a physics is solved on its own, unless an earlier step gave its fields;
the next ones from the last solution.

What the loop sees of it:

- **Its fields.** :attr:`FieldsMember.u` is the first one; the others are read by name too,
  and written with the files of the first.
- **Residual.** That of the *evolving* fields' rows (the momentum equations), relative to the
  size of their terms (forces, stress and pressure). The residual at zero fields, the scale of
  the other physics, may be nothing: a buoyancy where the loop starts from a uniform
  temperature. For the same reason only an ``absolute_tolerance`` that the step gives counts:
  forces in a small model are far below the default in SI units. An algebraic field (a
  pressure) has linear rows, solved to round-off with the others, in another unit.
- **Change.** That of the evolving fields. The algebraic ones follow from them and enter
  the momentum equations, so the residual judges them. A change is none when the forces it
  causes (:math:`a_{ii}(\delta u_i, \cdot)`) are round-off of the terms of its row: the
  velocity of a fluid at rest is noise, whose relative change never falls.
- **Relaxation** applies to every field; **Aitken's and Anderson's mixing** to the first
  only: the pressure of a sweep does not depend on that of the last one.

**Transient steps** take the equations of
:mod:`~omphys.infrastructure.fenicsx.fields_transient`: backward Euler or BDF2 for the
evolving fields, every other term at the new instant, and a start made consistent
(:meth:`FieldsMember.make_consistent`, :meth:`FieldsMember.keep_algebraic`). The size of the
terms of a row, the scale of its residual, then includes those of the time derivative.

A physics without a time derivative (``quasi_static``: a wave at one frequency, whose material
reads the temperature) is solved at every instant as in a stationary step: no initial values, and
nothing to make consistent.

**Periodic conditions** (ADR 0052) are eliminated from the block system, as when the physics is
solved on its own (:mod:`~omphys.infrastructure.fenicsx.elimination`). The fields that the others
read are always complete (:meth:`FieldsMember.tie`), and the residual is that of the system
solved. A monolithic group does not take them.

**In a monolithic group** the same measures judge the fields at each iteration of one Newton's
method for all the members (:mod:`~omphys.infrastructure.fenicsx.fields_block`).

What a group does not take:
:meth:`~omphys.domain.model.SimulationModel.coupled_fields_refusal`, and
:meth:`~omphys.domain.model.SimulationModel.shared_step_refusals` for a transient step.
dolfinx and ufl are imported inside the methods.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from omphys.domain.physics import FieldRank
from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx.blocks import bcs_by_block, block_norms
from omphys.infrastructure.fenicsx.context import LinearForms
from omphys.infrastructure.fenicsx.coupled import _Bdf2, _Member, _placeholder, _pointwise
from omphys.infrastructure.fenicsx.elimination import BlockElimination, block_elimination
from omphys.infrastructure.fenicsx.fields import (
    MOVED,
    ROUND_OFF,
    BoundaryValues,
    FieldControl,
    FieldForms,
    FieldRecord,
    accept_line_search_stop,
    check_fields,
    field_key,
    load_norm,
    solve_linear_part,
    start_note,
    stationary_newton,
    stationary_residuals,
    term_norms,
)
from omphys.infrastructure.fenicsx.fields_transient import project_fields, stepping_forms
from omphys.infrastructure.fenicsx.nonlinear import ADVICE, MAX_PSEUDO_STEPS
from omphys.infrastructure.fenicsx.probes import ProbePoints
from omphys.infrastructure.fenicsx.saddle import SaddleSolver, without_linear_options
from omphys.infrastructure.fenicsx.state_elimination import StateElimination

_TINY = 1e-300


class FieldsMember(_Member):
    """One physics of a cluster that solves several fields (see the module docstring)."""

    system: FieldForms
    periodic: BlockElimination | None  # type: ignore[assignment]
    functions: list[Any]
    control: FieldControl
    earlier: Mapping[str, Any]
    """The solved states of the earlier steps, by key."""

    def __init__(self, *args: Any) -> None:
        """Create the context, and what stands for each field while the others build."""
        super().__init__(*args)
        # a physics carried by the first field reads its degree (components.divergence_note)
        self.placeholders = {
            str(v.name): _placeholder(self.context, v.rank, 1 if i else self.context.degree)
            for i, v in enumerate(self.setup.interface.variables)
        }

    def build(self) -> None:
        """Build the block system on the placeholders of the other members.

        Raises
        ------
        SimulationError
            For what a physics with several fields does not take.
        """
        from dolfinx import fem

        self.settings = check_fields(self.context.model, self.setup, self.step)
        system: FieldForms = self.formulation.fields(self.context, self.setup)  # type: ignore[attr-defined]
        if system.constraint is None:
            system.constraint = block_elimination(self.context, system.spaces, system.bcs)
        if system.constraint is not None:
            self.context.notes.extend(system.constraint.notes)
        self.system = system
        self.periodic = system.constraint
        named = list(zip(system.names, system.spaces, strict=True))
        self.functions = [fem.Function(V, name=n) for n, V in named]
        self.iterates = [fem.Function(V) for _, V in named]
        self.steps = [fem.Function(V) for _, V in named]
        self.u, self.iterate = self.functions[0], self.iterates[0]
        self.lasts = [fem.Function(V) for V in system.spaces]
        self.olders: list[Any] = []
        self.previous = self.lasts[0]
        self.unknown = self.u
        extra = None if system.nonlinear is None else system.nonlinear(self.functions)
        self.rows_extra = extra
        # The cluster reads the space and the conditions here; the forms are the system's.
        self.forms = LinearForms(self.field_name, system.spaces[0], None, None, system.bcs)
        self._warm = self.marched

    @property
    def marched(self) -> bool:
        """Whether its evolving fields are integrated in time (see the module docstring)."""
        return isinstance(self.step, Transient) and not self.quasi_static

    @property
    def levels(self) -> list[tuple[Any, Any, Any]]:
        """Each function solved with those of its two old levels."""
        olders = self.olders or [None] * len(self.functions)
        return list(zip(self.functions, self.lasts, olders, strict=True))

    def keep_older(self) -> None:
        """Keep two old levels from here on."""
        from dolfinx import fem

        self.olders = [fem.Function(V) for V in self.system.spaces]

    @property
    def solved(self) -> dict[str, Any]:
        """The functions the member solves, by field name."""
        return dict(zip(self.system.names, self.functions, strict=True))

    @property
    def own_names(self) -> tuple[str, ...]:
        """Names of its fields and of their components."""
        names = []
        for variable in self.setup.interface.variables:
            names.append(str(variable.name))
            if variable.rank is FieldRank.VECTOR:
                names.extend(f"{variable.name}_{c}" for c in self.context.coordinates)
        return tuple(names)

    def replace(self, mapping: Mapping[Any, Any]) -> None:
        """Replace the placeholders by the members' functions in every block."""
        import ufl

        known = dict(mapping)

        def replaced(form: Any) -> Any:
            return None if form is None else ufl.replace(form, known)

        self.system.a = [[replaced(block) for block in row] for row in self.system.a]
        self.system.L = [replaced(form) for form in self.system.L]
        if self.system.mass is not None:
            self.system.mass = [replaced(form) for form in self.system.mass]
        if self.rows_extra is not None:
            rows = [replaced(form) for form in self.rows_extra]
            self.system.nonlinear = lambda _: rows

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
        """Build the residual of each field's equations and the block solver.

        ``theta`` is ``None``: no scheme averages the terms (the validation refuses it).
        """
        import ufl

        del old, old_time, theta  # the terms are at the new instant
        self.linear_options = {k: v for k, v in options.items() if not k.startswith("snes_")}
        self.spatial = self.system
        if self.marched:
            weights = (rate, rate, None)
            if bdf2 is not None:
                weights = tuple(rate * c for c in bdf2.weights)
            self.system = stepping_forms(self.system, weights, self.lasts, self.olders)
        if elimination is not None:  # the blocks give the scale of the rows too, not only them
            self.system = _with_states(self.system, elimination)
        rows = stationary_residuals(self.system, self.functions)
        self.residual = rows
        saddle = None
        if self.system.schur is not None:
            saddle = SaddleSolver(self.context, self.system, self.functions[0])
            options = without_linear_options(options)
        self.control = FieldControl(self.system, [0.0] * len(rows), saddle)
        self.newton = stationary_newton(
            self.context,
            self.system,
            rows,
            self.functions,
            self.settings,
            options,
            f"omphys_{self.stem}_",
            self.control,
            pointwise=_pointwise(elimination),
        )
        if isinstance(self.step, Transient):  # each instant starts from the last ones
            self.newton.advice, self.newton.pseudo_steps = ADVICE, MAX_PSEUDO_STEPS
        self._terms: Callable[[], list[float]] = term_norms(
            self.context, self.system, self.functions
        )
        self._forces = {
            i: load_norm(
                self.context,
                ufl.action(self.system.a[i][i], self.steps[i]),
                self.system.spaces[i],
            )
            for i in self.control.evolving
        }
        dx = self.context.dx()
        self._sizes = {
            i: (
                self.context.form(ufl.inner(self.steps[i], self.steps[i]) * dx),
                self.context.form(ufl.inner(self.functions[i], self.functions[i]) * dx),
            )
            for i in self.control.evolving
        }

    def start(self, previous: Any, previous_velocity: Any = None) -> None:
        """Fill the fields from an earlier step; what it takes without one depends on the step.

        In a stationary step, or without a time derivative, nothing: the first solve starts from
        the linear part. In a transient one the evolving fields must have initial values.
        """
        from omphys.infrastructure.fenicsx.backend import _set_start

        del previous_velocity  # no inertia of second order
        if self.marched:
            for i in self.control.evolving:
                known = previous
                if i:
                    known = self.earlier.get(field_key(self.label, self.system.names[i]))
                _set_start(self.functions[i], self.context, known, None)
                self.functions[i].x.scatter_forward()
        elif previous is not None:
            self.u.interpolate(previous)
            self._warm = True
        self.fix()

    def fix(self) -> None:
        """Put the essential values at the current time into the fields and the forms."""
        self.context.refresh_conditions(start=True)
        if self.system.update is not None:
            self.system.update()
        self.impose()

    def make_consistent(self) -> None:
        """Replace the evolving fields by the nearest that satisfy the constraint at the start.

        See :mod:`~omphys.infrastructure.fenicsx.fields_transient`; they become the old level.
        """
        if not self.marched:
            return
        moved = project_fields(
            self.context,
            self.spatial,
            self.functions,
            self.linear_options,
            f"omphys_{self.stem}_start_",
        )
        if moved > MOVED:
            self.context.notes.append(start_note(self.setup, self.system, moved))
        self.begin(None)

    def keep_algebraic(self) -> None:
        """Go back to the evolving fields of the start, keeping the algebraic ones just found."""
        if not self.marched:
            return
        for i in self.control.evolving:
            self.functions[i].x.array[:] = self.lasts[i].x.array

    def impose(self) -> None:
        """Put the Dirichlet values as they are into the fields."""
        fixed = bcs_by_block(self.system.spaces, self.system.bcs)
        for function, bcs in zip(self.functions, fixed, strict=True):
            for bc in bcs:
                bc.set(function.x.array)
            function.x.scatter_forward()
        self.tie()

    def tie(self) -> None:
        """Set the dependent values of the periodic conditions (see :meth:`_Member.tie`)."""
        if self.system.constraint is not None:
            self.system.constraint.refresh()
            self.system.constraint.complete(self.functions)

    @property
    def evolving(self) -> Sequence[int]:  # type: ignore[override]
        """The fields judged (see :class:`~omphys.infrastructure.fenicsx.fields.FieldControl`)."""
        return self.control.evolving

    @property
    def constant(self) -> int | None:  # type: ignore[override]
        """The field known up to a constant, if any."""
        return self.system.constant

    @property
    def constant_parts(self) -> Sequence[Any]:  # type: ignore[override]
        """The parts of that field with a constant of their own; empty for one constant."""
        return self.system.constant_parts

    @property
    def rows(self) -> list[Any]:
        """The residual of each field's equations."""
        return list(self.residual)

    def warm_up(self) -> None:
        """Start the first solve of a stationary step from the linear part, the others held."""
        if self._warm:
            return
        prefix = f"omphys_{self.stem}_linear_"
        options = self.linear_options
        solve_linear_part(self.context, self.system, self.functions, options, prefix)
        self._warm = True

    def keep(self) -> None:
        """Keep the present fields, for :meth:`change` and the relaxation."""
        for kept, function in zip(self.iterates, self.functions, strict=True):
            kept.x.array[:] = function.x.array

    def settle(self) -> None:
        """Set the level of a pressure known up to a constant."""
        if self.system.settle is not None:
            self.system.settle(self.functions)

    def at_rest(self) -> bool:
        """Whether the evolving rows are round-off of their terms: a fluid at rest."""
        return self.residual_norm() <= ROUND_OFF * self._size_of_terms()

    def line_search_scale(self, start: float) -> float:
        """Size of the terms of the evolving rows; ``start`` where they are nothing."""
        return self._size_of_terms() or start

    def _size_of_terms(self) -> float:
        """Size of the terms of the evolving rows."""
        terms = self._terms()
        return math.sqrt(sum(terms[i] ** 2 for i in self.control.evolving))

    def solve(self, relaxation: float) -> None:
        """Solve the fields from their current values, the others frozen; relax the result."""
        assert self.newton is not None
        self.keep()
        self.warm_up()
        self.control.rescale(self._terms())
        self.newton.solve()
        accept_line_search_stop(self.newton, self.system, self.control)
        self.settle()
        if relaxation != 1.0:
            for kept, function in zip(self.iterates, self.functions, strict=True):
                function.x.array[:] = (
                    relaxation * function.x.array + (1 - relaxation) * kept.x.array
                )
                function.x.scatter_forward()

    def rest_if_undriven(self) -> bool:
        """Say no: :meth:`change` leaves out what is round-off of the terms."""
        return False

    def change(self) -> float:
        """Largest relative L2 change of an evolving field over the last solve (global)."""
        from dolfinx import fem
        from mpi4py import MPI

        comm = self.context.mesh.comm
        scales = self._terms()
        largest = 0.0
        for i, forms in self._sizes.items():
            step = self.steps[i]
            step.x.array[:] = self.functions[i].x.array - self.iterates[i].x.array
            if self._forces[i]() <= ROUND_OFF * scales[i]:
                continue
            moved, size = (
                comm.allreduce(float(fem.assemble_scalar(form)), op=MPI.SUM) for form in forms
            )
            if moved > 0.0:
                largest = max(largest, math.sqrt(moved) / max(math.sqrt(max(size, 0.0)), _TINY))
        return largest

    def judged(self, scale: float, floor: float) -> tuple[float, float]:
        """Size of the terms of the evolving rows, and the absolute tolerance if given."""
        del floor
        size = self._size_of_terms()
        return size if size > 0 else scale, self.settings.absolute_tolerance or 0.0

    def round_off(self) -> float:
        """Zero: the size of the terms is the scale already (:meth:`judged`)."""
        return 0.0

    def is_round_off(self, norm: float) -> bool:
        """Say yes: a residual above the size of its terms has not converged (:meth:`judged`)."""
        del norm
        return True

    def residual_norm(self, at_zero: bool = False, linearised: bool = False) -> float:
        """Norm of the evolving fields' rows (see :meth:`_Member.residual_norm`)."""
        from dolfinx.fem.petsc import assign

        assert self.newton is not None
        problem = self.newton.problem
        saved = [f.x.array.copy() for f in self.functions]
        x = problem.x
        residual, product = x.duplicate(), x.duplicate()
        try:
            assign(self.functions, x)
            if at_zero:
                x.set(0.0)
            problem.solver.computeFunction(x, residual)
            if linearised:  # R(x) - J x, what is left at the zero of the member's fields
                problem.solver.computeJacobian(x, problem.A)
                problem.A.mult(x, product)
                residual.axpy(-1.0, product)
                if self.system.constraint is not None:  # their rows say y = y, no equation
                    first = residual.getOwnershipRange()[0]
                    residual.getArray()[self.system.constraint.slave_rows() - first] = 0.0
            norms = block_norms(residual, self.system.spaces)
        finally:
            residual.destroy()
            product.destroy()
            for function, values in zip(self.functions, saved, strict=True):
                function.x.array[:] = values
        return math.sqrt(sum(norms[i] ** 2 for i in self.control.evolving))

    def further_records(self, directory: Path, points: ProbePoints | None) -> list[FieldRecord]:
        """Files, probes and aggregates of the fields after the first."""
        return [
            FieldRecord(
                self.context.model,
                self.context,
                self.setup,
                function,
                name,
                directory,
                f"{self.stem}_{name}",
                points,
            )
            for name, function in list(self.solved.items())[1:]
        ]

    def further_states(self) -> dict[str, Any]:
        """Solutions of the fields after the first, by their key in the solved states."""
        fields = list(self.solved.items())[1:]
        return {field_key(self.label, name): function for name, function in fields}

    def field_spaces(self) -> dict[str, Any]:
        """Space of each field."""
        return dict(zip(self.system.names, self.system.spaces, strict=True))

    def quantities(
        self, instant: float | None, flow_instant: float | None
    ) -> list[tuple[str, str, str, float, float | None, tuple[str, str] | None]]:
        """Boundary quantities, as the physics solved on its own reports them."""
        if self._quantities is None:
            self._quantities = BoundaryValues(
                self.formulation,
                self.context,
                self.setup,
                self.functions,
                self.residual[0],
                self.system,
            )
        return self._quantities(None, flow_instant, instant)

    _quantities: BoundaryValues | None = None


def _with_states(system: FieldForms, elimination: StateElimination) -> FieldForms:
    """Return the block system with the solved fields where eliminated variables read them.

    After the time difference is written: its old level then keeps the variables of the new one.
    """
    if system.nonlinear is None:
        nonlinear = None
    else:
        terms = system.nonlinear

        def nonlinear(functions: list[Any]) -> list[Any]:
            return [elimination.replace(term) for term in terms(functions)]

    return replace(
        system,
        a=[[elimination.replace(block) for block in row] for row in system.a],
        L=[elimination.replace(load) for load in system.L],
        nonlinear=nonlinear,
    )
