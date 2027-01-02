r"""Iterative solver of a velocity and a pressure solved together (ADR 0077).

The linear systems of a flow, those of Stokes, of an iteration of Newton's method and of a time
step, are saddle points:

.. math::

    \begin{bmatrix} F & G \\ D & 0 \end{bmatrix}
    \begin{bmatrix} u \\ p \end{bmatrix} =
    \begin{bmatrix} b_u \\ b_p \end{bmatrix}, \qquad D = -G^T.

A direct factorisation of a 3D mesh fills its factors fast. :class:`SaddleSolver` solves them with
flexible GMRES instead, preconditioned by blocks from the right:

.. math:: p = \tilde S^{-1} r_p, \qquad u = \tilde F^{-1} (r_u - G p),

where :math:`S = -D F^{-1} G` is the Schur complement. With the exact inverses it would take two
iterations.

**The Schur complement** is approximated by the pressure convection-diffusion operator (Kay,
Loghin and Wathen 2002), with the term of the time derivative of Cahouet and Chabard (1988):

.. math::

    \tilde S^{-1} = M_{1/\mu}^{-1} + A^{-1} \left(\alpha + K M^{-1}\right), \qquad
    A_{ij} = \int \tfrac{1}{\rho} \nabla q_i \cdot \nabla q_j
    + \int_{\Gamma} \tfrac{\gamma}{\rho h} q_i q_j, \quad
    K_{ij} = \int q_i \, \mathbf{u} \cdot \nabla q_j
    - \int_{\mathbf{u} \cdot \mathbf{n} < 0} (\mathbf{u} \cdot \mathbf{n}) \, q_i q_j,

with :math:`\alpha` the factor of the new velocity in the time difference (1/s), zero in a
stationary step. Only the first term is left in Stokes flow: the mass matrix over the viscosity,
whose iterations do not depend on the mesh. The pressure of :math:`A` is held at zero where the
velocity is free (:math:`\Gamma`, an outlet), and :math:`K` has a term on what enters (Elman,
Silvester and Wathen 2014, section 9.2.2). It is held by a penalty and not in its unknowns: the
continuity equation has a row for each of these too, which nothing else would correct in short
time steps. The masses are solved by a few iterations of conjugate gradients, :math:`A` by a
cycle of algebraic multigrid (BoomerAMG).

**The velocity block** takes a cycle of smoothed-aggregation multigrid (GAMG) with the rigid
motions as near-null space. Its smoothers are three iterations of GMRES with an incomplete
factorisation on each process: those for symmetric matrices diverge where convection is strong
in a cell.

**Convergence.** The rows of the two fields have different units (N and m³/s), and a norm over
both would hide one. The rows of the continuity equation are therefore multiplied by a number
:math:`s`, the ratio of the mean sizes of the entries of :math:`F` and :math:`D`: an error of the
velocity then leaves residuals alike in both. GMRES stops when that norm fell by the tolerance.
The residual is computed again at the end from the matrix, and a solution that does not have it
is refused: nothing is returned that was not checked.

**In a coupled group** (ADR 0080) the other fields :math:`t_1, t_2, \dots` (a temperature, a
concentration) are solved first, one after the other, each by a multigrid cycle of its own block,
then the pressure as above, and the velocity with what they all do to it:

.. math:: u = \tilde F^{-1} \Bigl(r_u - G p - \sum_k B_k t_k\Bigr),

with :math:`B_k` the momentum equations in :math:`t_k` (buoyancy, a viscosity that follows the
temperature). What the velocity does to the others is left to GMRES.

petsc4py and dolfinx are imported inside the functions.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from itertools import count
from typing import TYPE_CHECKING, Any

from omphys.infrastructure.fenicsx.direct import note_failure

if TYPE_CHECKING:
    from omphys.infrastructure.fenicsx.context import FenicsxContext
    from omphys.infrastructure.fenicsx.fields import FieldForms

__all__ = [
    "GroupBlocks",
    "SaddleSolver",
    "SaddleWork",
    "SchurForms",
    "linear_options",
    "without_linear_options",
]

NEWTON_RTOL = 1.0e-3
"""Decrease of the residual of each linear system of Newton's method, which starts each from the
true residual. It is smaller where the continuity equation has much smaller entries than the
momentum's, so that what is left of the first does not hide the second in Newton's norm."""

RESTART = 50
"""Vectors kept by the flexible GMRES, two of the size of the system for each."""

GROUP_RESTART = 200
"""As :data:`RESTART`, in a coupled group. At a Rayleigh number of 1e5 the first iterations go to a
few slow modes of the buoyancy, which each restart forgets: 54 to 80 iterations without it, and
no convergence in 300 with 50 vectors. Only those used take memory."""

MAX_ITERATIONS = 300
"""Iterations after which a linear system is given up."""

MASS_ITERATIONS = 5
"""Iterations of the conjugate gradients on a mass matrix, scaled by its diagonal."""

RECHECK = 10.0
"""Largest residual computed again from the matrix, relative to the tolerance asked."""

_NUMBERS = count()  # of the PETSc options prefixes

VELOCITY_OPTIONS: dict[str, Any] = {
    "ksp_type": "preonly",
    "pc_type": "gamg",
    "mg_levels_ksp_type": "gmres",
    "mg_levels_ksp_max_it": 3,
    "mg_levels_pc_type": "bjacobi",
}
"""PETSc options of the solver of the velocity block (module docstring)."""


def without_linear_options(options: Mapping[str, Any]) -> dict[str, Any]:
    """Return SNES options with those of a linear solver that :class:`SaddleSolver` replaces."""
    kept = {k: v for k, v in options.items() if not k.startswith(("ksp_", "pc_"))}
    return {**kept, "ksp_type": "preonly", "pc_type": "none"}


def linear_options(schur: SchurForms | None, options: Mapping[str, Any]) -> Mapping[str, Any]:
    """Return the PETSc options of a linear solver: ``options``, or none for a flow by iterations.

    :meth:`SaddleSolver.install` replaces the solver later.
    """
    return options if schur is None else {"ksp_type": "preonly", "pc_type": "none"}


@dataclass(slots=True)
class SaddleWork:
    """Linear systems solved in a step, their iterations in all and those of the longest."""

    systems: int = 0
    iterations: int = 0
    most: int = 0

    def add(self, iterations: int) -> None:
        """Count one system."""
        self.systems += 1
        self.iterations += iterations
        self.most = max(self.most, iterations)

    def note(self, label: str) -> str:
        """Say how much work the solver of a physics did."""
        average = self.iterations / max(self.systems, 1)
        return (
            f"physics {label}: iterative linear solver (ADR 0077): {self.systems} systems, "
            f"{average:.0f} iterations on average, at most {self.most}"
        )


@dataclass(frozen=True, slots=True)
class SchurForms:
    r"""What approximates the Schur complement of a flow (module docstring), in UFL.

    Parameters
    ----------
    laplacian : Any
        :math:`A`, over the density, with its term where the velocity is free.
    mass : Any
        :math:`M`.
    viscous : Any, optional
        :math:`M_{1/\mu}`; ``None`` in a system without viscosity.
    transport : callable, optional
        ``transport(velocity)`` returns :math:`K`; ``None`` without a convective term.
    rate : Any, optional
        :math:`\alpha`, a number or a ``Constant``, in 1/s; ``None`` in a stationary step.
    tolerance : float
        The relative tolerance of the study.
    work : SaddleWork
        Counts the work of every solver of these forms, and of those made from them.
    """

    laplacian: Any
    mass: Any
    viscous: Any | None = None
    transport: Callable[[Any], Any] | None = None
    rate: Any | None = None
    tolerance: float = 1.0e-8
    work: SaddleWork = field(default_factory=SaddleWork)


@dataclass(frozen=True, slots=True)
class GroupBlocks:
    """Where the fields of a flow are in the block system of a coupled group (ADR 0080).

    Parameters
    ----------
    spaces : sequence
        The space of each block of the group.
    first : int
        The block of the velocity; that of the pressure comes next. Every other one is a field
        of another physics.
    weight : Any
        ``Constant`` that multiplies the equations of the flow in the group.
    """

    spaces: Sequence[Any]
    first: int
    weight: Any


class SaddleSolver:
    """The linear solver of a block system of a velocity and a pressure (module docstring).

    :meth:`install` puts it in the place of a PETSc ``KSP``, which calls :meth:`solve`. It holds
    no reference to that solver: a cycle would leave both to Python's collector, which frees them
    at different moments on different processes.

    Parameters
    ----------
    context : FenicsxContext
        The context the forms were built with.
    forms : FieldForms
        The block system, with its ``schur``.
    velocity : Any, optional
        The velocity at which Newton's method linearises the matrix; none for a linear system.
    group : GroupBlocks, optional
        The blocks of the coupled group whose system is solved; none for the flow on its own.
    """

    def __init__(
        self,
        context: FenicsxContext,
        forms: FieldForms,
        velocity: Any = None,
        group: GroupBlocks | None = None,
    ) -> None:
        assert forms.schur is not None
        self.failed = False
        """Whether the last system was given up."""
        self._work = forms.schur.work
        self._tolerance = forms.schur.tolerance
        self._newton = velocity is not None
        self._parts = _Preconditioner(context, forms, velocity, group)
        self._outer: Any = None
        self._rows: _ScaledRows | None = None

    def install(self, solver: Any) -> None:
        """Make a PETSc ``KSP`` solve with this."""
        solver.setType("python")
        solver.setPythonContext(self)
        solver.getPC().setType("none")

    def destroy(self, _: Any = None) -> None:
        """Free everything this holds of PETSc; called by PETSc when it frees the solver.

        Collective. Left to Python, under MPI these objects would stay in PETSc's list of garbage
        for good, and keep MPI communicators, of which MPICH has 2048: a process was ended, without
        a word, after some 90 flows. Another solver with this (that of the continuation, or a new
        one in the place of one that broke) makes them again.
        """
        if self._outer is not None:
            self._outer.destroy()
        if self._rows is not None:
            self._rows.forget()
        self._outer = self._rows = None
        self._parts.forget()

    @property
    def scale(self) -> float:
        """The factor :math:`s` of the continuity rows, once a system was solved."""
        return self._parts.scale

    def solve(self, solver: Any, b: Any, x: Any) -> None:
        """Solve ``A x = b``; called by PETSc."""
        from petsc4py import PETSc

        matrix = solver.getOperators()[0]
        reasons = PETSc.KSP.ConvergedReason
        self.failed = False
        note_failure("")
        x.set(0.0)
        size = b.norm()
        if size == 0.0:
            solver.setConvergedReason(reasons.CONVERGED_ATOL)
            return
        if not (math.isfinite(size) and self._parts.update(matrix)):  # said by who asked
            solver.setConvergedReason(reasons.DIVERGED_NANORINF)
            return
        if self._rows is None:
            self._rows = _ScaledRows(b)
            self._build(matrix)
        self._rows.take(matrix, self._parts)
        right = b.duplicate()
        right.pointwiseMult(b, self._rows.factors)
        rtol = self._tolerance
        if self._newton:
            rtol = max(rtol, NEWTON_RTOL * min(1.0, self.scale))
        self._outer.setTolerances(rtol=rtol, atol=0.0, max_it=MAX_ITERATIONS)
        try:
            self._outer.solve(right, x)
        except PETSc.Error:  # halfway through, they cannot be used again
            self.destroy()
            raise
        if kernel := matrix.getNullSpace():
            kernel.remove(x)
        iterations = int(self._outer.getIterationNumber())
        reason = int(self._outer.getConvergedReason())
        if reason > 0:
            left = right.duplicate()
            self._rows.mult(None, x, left)
            left.aypx(-1.0, right)
            if not left.norm() <= RECHECK * rtol * right.norm():
                reason = int(reasons.DIVERGED_BREAKDOWN)
            left.destroy()
        right.destroy()
        self._work.add(iterations)
        solver.setIterationNumber(iterations)
        solver.setConvergedReason(reason)
        if reason <= 0:
            self.failed = True
            note_failure(self._explain(iterations))

    def _build(self, matrix: Any) -> None:
        """Make the outer Krylov solver."""
        from petsc4py import PETSc

        operator = PETSc.Mat().createPython(matrix.getSizes(), self._rows, comm=matrix.comm)
        operator.setUp()
        self._outer = PETSc.KSP().create(matrix.comm)
        self._outer.setOperators(operator)
        operator.destroy()  # the solver keeps it
        self._outer.setType("fgmres")
        self._outer.setGMRESRestart(RESTART if self._parts.alone else GROUP_RESTART)
        self._outer.getPC().setType("python")
        self._outer.getPC().setPythonContext(self._parts)

    @staticmethod
    def _explain(iterations: int) -> str:
        return (
            f"the iterative solver of the flow gave up after {iterations} iterations without "
            "reaching its tolerance, and no result is given. It is made for low and moderate "
            "Reynolds and Rayleigh numbers: use a finer mesh, a transient step (or a smaller time "
            "step), or linear_solver: direct if the memory allows it"
        )


class _ScaledRows:
    """The matrix with the rows of the pressure multiplied by the scale: a PETSc shell matrix."""

    def __init__(self, like: Any) -> None:
        self.factors = like.duplicate()
        self._matrix: Any = None

    def take(self, matrix: Any, parts: _Preconditioner) -> None:
        """Use this matrix, and the scale of its blocks."""
        self._matrix = matrix
        self.factors.set(1.0)
        with parts.block(self.factors, parts.pressure) as rows:
            rows.set(parts.scale)

    def forget(self) -> None:
        """Free the factors and let go of the matrix."""
        self.factors.destroy()
        self._matrix = None

    def mult(self, _: Any, x: Any, y: Any) -> None:
        """Multiply; called by PETSc."""
        self._matrix.mult(x, y)
        y.pointwiseMult(y, self.factors)


class _Preconditioner:
    """The approximate inverses of the blocks (module docstring): a PETSc shell preconditioner."""

    def __init__(
        self,
        context: FenicsxContext,
        forms: FieldForms,
        velocity: Any,
        group: GroupBlocks | None = None,
    ) -> None:
        assert forms.schur is not None
        self._context, self._schur = context, forms.schur
        self._spaces = forms.spaces if group is None else group.spaces
        self._weight = None if group is None else group.weight
        self.velocity = 0 if group is None else group.first
        """The block of the velocity."""
        self.pressure = self.velocity + 1
        self.alone = group is None
        """Whether the system is the flow's own, not a coupled group's."""
        self._others = [
            k for k in range(len(self._spaces)) if k not in (self.velocity, self.pressure)
        ]
        self._constant, self._constant_parts = forms.constant, forms.constant_parts
        self._transport = None
        if velocity is not None and forms.schur.transport is not None:
            self._transport = context.form(forms.schur.transport(velocity))
        self.scale = 1.0
        self._sets: list[Any] = []
        self._state = -1
        self._blocks: dict[str, Any] = {}
        self._solvers: dict[str, Any] = {}
        self._prefix = f"omphys_saddle_{next(_NUMBERS)}_"
        self._kernel: Any = None  # of the Laplacian

    @contextmanager
    def block(self, vector: Any, number: int) -> Iterator[Any]:
        """Give the part of a vector that belongs to a field."""
        part = vector.getSubVector(self._sets[number])
        try:
            yield part
        finally:
            vector.restoreSubVector(self._sets[number], part)

    def forget(self) -> None:
        """Free the blocks and their solvers; the next matrix makes them again."""
        for item in (*self._solvers.values(), *self._blocks.values(), *self._sets):
            item.destroy()
        if self._kernel is not None:
            self._kernel.destroy()
        self._sets, self._blocks, self._solvers = [], {}, {}
        self._state, self._kernel = -1, None

    def update(self, matrix: Any) -> bool:
        """Take the blocks of the matrix if it changed; say whether they are finite."""
        from petsc4py import PETSc

        from omphys.infrastructure.fenicsx.fieldsplit import split_index_sets

        if not self._sets:
            self._sets = split_index_sets(self._spaces, matrix.getOwnershipRange()[0])
            self._build_schur(matrix.comm)
        state = matrix.stateGet()
        if state == self._state:
            return True
        blocks = self._blocks
        rows, columns = self._sets[self.velocity], self._sets[self.pressure]
        for name, split in (("F", rows), ("G", columns)):
            blocks[name] = matrix.createSubMatrix(rows, split, blocks.get(name))
        blocks["F"].setBlockSize(self._spaces[self.velocity].dofmap.index_map_bs)
        for place, k in enumerate(self._others):  # the blocks that _apply_ uses
            for j in (*self._others[: place + 1], None):
                name = _pair("u", k) if j is None else _pair(k, j)
                split = rows if j is None else self._sets[k]
                column = self._sets[k if j is None else j]
                blocks[name] = matrix.createSubMatrix(split, column, blocks.get(name))
        continuity = matrix.createSubMatrix(columns, rows)
        sizes = [
            block.norm(PETSc.NormType.FROBENIUS) / math.sqrt(block.getSize()[0])
            for block in (blocks["F"], continuity)
        ]
        continuity.destroy()
        if not all(map(math.isfinite, sizes)):
            return False
        self.scale = sizes[0] / sizes[1]
        if self._transport is not None:
            self._assemble_transport()
        self._set_solver("F", rigid=True)
        for k in self._others:
            self._set_solver(_pair(k, k))
        self._state = state
        return True

    def _set_solver(self, name: str, *, rigid: bool = False) -> None:
        """Set up the solver of a diagonal block, again for each matrix."""
        from petsc4py import PETSc

        from omphys.infrastructure.fenicsx.fieldsplit import rigid_body_modes
        from omphys.infrastructure.fenicsx.options import options_restored

        matrix, prefix = self._blocks[name], f"{self._prefix}{name}_"
        with options_restored():
            database = PETSc.Options()
            for option, value in VELOCITY_OPTIONS.items():
                database.setValue(f"{prefix}{option}", value)
            if name not in self._solvers:
                if rigid:
                    modes, vectors = rigid_body_modes(self._spaces[self.velocity])
                    matrix.setNearNullSpace(modes)
                    for item in (modes, *vectors):  # the matrix keeps them
                        item.destroy()
                solver = self._solvers[name] = PETSc.KSP().create(matrix.comm)
                solver.setOptionsPrefix(prefix)
                solver.setOperators(matrix)
                solver.setFromOptions()
            self._solvers[name].setOperators(matrix)
            self._solvers[name].setUp()

    def _build_schur(self, comm: Any) -> None:
        """Assemble the matrices of the pressure that never change, and make their solvers."""
        from petsc4py import PETSc

        schur = self._schur
        for name, form in (("viscous", schur.viscous), ("mass", schur.mass)):
            if form is None or (name == "mass" and self._transport is None):
                continue
            solver = self._solvers[name] = PETSc.KSP().create(comm)
            matrix = self._assembled(form)
            solver.setOperators(matrix)
            matrix.destroy()  # the solver keeps it
            solver.setType("cg")
            solver.getPC().setType("jacobi")
            solver.setNormType(PETSc.KSP.NormType.NONE)
            solver.setTolerances(max_it=MASS_ITERATIONS)
        if schur.rate is None and self._transport is None:
            return
        laplacian = self._assembled(schur.laplacian)
        if self._constant is not None:
            self._kernel = _constants(laplacian, self._constant_parts)
            laplacian.setNullSpace(self._kernel)
        solver = self._solvers["laplacian"] = PETSc.KSP().create(comm)
        solver.setOperators(laplacian)
        laplacian.destroy()
        solver.setType("preonly")
        solver.getPC().setType("hypre")
        solver.getPC().setHYPREType("boomeramg")

    def _assembled(self, form: Any) -> Any:
        """Return an assembled matrix of the pressure."""
        from dolfinx.fem.petsc import assemble_matrix

        matrix = assemble_matrix(self._context.form(form))
        matrix.assemble()
        return matrix

    def _assemble_transport(self) -> None:
        """Assemble :math:`K` at the present velocity."""
        from dolfinx.fem.petsc import assemble_matrix, create_matrix

        if "K" not in self._blocks:
            self._blocks["K"] = create_matrix(self._transport)
        matrix = self._blocks["K"]
        matrix.zeroEntries()
        assemble_matrix(matrix, self._transport)
        matrix.assemble()

    def apply(self, _: Any, r: Any, z: Any) -> None:
        """Apply the inverse of the block triangle; called by PETSc."""
        found: dict[int, Any] = {}
        for place, k in enumerate(self._others):
            found[k] = self._solved(_pair(k, k), r, k, [
                (_pair(k, j), found[j]) for j in self._others[:place]
            ])  # fmt: skip
        with self.block(r, self.pressure) as rows:
            right = rows.copy()
        right.scale(1.0 / self.scale)
        if self._weight is not None:
            right.scale(1.0 / float(self._weight.value))
        found[self.pressure] = self._schur_inverse(right)
        right.destroy()
        terms = [("G", found[self.pressure]), *((_pair("u", k), found[k]) for k in self._others)]
        found[self.velocity] = self._solved("F", r, self.velocity, terms)
        for number, part in found.items():
            with self.block(z, number) as rows:
                part.copy(rows)
            part.destroy()

    def _solved(self, name: str, r: Any, number: int, terms: Sequence[tuple[str, Any]]) -> Any:
        """Solve a diagonal block for its part of ``r`` less the ``terms`` of other fields."""
        with self.block(r, number) as rows:
            left = rows.copy()
        found = left.duplicate()
        for block, values in terms:
            self._blocks[block].mult(values, found)
            left.axpy(-1.0, found)
        self._solvers[name].solve(left, found)
        left.destroy()
        return found

    def _schur_inverse(self, right: Any) -> Any:
        """Return the approximate inverse of the Schur complement times ``right``."""
        found = right.duplicate()
        found.set(0.0)
        if "viscous" in self._solvers:
            self._solvers["viscous"].solve(right, found)
        if "laplacian" not in self._solvers:
            return found
        load, work = right.duplicate(), right.duplicate()
        load.set(0.0)
        rate = self._schur.rate
        if rate is not None:
            load.axpy(float(getattr(rate, "value", rate)), right)
        if self._transport is not None:
            self._solvers["mass"].solve(right, work)
            self._blocks["K"].multAdd(work, load, load)
        if self._kernel is not None:
            self._kernel.remove(load)
        self._solvers["laplacian"].solve(load, work)
        found.axpy(1.0, work)
        load.destroy()
        work.destroy()
        return found


def _pair(row: int | str, column: int) -> str:
    """Name the block of the equations of one field in another."""
    return f"A{row}_{column}"


def _constants(matrix: Any, parts: Sequence[Any]) -> Any:
    """Return the null space of a Laplacian with a free constant, or with one in each part."""
    import numpy as np
    from petsc4py import PETSc

    if not len(parts):
        return PETSc.NullSpace().create(constant=True, comm=matrix.comm)
    vectors = []
    for rows in parts:
        vector = matrix.createVecRight()
        values = np.zeros(vector.getLocalSize())
        values[rows[rows < len(values)]] = 1.0
        vector.setArray(values)
        vector.normalize()
        vectors.append(vector)
    kernel = PETSc.NullSpace().create(vectors=vectors, comm=matrix.comm)
    for vector in vectors:  # the null space keeps them
        vector.destroy()
    return kernel
