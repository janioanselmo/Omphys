r"""A physics solved with a mixed element inside a coupled group (ADR 0018, ADR 0037).

The displacement and the pressure of an incompressible solid that expands with a
temperature: one function on the mixed space, the member's :attr:`~.coupled._Member.u`,
which its solver, the relaxation and the accelerations handle whole. The other physics, the
outputs, the probes and the reactions see the field only
(:class:`~omphys.infrastructure.fenicsx.mixed.FieldView`).

**What is judged.** The two kinds of rows have different units: the equilibrium of forces, and
the constraint of the auxiliary unknown (a volume). A thermal strain loads the second only,
so the residual at zero fields, the scale of the other physics, is a volume far below the
round-off of the forces. Each kind of row is compared here with the size of its own terms
(:func:`row_errors`), both by the solver (:class:`_RowTest`) and by the loop. The change of the
loop is that of the field: the auxiliary unknown follows from it and enters the equilibrium.

**The level of the auxiliary unknown** (:mod:`~omphys.infrastructure.fenicsx.free_level`) is
found with what the couplings write, and balanced before every solve. What does not fit is
spread over the body, and refused only with the final fields of the others
(:meth:`MixedMember.accept`): the first sweeps of a loop may heat a body that ends at a mean
temperature that fits.

**With inertia** (ADR 0028) the constraint is taken at the end of each step and the start is
found with it (:class:`~omphys.infrastructure.fenicsx.mixed.MixedSteps`).

**In a monolithic group** the mixed function is one block of the system. At each iteration of
the group's Newton's method the residual of each kind of its rows is compared with their terms
(:meth:`MixedMember.row_error`), and the change is judged, as in the loop; that costs the
assembly of the member's own matrix, not a factorisation. The round-off of the rows is then also
that of the fields they read, which are solved again in every iteration: near the reference
temperature the thermal strain is that round-off. What the level of the auxiliary unknown
balances follows the fields of the others at every evaluation (:attr:`MixedMember.follows`).
What such a group does not take:
:meth:`~omphys.domain.model.SimulationModel.mixed_group_refusal`.
dolfinx and ufl are imported inside the methods.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx.context import NonlinearTerms
from omphys.infrastructure.fenicsx.coupled import _Bdf2, _Inertia, _Member
from omphys.infrastructure.fenicsx.free_level import (
    FreeConstants,
    FreeLevel,
    free_constants_of,
    free_level,
)
from omphys.infrastructure.fenicsx.mixed import FieldView, MixedSteps, first_step
from omphys.infrastructure.fenicsx.output import FieldOutput
from omphys.infrastructure.fenicsx.state_elimination import StateElimination

ROUND_OFF = 1e-13
"""Sum of a row, relative to that of its absolute terms, under which it is noise."""

READ_ROUND_OFF = 1e-15
"""The same for the terms in the fields of others: a few times the machine's epsilon.

Measured in a group, with a body at rest (293 K, meshes of 0.1 to 0.02 m): 2e-17 to 7e-17. The
sums of a row's own terms, with the two unknowns of very different sizes, are noisier.
"""

_TINY = 1e-300


class MixedMember(_Member):
    """One physics of a cluster solved in a mixed space (see the module docstring)."""

    view: FieldView
    level: FreeLevel | None = None
    constants: FreeConstants | None = None
    others: Sequence[Any] = ()
    """The functions of the other members, which its coefficients may read."""
    starts: Sequence[Callable[[], AbstractContextManager[None]]] = ()
    """Contexts in which these have values that they may have, to decide the level with."""
    _read: tuple[float, float] = (0.0, 0.0)
    """Size of the terms in the fields of others, by kind of row, at the last :meth:`row_error`."""
    excess: str | None = None
    """Why the prescribed values of the last solve admit no solution, if they do not."""

    def build(self) -> None:
        """Build the forms and the view of the field."""
        super().build()
        assert self.forms is not None and self.forms.primary is not None
        space, primary = self.forms.space, self.forms.primary
        self.view = FieldView(space, primary, self.forms.field_name)
        if self.inertia is not None:
            assert isinstance(self.step, Transient)
            self.inertia.mixed = MixedSteps(space, primary, first_step(self.step))

    def _keep_energy(self, inertia: _Inertia) -> None:
        """Keep the work of the nonlinear terms as the stored energy.

        What a coupling writes into the constraint makes the energy of the formulation another.
        """

    def working(self, stored: Sequence[Any]) -> list[Any]:
        """Return the terms that do work (:meth:`compile` moves couplings into the loads)."""
        return [-self._own, *(t for t in self._written if not any(t is s for s in stored))]

    def measured(self, values: Any) -> Any:
        """Return the values of the field this process owns."""
        kept = super().measured(values)
        return kept[self.view.owned(len(kept))]

    def start_motion(self, options: Mapping[str, Any]) -> None:
        """Find the initial acceleration and auxiliary unknown."""
        assert self.inertia is not None and self.inertia.mixed is not None
        assert self.forms is not None
        inertia, mixed = self.inertia, self.inertia.mixed
        mixed.level = self.level

        def update() -> None:
            self.context.update()
            self.context.refresh_conditions(start=True)

        moving = update if self.context.time_dependent_conditions else None
        rates = (inertia.velocity, inertia.acceleration)
        mixed.prescribe(*rates, self.forms.bcs, self.context.time, moving)
        update()
        if self.level is not None:
            self.excess = self.level.spread()
            self.accept()
        super().start_motion(options)

    @property
    def solved(self) -> dict[str, Any]:
        """The field, as a UFL expression of the mixed function."""
        import ufl

        assert self.forms is not None
        return {self.field_name: ufl.split(self.u)[self.forms.primary]}

    @property
    def shown(self) -> Any:
        """The field, on its own space: one function, filled at each call."""
        return self.view.of(self.u)

    def start_view(self) -> FieldView:
        """Return the view of the field."""
        return self.view

    def flow_rows(self, residual: Any) -> tuple[Any, list[Any]]:
        """Return the field's own equations and conditions, for the reactions."""
        assert self.forms is not None
        return self.view.residual(residual), self.view.conditions(self.forms.bcs)

    def output(self, directory: Path) -> FieldOutput:
        """Files of the field."""
        formats = self.context.model.output.formats
        return FieldOutput(directory, self.stem, self.view.space, self.field_name, formats)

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
        """Build the residual and its solver, as :meth:`_Member.compile`.

        What the couplings write becomes a load, or a nonlinear term where it reads the
        member's own unknowns: the level of the auxiliary unknown must see it. The solver
        takes full steps (a line search would weigh forces against volumes).
        """
        assert self.forms is not None
        self._own, self._written = self.forms.L, list(self.couplings)
        self.zero_energies = []  # the energy of the pressure counts the strain it restrains
        loads = [t for t in self.couplings if self.u not in t.coefficients()]
        self.couplings = [t for t in self.couplings if not any(t is load for load in loads)]
        for load in loads:
            self.forms.L -= load if elimination is None else elimination.replace(load)
        terms = self.terms
        if self.couplings:
            form = sum(self.couplings, 0 if terms is None else terms.form)
            form = form if elimination is None else elimination.replace(form)
            terms = NonlinearTerms(form, *((0.0,) if terms is None else (terms.guess, terms.size)))
        # without what the couplings write, which does not tell which constants are free
        self.constants = free_constants_of(self.context, self.forms, self.terms, self.u)
        if self.constants is not None:
            starts = self.starts if self.constants.reads(self.others) else ()
            try:
                self.constants.decide([start() for start in starts])
            except SimulationError as error:
                raise SimulationError(f"physics {self.label}: {error}") from error
        self.level = free_level(self.context, self.forms, terms, self.u, self.constants)
        full = {**options, "snes_linesearch_type": "basic"}
        super().compile(old, rate, old_time, theta, full, elimination, bdf2)
        assert self.newton is not None
        matrix = self.newton.problem.A
        self._field_rows = self.view.owned(matrix.getLocalSize()[0])
        self.newton.problem.solver.setConvergenceTest(_RowTest(self._field_rows, self._added))

    def solve(self, relaxation: float) -> None:
        """Solve from the current values, the others frozen; relax the result.

        Prescribed values that admit no solution are not an error before :meth:`accept`: the
        fields of the others may still change.
        """
        assert self.newton is not None
        self.keep()
        if self.context.refresh_conditions():
            self.impose()
        if self.level is not None:
            self.excess = self.level.spread()
            self.level.hold(self.u)
        try:
            self.newton.solve()
        except SimulationError:
            self.accept()
            raise
        if self.level is not None:
            self.level.settle(self.u)
        if relaxation != 1.0:
            self.u.x.array[:] = relaxation * self.u.x.array + (1 - relaxation) * (
                self.iterate.x.array
            )
            self.u.x.scatter_forward()

    def row_error(self, norm: float, rows: Callable[[], tuple[Any, Any]]) -> float:
        """Return the largest residual of the two kinds of rows, relative to their terms."""
        from dolfinx.fem.petsc import assign

        del norm  # forces and volumes together
        assert self.newton is not None
        values, read = rows()
        problem = self.newton.problem
        residual, terms = problem.x.duplicate(), problem.x.duplicate()
        try:
            residual.setArray(values)
            terms.setArray(read)
            self._read = (_norm(terms, self._field_rows), _norm(terms, ~self._field_rows))
            noise = (READ_ROUND_OFF * self._read[0], READ_ROUND_OFF * self._read[1])
            assign(self.u, problem.x)
            problem.solver.computeJacobian(problem.x, problem.A)
            return max(
                row_errors(problem.A, problem.x, residual, self._field_rows, self._added, noise)
            )
        finally:
            residual.destroy()
            terms.destroy()

    def line_search_scale(self, start: float) -> float:
        """Return 1: with full steps nothing compares these rows with the others."""
        del start
        return 1.0

    @property
    def follows(self) -> Callable[[], None] | None:  # type: ignore[override]
        """Balance of the auxiliary unknown's rows with the present fields of the others."""
        if self.level is None:
            return None
        level = self.level

        def balance() -> None:
            self.excess = level.spread()

        return balance

    def settle(self) -> None:
        """Set the level of the auxiliary unknown."""
        if self.level is not None:
            self.level.settle(self.u)

    def accept(self) -> None:
        """Refuse the last solve if its prescribed values admit no solution, or its level is wrong.

        The level was decided before the fields of the others were known
        (:meth:`~.free_level.FreeConstants.confirm`).

        Raises
        ------
        SimulationError
            With the words of the formulation (:class:`~.context.LevelReport`).
        """
        if self.constants is not None:
            self.constants.confirm()
        if self.excess is not None:
            raise SimulationError(self.excess)

    def rest_if_undriven(self) -> bool:
        """Say no: :meth:`change` knows noise, and a free level need not be zero."""
        return False

    def change(self) -> float:
        """Relative L2 change of the field over the last solve; none where it is noise."""
        import ufl
        from dolfinx import fem
        from mpi4py import MPI

        assert self.newton is not None and self.forms is not None
        if self._diff is None:
            dx = ufl.dx(domain=self.context.mesh)
            primary = self.forms.primary
            now, before = ufl.split(self.u)[primary], ufl.split(self.iterate)[primary]
            self._diff = fem.form(ufl.inner(now - before, now - before) * dx)
            self._size = fem.form(ufl.inner(now, now) * dx)
        comm = self.context.mesh.comm
        moved, size = (
            comm.allreduce(float(fem.assemble_scalar(form)), op=MPI.SUM)
            for form in (self._diff, self._size)
        )
        if moved <= 0.0:
            return 0.0
        problem = self.newton.problem
        step, force = problem.x.duplicate(), problem.x.duplicate()
        try:
            owned = len(self._field_rows)
            change = self.u.x.array[:owned] - self.iterate.x.array[:owned]
            step.setArray(change * self._field_rows)
            problem.A.mult(step, force)
            noise, _ = round_off(problem.A, problem.x, self._field_rows, self._added)
            # the fields read come from a solve of their own: their noise is that of a solution
            noise += ROUND_OFF * self._read[0]
            if self._read[1] > 0.0:  # a volume that is noise deforms the body too
                ratio = force_per_volume(problem.A, self._field_rows)
                noise += ROUND_OFF * self._read[1] * ratio
            if _norm(force, self._field_rows) <= noise:
                return 0.0
        finally:
            step.destroy()
            force.destroy()
        return math.sqrt(moved) / max(math.sqrt(max(size, 0.0)), _TINY)

    @property
    def _added(self) -> float:
        """Size of what the nonlinear terms add the field to; zero without them."""
        return 0.0 if self.terms is None else self.terms.size

    def _present(self) -> tuple[float, float]:
        """Return :func:`row_errors` with the present solution and fields of the others."""
        from dolfinx.fem.petsc import assign

        assert self.newton is not None
        self.context.refresh_conditions(start=True)
        if self.level is not None:
            self.level.hold(self.u)
        problem = self.newton.problem
        x, residual = problem.x, problem.x.duplicate()
        saved = self.u.x.array.copy()
        try:
            assign(self.u, x)
            problem.solver.computeFunction(x, residual)
            problem.solver.computeJacobian(x, problem.A)
            return row_errors(problem.A, x, residual, self._field_rows, self._added)
        finally:
            residual.destroy()
            self.u.x.array[:] = saved

    def residual_norm(self, at_zero: bool = False, linearised: bool = False) -> float:
        """Largest residual of the two kinds of rows, relative to their terms.

        At zero fields, 1: the load is all there is.
        """
        if at_zero or linearised:
            return 1.0
        return max(self._present())

    def round_off(self) -> float:
        """Zero: :meth:`residual_norm` knows its round-off."""
        return 0.0

    def is_round_off(self, norm: float) -> bool:
        """Say yes: a residual above all its terms has not converged."""
        del norm
        return True

    def judged(self, scale: float, floor: float) -> tuple[float, float]:
        """Return no other scale nor floor: :meth:`residual_norm` is already relative."""
        del scale, floor
        return 1.0, 0.0


def _norm(vector: Any, rows: Any) -> float:
    """Euclidean norm of some owned rows of a PETSc vector (global)."""
    from mpi4py import MPI

    values = vector.getArray(readonly=True)[rows]
    return math.sqrt(vector.getComm().tompi4py().allreduce(float(values @ values), op=MPI.SUM))


def row_errors(
    matrix: Any,
    x: Any,
    residual: Any,
    field: Any,
    added: float = 0.0,
    read: tuple[float, float] = (0.0, 0.0),
) -> tuple[float, float]:
    """Return the residual ``R = K x + r`` relative to its terms, by kind of row.

    Zero where it is round-off of the sums of the rows, which may cancel term by term: a
    solid that expands freely has neither stress nor pressure.

    Parameters
    ----------
    matrix, x, residual : Any
        PETSc matrix ``K`` and vectors.
    field : array of bool
        Which owned unknowns are the field's; the others are the auxiliary ones.
    added : float
        Size of what the terms add the field to (:class:`~.context.NonlinearTerms`).
    read : tuple of float
        Round-off, by kind of row, of the terms in the fields of others.

    Returns
    -------
    tuple of float
        ``|R_i| / (|K_iu u| + |K_ip p| + |r_i|)`` for the rows ``i = u, p``.
    """
    import numpy as np

    kinds = (field, ~field)
    sizes = [0.0, 0.0]
    part, product, load = x.duplicate(), x.duplicate(), residual.copy()
    try:
        values = x.getArray(readonly=True).copy()
        for kind in kinds:
            part.setArray(np.where(kind, values, 0.0))
            matrix.mult(part, product)
            load.axpy(-1.0, product)
            sizes = [s + _norm(product, i) for s, i in zip(sizes, kinds, strict=True)]
        sizes = [s + _norm(load, i) for s, i in zip(sizes, kinds, strict=True)]
    finally:
        for vector in (part, product, load):
            vector.destroy()
    noise = round_off(matrix, x, field, added)
    errors = []
    for kind, size, least, more in zip(kinds, sizes, noise, read, strict=True):
        row = _norm(residual, kind)
        errors.append(0.0 if row <= least + more else row / max(size, _TINY))
    return errors[0], errors[1]


def round_off(matrix: Any, x: Any, field: Any, added: float = 0.0) -> tuple[float, float]:
    """Return the round-off of ``K x`` by kind of row: that of ``sum_j |K_ij| |x_j|``.

    With ``added`` to the field's ``|x_j|``: the size of what the terms add the field to.
    """
    import numpy as np

    positive, size, total = matrix.duplicate(), x.copy(), x.duplicate()
    try:
        rows, columns, values = matrix.getValuesCSR()
        positive.setValuesCSR(rows, columns, np.abs(values))
        positive.assemble()
        size.abs()
        size.setArray(size.getArray(readonly=True) + np.where(field, added, 0.0))
        positive.mult(size, total)
        return ROUND_OFF * _norm(total, field), ROUND_OFF * _norm(total, ~field)
    finally:
        for thing in (positive, size, total):
            thing.destroy()


def force_per_volume(matrix: Any, field: Any) -> float:
    """Return the force that goes with a volume in the rows of a mixed matrix: their sizes' ratio.

    That of the terms of the field's unknowns in the two kinds of rows, ``|K_uu| / |K_pu|``.
    """
    import numpy as np

    positive, ones, total = matrix.duplicate(), matrix.createVecRight(), matrix.createVecLeft()
    try:
        rows, columns, values = matrix.getValuesCSR()
        positive.setValuesCSR(rows, columns, np.abs(values))
        positive.assemble()
        ones.setArray(np.where(field, 1.0, 0.0))
        positive.mult(ones, total)
        volume = _norm(total, ~field)
        return _norm(total, field) / volume if volume > 0.0 else 0.0
    finally:
        for thing in (positive, ones, total):
            thing.destroy()


class _RowTest:
    """SNES convergence test by kind of row; holds no PETSc object (no reference cycle)."""

    def __init__(self, field: Any, added: float) -> None:
        self.field, self.added = field, added

    def __call__(self, snes: Any, iteration: int, norms: tuple[float, float, float]) -> int:
        """Return PETSc's reason: positive to stop converged, 0 to go on, negative to fail."""
        from petsc4py import PETSc

        reasons = PETSc.SNES.ConvergedReason
        if not math.isfinite(norms[2]):
            return int(reasons.DIVERGED_FNORM_NAN)
        if iteration == 0:  # the matrix is not assembled yet
            return 0
        errors = row_errors(
            snes.getJacobian()[0],
            snes.getSolution(),
            snes.getFunction()[0],
            self.field,
            self.added,
        )
        if max(errors) <= snes.getTolerances()[0]:
            return int(reasons.CONVERGED_FNORM_RELATIVE)
        return 0
