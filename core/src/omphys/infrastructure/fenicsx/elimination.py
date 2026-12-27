r"""Periodic constraints of a physics with several fields, eliminated from its matrix (ADR 0052).

The degrees of freedom of the targets follow those of the sources, field by field
(:func:`~omphys.infrastructure.fenicsx.constraints.tied_fields`, which every constrained solve
shares). Written for all of them,

.. math:: x = P y + g,

with :math:`P` the identity on the independent ones, the weights of the masters in the row of
a slave, nothing in its column, and :math:`g` what the slaves take from prescribed values.
The system is assembled whole, on the formulation's own spaces, by the same code as without
constraints; what is solved is

.. math:: P^T A P \, y = P^T (b - A g), \qquad P^T F(P y + g) = 0,

with a one on the diagonal of the slaves, whose entries of :math:`y` mean nothing. Since the
unknown is :math:`y`, the norms and the line search of Newton's method see the system that is
solved.

``dolfinx_mpc`` 0.11, which the other solve paths use, assembles blocks only as a nest of
matrices, and its Newton solver for blocks calls a function that dolfinx 0.11 does not have.
dolfinx is imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from omphys.infrastructure.fenicsx.blocks import bcs_by_block
from omphys.infrastructure.fenicsx.constraints import TiedFields, tied_fields

__all__ = ["BlockElimination", "ReducedMatrix", "ReducedProblem", "block_elimination"]


def block_elimination(
    context: Any, spaces: Sequence[Any], bcs: Sequence[Any]
) -> BlockElimination | None:
    """Return the elimination of the fields of ``context.setup``; ``None`` without constraints.

    ``spaces`` are those of the fields and ``bcs`` their Dirichlet conditions. Collective.

    Raises
    ------
    SimulationError
        As :func:`~omphys.infrastructure.fenicsx.constraints.periodic_space`.
    """
    tied = tied_fields(context.model, context, context.setup, spaces, bcs_by_block(spaces, bcs))
    return None if tied is None else BlockElimination(spaces, tied)


class BlockElimination:
    """The map ``x = P y + g`` of a block system (see the module docstring).

    Parameters
    ----------
    spaces : sequence
        The space of each block.
    tied : TiedFields
        What each block's dependent degrees of freedom follow.
    """

    def __init__(self, spaces: Sequence[Any], tied: TiedFields) -> None:
        from dolfinx.fem.petsc import create_vector

        self.spaces = list(spaces)
        self.entry = tied.entry
        self.notes = tied.notes
        self.slaves = [tie.free[0] for tie in tied.ties]
        """The owned dependent degrees of freedom of each block (local numbers)."""
        self._ties = tied.ties
        numbers = _Numbers(self.spaces)
        self.matrix = numbers.prolongation([tie.free for tie in tied.ties])
        """``P``."""
        known = [tie.known for tie in tied.ties]
        self._all = None  # P with the prescribed masters too
        self.offset = None
        """``g`` as a vector of the block system; ``None`` when it is zero."""
        self._work = [create_vector(self.spaces, kind="mpi") for _ in range(2)]
        if any(tie.offset is not None for tie in tied.ties):
            self._all = numbers.prolongation(
                [_joined(a, b) for a, b in zip((t.free for t in tied.ties), known, strict=True)]
            )
            self.offset = create_vector(self.spaces, kind="mpi")
            self.refresh()

    def refresh(self) -> None:
        """Read the present Dirichlet values into :attr:`offset` (collective; before a solve)."""
        from dolfinx import fem
        from dolfinx.fem.petsc import assign

        if self.offset is None:
            return
        shares = []
        for tie, space in zip(self._ties, self.spaces, strict=True):
            if tie.offset is None:
                shares.append(fem.Function(space))
                continue
            tie.offset.refresh()
            shares.append(tie.offset.function)
        assign(shares, self.offset)

    def expand(self, y: Any, x: Any, *, offset: bool = True) -> None:
        """Set the block vector ``x`` to ``P y + g``, ghosts included (``g`` with ``offset``)."""
        from petsc4py import PETSc

        self.matrix.mult(y, x)
        if offset and self.offset is not None:
            x.getArray()[:] += self.offset.getArray(readonly=True)
        x.ghostUpdate(addv=PETSc.InsertMode.INSERT, mode=PETSc.ScatterMode.FORWARD)

    def complete(self, u: Sequence[Any], *, offset: bool = True) -> None:
        """Set the dependent values of the functions ``u`` from the others (collective).

        ``offset=False`` leaves out the share of the prescribed masters.
        """
        from dolfinx.fem.petsc import assign

        y, x = self._work
        assign(list(u), y)
        self.expand(y, x, offset=offset)
        assign(x, list(u))

    def gather(self, block: int, rows: Any, *, prescribed: bool = False) -> Any:
        r"""Return :math:`P^T` applied to the owned rows of one block (an array; collective).

        The rows of the slaves go to their masters. Those with prescribed values have no
        equation, and what the slaves would give them is dropped unless ``prescribed``.
        """
        r, gathered = self._work
        sizes = [s.dofmap.index_map.size_local * s.dofmap.index_map_bs for s in self.spaces]
        first = sum(sizes[:block])
        own = slice(first, first + sizes[block])
        r.getArray()[:] = 0.0
        r.getArray()[own] = rows
        matrix = self._all if prescribed and self._all is not None else self.matrix
        matrix.multTranspose(r, gathered)
        return gathered.getArray(readonly=True)[own].copy()

    def reduce(self, problem: Any) -> ReducedProblem:
        """Return the reduced problem of a block ``NonlinearProblem`` of dolfinx."""
        return ReducedProblem(problem, self)

    def slave_rows(self) -> Any:
        """Global rows, in the block matrix, of the owned slaves of every block."""
        import numpy as np

        first = self.matrix.getOwnershipRange()[0]
        rows = []
        for space, slaves in zip(self.spaces, self.slaves, strict=True):
            rows.append(first + np.asarray(slaves, dtype=np.int64))
            first += space.dofmap.index_map.size_local * space.dofmap.index_map_bs
        return np.concatenate(rows)


class ReducedMatrix:
    """``P^T A P`` with a one on the diagonal of the slaves, kept in one matrix.

    Parameters
    ----------
    full : petsc4py.PETSc.Mat
        ``A``, as created; its nonzero pattern is that of ``form``.
    form : list of list
        The compiled bilinear forms of ``A``, assembled once here: without entries, the
        pattern that dolfinx reserved would be lost.
    elimination : BlockElimination
        ``P``.
    """

    def __init__(self, full: Any, form: Any, elimination: BlockElimination) -> None:
        import numpy as np
        from dolfinx.fem.petsc import assemble_matrix
        from petsc4py import PETSc

        self.full = full
        self.elimination = elimination
        assemble_matrix(full, form)
        full.assemble()
        self._product = full.ptap(elimination.matrix)
        rows = elimination.slave_rows()
        low, high = elimination.matrix.getOwnershipRange()
        ones = np.zeros(high - low)  # every row has its entry, for :meth:`pin`
        ones[rows - low] = 1.0
        self._ones = PETSc.Mat().createAIJ(
            full.getSizes(),
            csr=(
                np.arange(high - low + 1, dtype=PETSc.IntType),
                np.arange(low, high, dtype=PETSc.IntType),
                ones,
            ),
            comm=full.comm,
        )
        self._ones.assemble()
        self.matrix = self._product.duplicate(copy=True)
        """The reduced matrix."""
        self.matrix.axpy(1.0, self._ones, PETSc.Mat.Structure.DIFFERENT_NONZERO_PATTERN)

    def pin(self, kernel: Sequence[Any]) -> None:
        """Make a singular matrix regular, given vectors of its kernel with no row in common.

        A one is added on the diagonal of one row of each vector, from the next :meth:`update`
        on. The kernel is that of the transpose too (a constant pressure), and a right-hand side
        that has a solution is orthogonal to it, so the solution is one of the singular system:
        that with a zero in those rows. The factorisation then has no null pivot to detect,
        which it does by a threshold that round-off may cross. Collective.
        """
        import numpy as np
        from mpi4py import MPI
        from petsc4py import PETSc

        low, high = self.matrix.getOwnershipRange()
        for vector in kernel:
            own = np.flatnonzero(vector.getArray(readonly=True))
            first = low + int(own[0]) if len(own) else self.matrix.getSize()[0]
            row = self.matrix.comm.tompi4py().allreduce(first, op=MPI.MIN)
            if low <= row < high:
                self._ones.setValue(row, row, 1.0, addv=PETSc.InsertMode.INSERT_VALUES)
        self._ones.assemble()

    def update(self) -> None:
        """Compute the reduced matrix from the present values of the full one (collective)."""
        from petsc4py import PETSc

        subset = PETSc.Mat.Structure.SUBSET_NONZERO_PATTERN
        self.full.ptap(self.elimination.matrix, result=self._product)
        self.matrix.zeroEntries()
        self.matrix.axpy(1.0, self._product, subset)
        self.matrix.axpy(1.0, self._ones, subset)


class ReducedProblem:
    """A block ``NonlinearProblem`` of dolfinx whose SNES solves the reduced system.

    It has the attributes :class:`~omphys.infrastructure.fenicsx.nonlinear.NewtonSolver` and its
    helpers use: ``solver``, ``x``, ``A``, ``P_mat`` and ``u``. An evaluation leaves the
    functions ``u`` complete. The callbacks keep no reference to the problem: a cycle would
    leave its PETSc objects to Python's collector, which runs at different moments on
    different processes (see ``nonlinear._PseudoTransient``).
    """

    P_mat = None

    def __init__(self, problem: Any, elimination: BlockElimination) -> None:
        self.solver = problem.solver
        self.x = problem.x
        self.u = problem.u
        self._problem = problem  # owns the PETSc objects
        reduced = ReducedMatrix(problem.A, problem.J, elimination)
        self._reduced = reduced
        self.A = reduced.matrix
        state, rows = problem.x.duplicate(), problem.b
        self._vector = problem.b.duplicate()
        assemble_rows, _, row_data = self.solver.getFunction()[1]
        assemble_matrix, _, matrix_data = self.solver.getJacobian()[2]

        def residual(snes: Any, y: Any, b: Any) -> None:
            elimination.expand(y, state)
            assemble_rows(snes, state, rows, **row_data)
            elimination.matrix.multTranspose(rows, b)

        def jacobian(snes: Any, y: Any, _: Any, __: Any) -> None:
            elimination.expand(y, state)
            assemble_matrix(snes, state, reduced.full, None, **matrix_data)
            reduced.update()

        self.solver.setFunction(residual, self._vector)
        self.solver.setJacobian(jacobian, self.A)

    def pin(self, kernel: Sequence[Any]) -> None:
        """As :meth:`ReducedMatrix.pin`."""
        self._reduced.pin(kernel)


class _Numbers:
    """Global numbers of the block matrix: each process holds its rows field after field."""

    def __init__(self, spaces: Sequence[Any]) -> None:
        import numpy as np

        self.spaces = spaces
        self.comm = spaces[0].mesh.comm
        own = [s.dofmap.index_map.size_local * s.dofmap.index_map_bs for s in spaces]
        self.sizes = np.array(self.comm.allgather(own), dtype=np.int64)
        """Owned rows, by process and field."""
        ends = np.cumsum(self.sizes.reshape(-1)).reshape(self.sizes.shape)
        self.first = ends - self.sizes
        """First row of each process and field."""

    def block(self, field: int, numbers: Any) -> Any:
        """Return the rows of global degrees of freedom of a field's own space."""
        import numpy as np

        starts = np.cumsum(self.sizes[:, field]) - self.sizes[:, field]
        # a process without rows starts where the next one does: "right" picks the latter
        owner = np.searchsorted(starts, numbers, side="right") - 1
        return self.first[owner, field] + numbers - starts[owner]

    def prolongation(self, ties: Sequence[tuple[Any, Any, Any, Any]]) -> Any:
        """Return the matrix ``P`` of some relations, one per field (:class:`FieldTie`)."""
        import numpy as np
        from petsc4py import PETSc

        rank = self.comm.rank
        local = int(self.sizes[rank].sum())
        rows, columns, values = [], [], []
        for field, (slaves, entry, masters, weights) in enumerate(ties):
            start = int(self.first[rank, field] - self.first[rank, 0])
            free = np.setdiff1d(np.arange(self.sizes[rank, field]), slaves)
            rows += [start + free, start + np.asarray(slaves, dtype=np.int64)[entry]]
            columns += [self.first[rank, field] + free, self.block(field, masters)]
            values += [np.ones(len(free)), weights]
        row, column = np.concatenate(rows), np.concatenate(columns)
        order = np.lexsort((column, row))
        starts = np.concatenate([[0], np.cumsum(np.bincount(row, minlength=local))])
        size = (local, int(self.sizes.sum()))
        matrix = PETSc.Mat().createAIJ(
            (size, size),
            csr=(
                starts.astype(PETSc.IntType),
                column[order].astype(PETSc.IntType),
                np.concatenate(values)[order],
            ),
            comm=self.comm,
        )
        matrix.assemble()
        return matrix


def _joined(
    free: tuple[Any, Any, Any, Any], known: tuple[Any, Any, Any, Any]
) -> tuple[Any, Any, Any, Any]:
    """Return a relation with the entries of both, which have the same slaves."""
    import numpy as np

    masters, coefficients, owners = (
        np.concatenate([a, b]) for a, b in zip(free[1:], known[1:], strict=True)
    )
    return free[0], masters, coefficients, owners
