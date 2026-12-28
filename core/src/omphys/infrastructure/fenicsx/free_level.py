r"""An auxiliary field known only up to a constant in some bodies of a mixed problem.

In a mixed problem (ADR 0037) the auxiliary field :math:`p` may be a Lagrange multiplier,
such as the pressure of an incompressible solid. Where the primary field has its normal
component prescribed on the whole boundary of a body and nothing acts on :math:`p` itself,
a constant :math:`p` there is a null vector of the system: the primary field is unique, the
level of :math:`p` is not, and a direct solver returns whatever its round-off pivot gives.

A *body* (:func:`bodies`) is a part of the mesh joined by shared degrees of freedom; each
one has a constant of its own. :func:`constant_measures` finds the undetermined ones from
the assembled operator, whatever the conditions that enclose them. Then

- eigenvalue steps set one auxiliary unknown of each to zero (:func:`fix_free_constant`),
  which changes neither the eigenvalues nor the primary part of the modes;
- the other steps use a :class:`FreeLevel`: the same unknown is prescribed, by a Dirichlet
  condition, and the solution is shifted to zero mean over the body. The constant is a
  null vector of the transposed system too (a saddle point), so a solution exists only if
  the rows of :math:`p` add up to zero at the prescribed values: a displacement given on
  the whole boundary must keep the volume. What the interpolation of the values leaves,
  below :data:`EXCESS_TOLERANCE`, is spread over the body as a uniform source; more is an
  error.

A coefficient may read a field solved with this one, so the decision (:class:`FreeConstants`)
is made with values that field may have (its start, not zero), and compared with the solution
afterwards: a constant prescribed where the level is determined, or left where it is not, gives
a wrong field and no other sign of it.

dolfinx is imported inside the functions.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, nullcontext
from typing import TYPE_CHECKING, Any

from omphys.application.ports.simulation import SimulationError

if TYPE_CHECKING:
    from omphys.infrastructure.fenicsx.context import (
        FenicsxContext,
        LevelReport,
        LinearForms,
        NonlinearTerms,
    )
    from omphys.infrastructure.fenicsx.mixed import FieldView

NULL_TOLERANCE = 1e-10
"""The constant of a body is undetermined when :func:`constant_measures` is below this."""

EXCESS_TOLERANCE = 1e-3
"""Largest sum of a body's auxiliary rows at the prescribed values, relative to the sum of
their magnitudes, taken as interpolation error."""

ROUND_OFF = 1e-10
"""The same sum, relative to the rows of values of the same size and mixed signs."""


def bodies(space: Any) -> tuple[Any, int]:
    """Return the body of each local degree of freedom (ghosts included) and their number.

    Cells that share a degree of freedom of ``space`` are of the same body, across
    processes too; every process numbers the bodies alike. Collective.
    """
    import numpy as np

    dofmap = space.dofmap
    labels, count = _connected(dofmap.list, dofmap.index_map, space.mesh.comm)
    return np.repeat(labels, dofmap.index_map_bs), count


def parts_by_facets(mesh: Any) -> tuple[Any, int]:
    """Return the part of each local cell (ghosts included) and the number of parts.

    Cells that share a facet are of the same part, across processes too, whatever the ghost
    cells; cells that only share a point or, in 3D, an edge are not joined by it. Every
    process numbers the parts alike. Collective.
    """
    import numpy as np

    topology, dim = mesh.topology, mesh.topology.dim
    topology.create_connectivity(dim, dim - 1)
    facets = topology.connectivity(dim, dim - 1)
    count = facets.num_nodes  # none, on a process without cells of a sub-mesh
    cells = np.asarray(facets.array).reshape(count, len(facets.array) // count if count else 1)
    labels, count = _connected(cells, topology.index_map(dim - 1), mesh.comm)
    return labels[cells[:, 0]], count


def regions_of(context: FenicsxContext, cells: Any) -> tuple[str, ...]:
    """Return the regions of the local cells marked in ``cells``, in the model's order.

    Collective.
    """
    import numpy as np

    tags = context.cell_tags
    values = np.unique(tags.values[cells[tags.indices]]).tolist()
    found = set().union(*context.mesh.comm.allgather(values))
    return tuple(str(r) for r in context.regions() if context.region_tag(r) in found)


def _connected(groups: Any, index_map: Any, comm: Any) -> tuple[Any, int]:
    """Label the local items that the rows of ``groups`` join, across processes. Collective."""
    import numpy as np

    size = index_map.size_local + index_map.num_ghosts
    cells = np.asarray(groups, dtype=np.int64)
    parent = np.arange(size, dtype=np.int64)
    while cells.size:  # join the roots met in each cell, then point every node to its root
        roots = parent[cells]
        lowest = roots.min(axis=1)
        if (roots == lowest[:, None]).all():
            break
        np.minimum.at(parent, roots.ravel(), np.repeat(lowest, cells.shape[1]))
        while (parent[parent] != parent).any():
            parent = parent[parent]
    _, local = np.unique(parent, return_inverse=True)
    counts = comm.allgather(int(local.max(initial=-1)) + 1)
    names = local.reshape(-1) + sum(counts[: comm.rank])
    joined = _joined(index_map, names, sum(counts), comm)
    return joined[names], int(joined.max(initial=-1)) + 1


def _joined(index_map: Any, names: Any, count: int, comm: Any) -> Any:
    """Return the body of each of the ``count`` parts of the processes, joined by the ghosts."""
    import numpy as np
    from dolfinx import la

    shared = la.vector(index_map, 1, dtype=np.float64)
    shared.array[:] = names
    shared.scatter_forward()
    theirs = shared.array[index_map.size_local :].astype(np.int64)
    mine = names[index_map.size_local :]
    pairs = set().union(*comm.allgather(set(zip(mine.tolist(), theirs.tolist(), strict=True))))
    root = list(range(count))

    def find(part: int) -> int:
        while root[part] != part:
            part = root[part]
        return part

    for a, b in sorted(pairs):
        low, high = sorted((find(a), find(b)))
        root[high] = low
    _, joined = np.unique([find(part) for part in range(count)], return_inverse=True)
    return np.asarray(joined, dtype=np.int64).reshape(-1)


def _reduced(values: Any, comm: Any, operation: Any) -> Any:
    """Reduce an array over the processes, entry by entry."""
    import numpy as np

    total = np.empty_like(values)
    comm.Allreduce(values, total, op=operation)
    return total


def mixed_signs(first: int, size: int) -> Any:
    """Return ``size`` values of both signs that follow the global numbers from ``first``."""
    import numpy as np

    return np.cos(first + 1.0 + np.arange(size))


def constant_measures(
    ones: Any, signs: Any, primary: Any, bodies_: Any, count: int, comm: Any
) -> Any:
    """Return how far a constant auxiliary field is from the null space, for each body.

    ``ones`` holds the owned rows of ``K z``, with ``z`` 1 on the auxiliary unknowns and 0 on
    the primary field, and ``signs`` those of ``K w``, with :func:`mixed_signs` in place
    of the ones; the rows of prescribed values are zero in both. The measure is the ratio
    of their largest entries in the primary rows of the body. Where ``z`` is a null vector
    the terms of each row cancel to round-off; otherwise the ratio is of order one. It is
    infinite if the auxiliary block itself acts on ``z`` (compressibility), or if nothing
    links it to the primary field, and not a number where the rows are not and the others do
    not tell. Collective.

    Parameters
    ----------
    primary : array of bool
        Which rows are the primary field's.
    bodies_ : array of int
        Body of each row (:func:`bodies`), of ``count``.
    """
    import numpy as np
    from mpi4py import MPI

    def largest(values: Any, rows: Any) -> Any:
        found = np.zeros(count)
        with np.errstate(invalid="ignore"):  # a row that is not a number leaves its body so
            np.maximum.at(found, bodies_[rows], np.abs(values[rows]))
        broken = _reduced(np.isnan(found).astype(np.float64), comm, MPI.MAX) > 0
        return np.where(broken, math.nan, _reduced(np.nan_to_num(found), comm, MPI.MAX))

    own, cancelled, scale = (
        largest(ones, ~primary),
        largest(ones, primary),
        largest(signs, primary),
    )
    known = np.isfinite(own) & np.isfinite(cancelled) & np.isfinite(scale)
    linked = (own == 0) & (scale > 0) & known
    ratio = np.where(linked, cancelled / np.where(linked, scale, 1.0), math.inf)
    # where the primary rows alone tell that z is no null vector, the rest does not matter
    held = np.isfinite(cancelled) & (cancelled >= NULL_TOLERANCE * scale) & (scale > 0)
    return np.where(known | held, ratio, math.nan)


def _first_unknowns(chosen: Any, auxiliary: Any, bodies_: Any, comm: Any) -> Any:
    """Return the owned rows to prescribe: one auxiliary unknown of each chosen body."""
    import numpy as np
    from mpi4py import MPI

    rows = np.full(len(chosen), -1, dtype=np.int64)
    found, first = np.unique(bodies_[auxiliary], return_index=True)
    rows[found] = auxiliary[first]
    holder = _reduced(np.where(rows >= 0, comm.rank, comm.size), comm, MPI.MIN)
    return rows[np.asarray(chosen) & (holder == comm.rank)]


def free_constants(matrix: Any, view: FieldView) -> Any:
    """Return :func:`constant_measures` of an assembled mixed matrix, one per body."""
    import numpy as np

    primary = view.owned(matrix.getLocalSize()[0])
    labels, count = bodies(view.parent)
    z, product = matrix.createVecs()
    start, _ = z.getOwnershipRange()
    try:
        z.setArray(np.where(primary, 0.0, 1.0))
        matrix.mult(z, product)
        ones = product.getArray().copy()
        z.setArray(np.where(primary, 0.0, mixed_signs(start, primary.size)))
        matrix.mult(z, product)
        signs = product.getArray().copy()
    finally:
        z.destroy()
        product.destroy()
    comm = matrix.getComm().tompi4py()
    return constant_measures(ones, signs, primary, labels[: primary.size], count, comm)


def fix_free_constant(matrix: Any, view: FieldView) -> int:
    """Fix the undetermined constants of the auxiliary field; return how many there were.

    For eigenvalue steps. The mass and the geometric stiffness do not act on the auxiliary
    field, so a constant in the null space of ``K`` is in that of the whole pencil:
    ``K - s M`` is singular for every shift, and the pivot of its factorisation is
    round-off. Setting one auxiliary unknown of the body to zero (its row and column, 1 on
    the diagonal, as a prescribed value) chooses the constant and leaves the primary field
    and the eigenvalues as they are; the matrix stays symmetric.

    Raises
    ------
    SimulationError
        If the matrix of an enclosed body is not finite.
    """
    import numpy as np

    measures = free_constants(matrix, view)
    if np.isnan(measures).any():
        msg = (
            "the matrix is not finite, so whether the auxiliary field of the mixed form is known "
            "only up to a constant cannot be told; check the material properties at the values "
            "of the fields that they read"
        )
        raise SimulationError(msg)
    chosen = measures < NULL_TOLERANCE
    if not chosen.any():
        return 0
    primary = view.owned(matrix.getLocalSize()[0])
    labels, _ = bodies(view.parent)
    comm = matrix.getComm().tompi4py()
    rows = _first_unknowns(chosen, np.flatnonzero(~primary), labels, comm)
    start, _ = matrix.getOwnershipRange()
    matrix.zeroRowsColumns([start + int(row) for row in rows], diag=1.0)
    return int(chosen.sum())


class FreeConstants:
    """Tells which bodies have an undetermined constant, from the present values of the fields.

    The operator is compiled once and applied to a constant (:func:`constant_measures`) at each
    :meth:`measure`, about a zero solution of the problem's own unknown. Collective.
    """

    def __init__(
        self,
        context: FenicsxContext,
        forms: LinearForms,
        terms: NonlinearTerms | None,
        unknown: Any,
    ) -> None:
        """Compile the action of the operator (see :func:`free_level`)."""
        import numpy as np
        import ufl
        from dolfinx import fem, la

        assert forms.level is not None and forms.primary is not None
        self.context, self.report = context, forms.level
        space = forms.space
        dofmap = space.dofmap
        self._owned = dofmap.index_map.size_local * dofmap.index_map_bs
        self._first = dofmap.index_map.local_range[0] * dofmap.index_map_bs
        every = self._owned + dofmap.index_map.num_ghosts * dofmap.index_map_bs
        self.primary = np.zeros(every, dtype=bool)
        self.primary[np.asarray(space.sub(forms.primary).collapse()[1]).reshape(-1)] = True
        self._direction = fem.Function(space)
        operator = ufl.action(forms.a, self._direction)
        if terms is not None:
            tangent = ufl.derivative(terms.form, unknown, self._direction)
            tangent = ufl.algorithms.expand_derivatives(tangent)
            # about zero: what is solved is not known yet, and its gradients would not cancel
            operator += ufl.replace(tangent, {unknown: fem.Function(unknown.function_space)})
        self._reads = [c for c in operator.coefficients() if c is not self._direction]
        self._form = context.form(operator)
        fixed = la.vector(dofmap.index_map, dofmap.index_map_bs)
        fixed.array[:] = 0.0
        for bc in forms.bcs:
            fixed.array[bc.dof_indices()[0]] = 1.0
        fixed.scatter_reverse(la.InsertMode.add)
        self._prescribed = fixed.array[: self._owned] > 0
        self.labels, self.count = bodies(space)
        self._cells = self.labels[dofmap.list[:, 0] * dofmap.index_map_bs]
        self.free = np.zeros(self.count, dtype=bool)
        """The bodies whose constant is undetermined, as decided before the solution."""
        self._seen: list[Any] | None = None

    def reads(self, functions: Sequence[Any]) -> bool:
        """Whether the operator reads any of these functions."""
        return any(read is function for read in self._reads for function in functions)

    def _product(self, values: Any) -> Any:
        import numpy as np

        self._direction.x.array[: self._owned] = np.where(self.primary[: self._owned], 0.0, values)
        self._direction.x.scatter_forward()
        rows = _rows(self._form, self._owned)
        rows[self._prescribed] = 0.0
        return rows

    def measure(self) -> Any:
        """Return :func:`constant_measures` at the present values of what the operator reads."""
        return constant_measures(
            self._product(1.0),
            self._product(mixed_signs(self._first, self._owned)),
            self.primary[: self._owned],
            self.labels[: self._owned],
            self.count,
            self.context.mesh.comm,
        )

    def decide(self, starts: Sequence[AbstractContextManager[None]] = ()) -> Any:
        """Set and return :attr:`free`: what is so with every one of the ``starts``.

        Inside each the fields read have values they may have; none for the present ones.

        Raises
        ------
        SimulationError
            If the operator of a body is not a number with any of them.
        """
        import numpy as np

        found = []
        for start in starts or (nullcontext(),):
            with start:
                found.append(self.measure())
        measures = np.array(found)
        unclear = np.isnan(measures).all(axis=0)
        if unclear.any():
            raise SimulationError(self.report.unclear(self.regions(unclear)))
        self.free = np.where(np.isnan(measures), 0.0, measures).max(axis=0) < NULL_TOLERANCE
        return self.free

    def confirm(self) -> None:
        """Compare the decision with the solution, where a coefficient may have changed.

        Raises
        ------
        SimulationError
            If a body has a free constant and was taken not to, or the opposite, or its
            operator is not a number.
        """
        import numpy as np
        from mpi4py import MPI

        now = [np.asarray(read.x.array if hasattr(read, "x") else ()) for read in self._reads]
        seen = self._seen
        same = seen is not None and all(map(np.array_equal, now, seen))
        if self.context.mesh.comm.allreduce(same, op=MPI.LAND):
            return
        measures = self.measure()
        unclear = np.isnan(measures)
        if unclear.any():
            raise SimulationError(self.report.unclear(self.regions(unclear)))
        free = measures < NULL_TOLERANCE
        for state in (True, False):
            wrong = (free != self.free) & (free == state)
            if wrong.any():
                raise SimulationError(self.report.changed(state, self.regions(wrong)))
        self._seen = [values.copy() for values in now]

    def regions(self, chosen: Any) -> tuple[str, ...]:
        """Return the regions of some bodies; empty if that is every region. Collective."""
        named = regions_of(self.context, chosen[self._cells])
        return () if len(named) == len(self.context.regions()) else named


def free_constants_of(
    context: FenicsxContext, forms: LinearForms, terms: NonlinearTerms | None, unknown: Any
) -> FreeConstants | None:
    """Return the :class:`FreeConstants` of a mixed problem that reports its level, or ``None``."""
    if forms.primary is None or forms.level is None:
        return None
    return FreeConstants(context, forms, terms, unknown)


def free_level(
    context: FenicsxContext,
    forms: LinearForms,
    terms: NonlinearTerms | None,
    unknown: Any,
    constants: FreeConstants | None,
) -> FreeLevel | None:
    """Return the :class:`FreeLevel` of a mixed problem, ``None`` where nothing is undetermined.

    Parameters
    ----------
    context, forms, terms, unknown
        The problem ``a(u, v) - L(v) + N(u; v) = 0`` as the backend solves it, with
        ``N`` built on ``unknown``, and with what other physics write. When there is a constant
        to fix, a Dirichlet condition is added to ``forms.bcs`` and a source to ``forms.L``, and
        the note of ``forms.level`` to the context's notes.
    constants
        What was decided (:meth:`FreeConstants.decide`), of the problem without what the others
        write; ``None`` if the formulation does not ask.
    """
    if constants is None or not constants.free.any():
        return None
    assert forms.level is not None
    level = FreeLevel(
        context,
        forms,
        terms,
        unknown,
        forms.level,
        ~constants.primary,
        constants.labels,
        constants.free,
    )
    context.notes.append(f"physics {context.setup.label}: {forms.level.note(level.regions())}")
    return level


def _rows(form: Any, owned: int) -> Any:
    """Assemble a compiled linear form; return a copy of the rows this process owns."""
    from dolfinx import fem, la

    vector = fem.assemble_vector(form)
    vector.scatter_reverse(la.InsertMode.add)
    return vector.array[:owned].copy()


class FreeLevel:
    """The undetermined constants of the auxiliary field of one problem (module docstring).

    Built by :func:`free_level`. In every solve: :meth:`balance` once the prescribed values
    are those of the solve, :meth:`hold` on the state it starts from, and :meth:`settle` on
    its solution. All collective.

    Parameters
    ----------
    auxiliary : array of bool
        Which local degrees of freedom of the space are the auxiliary field's.
    labels : array of int
        Body of each local degree of freedom.
    free : array of bool
        The bodies whose constant is undetermined.
    """

    def __init__(
        self,
        context: FenicsxContext,
        forms: LinearForms,
        terms: NonlinearTerms | None,
        unknown: Any,
        report: LevelReport,
        auxiliary: Any,
        labels: Any,
        free: Any,
    ) -> None:
        """Prescribe one unknown of each body and compile the sums over their rows."""
        import numpy as np
        import ufl
        from dolfinx import fem

        space = forms.space
        self.context = context
        self.report = report
        self.free = free
        self._labels = labels
        self._owned = space.dofmap.index_map.size_local * space.dofmap.index_map_bs
        self._rows_of = np.flatnonzero(auxiliary[: self._owned])  # owned auxiliary rows
        self._shifted = np.flatnonzero(auxiliary & free[labels])  # local, ghosts included
        self._cells = labels[space.dofmap.list[:, 0] * space.dofmap.index_map_bs]  # of each cell

        test = ufl.TestFunction(space)
        parts = [_components(part) for part in ufl.split(test)]
        kept = [part if i != forms.primary else [0] * len(part) for i, part in enumerate(parts)]
        tested = {test: ufl.as_vector([value for part in kept for value in part])}
        q = sum(v for i, part in enumerate(parts) if i != forms.primary for v in part)
        self._lift = fem.Function(space)
        self._bcs = list(forms.bcs)
        residual = ufl.action(forms.a, self._lift) - forms.L
        if terms is not None:
            residual += ufl.replace(terms.form, {unknown: self._lift})
        self._residual = context.form(ufl.replace(residual, tested))
        self._ones = fem.Function(space)
        self._auxiliary = np.flatnonzero(auxiliary)  # local, ghosts included
        self._total = ufl.replace(ufl.replace(residual, tested), {test: self._ones})
        self._slopes: dict[Any, Any] = {}
        self._weights = _rows(context.form(q * context.dx()), self._owned)
        """Integral of each auxiliary shape function (owned rows)."""
        self._volumes = self._sums(self._weights)
        constants = fem.functionspace(context.mesh, ("DG", 0))
        self._cell_dofs = constants.dofmap.list[:, 0]
        self._source = fem.Function(constants)
        forms.L += self._source * q * context.dx()

        comm = context.mesh.comm
        self._pins = fem.Function(space)
        chosen = _first_unknowns(free, self._rows_of, labels, comm)
        self._pins.x.array[chosen] = 1.0
        self._pins.x.scatter_forward()
        self._pinned = np.flatnonzero(self._pins.x.array).astype(np.int32)
        self._pins.x.array[:] = 0.0
        forms.bcs.append(fem.dirichletbc(self._pins, self._pinned))

    def regions(self, body: int | None = None) -> tuple[str, ...]:
        """Return the regions of a body, or of all the free ones; empty if that is every region.

        In the model's order. Collective.
        """
        import numpy as np

        chosen = self.free if body is None else np.arange(len(self.free)) == body
        named = regions_of(self.context, chosen[self._cells])
        return () if len(named) == len(self.context.regions()) else named

    def _sums(self, rows: Any) -> Any:
        """Add up auxiliary rows (all the owned rows are given) over each body."""
        import numpy as np
        from mpi4py import MPI

        labels = self._labels[self._rows_of]
        local = np.bincount(labels, rows[self._rows_of], minlength=len(self.free))
        return _reduced(local, self.context.mesh.comm, MPI.SUM)

    def balance(self) -> None:
        """Check that the prescribed values admit a solution and spread what is left of them.

        Raises
        ------
        SimulationError
            If the auxiliary rows of a body do not add up to zero.
        """
        if refusal := self.spread():
            raise SimulationError(refusal)

    def spread(self) -> str | None:
        """Spread what the prescribed values leave; return why it is too much, if it is.

        The problem has a solution even then, with every body changed by what does not fit.
        """
        import numpy as np

        lift = self._lift.x
        lift.array[:] = 0.0
        for bc in self._bcs:
            bc.set(lift.array)
        lift.scatter_forward()
        rows = _rows(self._residual, self._owned)
        excess, size = self._sums(rows), self._sums(np.abs(rows))
        first = self._lift.function_space.dofmap.index_map.local_range[0]
        lift.array[: self._owned] *= mixed_signs(first, self._owned)
        lift.scatter_forward()
        along = self._sums(np.abs(_rows(self._residual, self._owned)))
        allowed = EXCESS_TOLERANCE * size + ROUND_OFF * along
        allowed += self.report.noise() * self._volumes
        wrong = self.free & (np.abs(excess) > allowed)
        values = np.where(self.free, excess / self._volumes, 0.0)
        self._source.x.array[self._cell_dofs] = values[self._cells]
        if not wrong.any():
            return None
        body = int(np.flatnonzero(wrong)[0])
        return self.report.excess(float(excess[body]), self.regions(body))

    def sources(self) -> list[Any]:
        """Return, per free body, the owned rows of a unit source: what :meth:`spread` scales."""
        import numpy as np

        labels = self._labels[: self._owned]
        return [np.where(labels == body, self._weights, 0.0) for body in np.flatnonzero(self.free)]

    def slopes(self, other: Any) -> list[Any]:
        """Return, per free body, the derivative of its source with respect to another field.

        The owned values of a vector on the space of ``other``, at its present values.
        Collective.
        """
        import numpy as np
        import ufl

        if other not in self._slopes:
            slope = ufl.derivative(self._total, other, ufl.TestFunction(other.function_space))
            slope = ufl.algorithms.expand_derivatives(slope)
            self._slopes[other] = None if slope.empty() else self.context.form(slope)
        dofmap = other.function_space.dofmap
        owned = dofmap.index_map.size_local * dofmap.index_map_bs
        found = []
        for body in np.flatnonzero(self.free):
            if self._slopes[other] is None:
                found.append(np.zeros(owned))
                continue
            chosen = self._auxiliary[self._labels[self._auxiliary] == body]
            self._ones.x.array[:] = 0.0
            self._ones.x.array[chosen] = 1.0
            found.append(_rows(self._slopes[other], owned) / self._volumes[body])
        return found

    def follow(self, update: Callable[[], None]) -> Callable[[], None]:
        """Return ``update`` (of the prescribed values to a new time) followed by a balance."""

        def both() -> None:
            update()
            try:
                self.balance()
            except SimulationError as error:
                at = float(self.context.time.value)
                raise SimulationError(f"at t = {at:g} s: {error}", error.location) from error

        return both

    def hold(self, state: Any) -> None:
        """Prescribe, in the next solve, the values ``state`` has at the chosen unknowns."""
        self._pins.x.array[self._pinned] = state.x.array[self._pinned]

    def settle(self, state: Any) -> None:
        """Shift the auxiliary field of ``state`` to zero mean over each free body."""
        products = self._weights * state.x.array[: self._owned]
        means = self._sums(products) / self._volumes
        state.x.array[self._shifted] -= means[self._labels[self._shifted]]


class LevelledSteps:
    """A stepper whose every solution has the level of its auxiliary field settled.

    :meth:`advance` wraps the stepper's; everything else is the wrapped stepper's.
    """

    def __init__(self, stepper: Any, level: FreeLevel, states: tuple[Any, ...]) -> None:
        """Wrap ``stepper``; ``states`` are the functions that hold its solution, first its own."""
        self.stepper = stepper
        self.level = level
        self.states = states

    def __getattr__(self, name: str) -> Any:
        """Read the wrapped stepper's attributes (``newton``, ``residual``, ...)."""
        return getattr(self.stepper, name)

    def advance(self, new_time: float, dt: float, theta: float | None = None) -> Any:
        """Solve the step to ``new_time`` (s) and settle the level."""
        self.level.hold(self.states[0])
        self.stepper.advance(new_time, dt, theta)
        for state in self.states:
            self.level.settle(state)
        return self.states[0]


def _components(part: Any) -> list[Any]:
    """Return the scalar components of a part of a mixed test function."""
    import numpy as np

    return [part[i] for i in np.ndindex(*part.ufl_shape)] if part.ufl_shape else [part]
