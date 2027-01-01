r"""One physics that solves several fields together, one block per field (ADR 0033, option 2a).

A physics whose interface declares more than one field (the velocity and the
pressure of a flow) is formulated with one space per field: its formulation
defines ``fields(context, setup)`` (:class:`SeveralFields`) and returns
:class:`FieldForms`, the block system

.. math::

    \sum_j a_{ij}(u_j, v_i) + N_i(u_0, \ldots, u_n; v_i) = L_i(v_i),

one row and one column per field. :func:`solve_fields` solves it in a stationary
step and gives the backend one :class:`FieldResult` per field, so each has its own
output files, probes, summary and region aggregates.

**Linear part first.** Without nonlinear terms the block system is solved once.
With them, its linear part gives the start of Newton's method (for a flow: Stokes
flow), which satisfies the essential conditions and every row that is linear.

**Convergence.** The fields and the rows have different units (m/s and Pa; N and
m³/s), so the norms SNES measures over the whole system may hide a field: a
pressure of 1e5 Pa makes a relative step of 1e-8 larger than a velocity of 1 mm/s.
:class:`FieldControl` therefore replaces SNES's test. A field whose diagonal block
is empty is an *algebraic* unknown (a pressure: a Lagrange multiplier); the others
are *evolving*. Newton's method stops when

- the whole residual fell by the relative tolerance (as
  :mod:`~omphys.infrastructure.fenicsx.nonlinear` measures it), and so did each row
  of the evolving fields on its own;
- or those rows are at round-off, below :data:`ROUND_OFF` times the norm of their
  terms at the start (:math:`\|a_{ij} u_j\|`, :math:`\|L_i\|`): the linear solution is
  then the solution (Poiseuille flow, whose convective term vanishes);
- or the step of each evolving field is below ``STEP_TOLERANCE`` times that field;
- or the study's ``absolute_tolerance``, if given, is met.

**A field known up to a constant.** ``FieldForms.constant`` names a field whose
constants are in the kernel of the system (the pressure when every boundary
prescribes the velocity). A number on the diagonal of one of its rows makes the matrix
regular (:mod:`~omphys.infrastructure.fenicsx.regular`); ``FieldForms.settle`` then
sets the level of the field. Where the mesh of the physics is in separate parts each may
have a constant of its own: ``FieldForms.constant_parts``, one null vector each. The
formulation must return a compatible right-hand side (its rows of that field add up to
zero, over each part, at the prescribed values).

Transient steps are those of :mod:`~omphys.infrastructure.fenicsx.fields_transient`, and a
coupled group takes such a physics as a member
(:mod:`~omphys.infrastructure.fenicsx.fields_member`,
:mod:`~omphys.infrastructure.fenicsx.fields_block`).

**Periodic constraints** (ADR 0052). ``FieldForms.constraint`` eliminates the dependent degrees
of freedom from the assembled system (:mod:`~omphys.infrastructure.fenicsx.elimination`).

**Iterative solver** (ADR 0077). ``FieldForms.schur`` puts
:mod:`~omphys.infrastructure.fenicsx.saddle` in the place of the direct solver. The matrix then
stays singular where the pressure is known up to a constant. The linear systems are solved to a
tolerance, so the residuals do not reach round-off: a row is done when it is below the study's
relative tolerance times the norm of its terms, and the algebraic rows are judged too. There is
no pseudo-transient continuation, whose terms in the pressure the preconditioner does not have.

Not yet: eigenvalue steps, events, state variables, contact interfaces, co-simulation, and
periodic constraints in a monolithic group or with an iterative solver; each is refused with a
message.
dolfinx is imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, ExitStack, contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from omphys.application.ports.simulation import (
    FieldSummary,
    MeshedGeometry,
    SimulationError,
)
from omphys.domain.model import SimulationModel
from omphys.domain.physics import PhysicsSetup
from omphys.domain.study import (
    LinearSolver,
    SolverSettings,
    Stationary,
    Step,
    StepStatistics,
    Transient,
)
from omphys.infrastructure.fenicsx.blocks import bcs_by_block, block_action, block_norms
from omphys.infrastructure.fenicsx.boundary_series import BoundarySeries, output_instants
from omphys.infrastructure.fenicsx.context import (
    BoundaryIntegrand,
    BoundaryReaction,
    FenicsxContext,
)
from omphys.infrastructure.fenicsx.derived import DerivedOutput
from omphys.infrastructure.fenicsx.elimination import BlockElimination, block_elimination
from omphys.infrastructure.fenicsx.nonlinear import (
    STATIONARY_ADVICE,
    STEP_TOLERANCE,
    NewtonSolver,
    NewtonStatistics,
    copy_field,
    newton_options,
    restore,
    snapshot,
)
from omphys.infrastructure.fenicsx.output import FieldOutput, value_range
from omphys.infrastructure.fenicsx.probes import ProbeOutput, ProbePoints
from omphys.infrastructure.fenicsx.reaction import Reactions
from omphys.infrastructure.fenicsx.region_series import RegionSeries
from omphys.infrastructure.fenicsx.regular import pin_newton
from omphys.infrastructure.fenicsx.saddle import SaddleSolver, SchurForms, linear_options
from omphys.infrastructure.fenicsx.table_range import TableDeparture, TableRangeMonitor

if TYPE_CHECKING:
    from omphys.infrastructure.fenicsx.fields_transient import FieldStepper

__all__ = [
    "FIELD_KEY",
    "FieldForms",
    "FieldResult",
    "SeveralFields",
    "field_key",
    "has_several_fields",
    "refuse_several_fields",
    "solve_fields",
    "solve_forms",
]

FIELD_KEY = ".field."
"""Between the physics label and the field name, in the solved states, for the fields of a
physics after its first (whose key is the label itself, as for a physics with one field)."""

ROUND_OFF = 1.0e-13
"""Residual of a row, relative to the norm of its terms, taken as round-off."""

MOVED = 1.0e-2
"""Relative change of the initial fields, made consistent, above which a note says so."""

WITHOUT_CONTINUATION = (
    "linear_solver: iterative has no continuation to help Newton's method: march to the steady "
    "state with a transient step, use linear_solver: direct if the memory allows it, or try a "
    "finer mesh or a lower Reynolds number"
)
"""What to do when Newton's method fails with the iterative solver in a stationary step."""

LARGE_3D = 40_000
"""Unknowns of a 3D system from which a run with the direct solver points to the iterative one,
where the physics takes it. In the flows of ADR 0077 the direct solver took 0.8 to 1.0 GB there,
about twice the memory of the iterative one, in a similar time."""

LARGE_3D_GROUP = 80_000
"""As :data:`LARGE_3D`, for a monolithic group with a flow. In the heated cube of ADR 0080, with
82 392 unknowns, the direct solver took 1.51 GB and the iterative one 0.66 GB, in a time a third
longer; with 75 189, at a lower Rayleigh number, in half the time."""

PICARD_CHANGE = 0.01
"""Relative change of an evolving field at which Picard iterations give way to Newton's method."""

PICARD_NEAR = 0.1
"""The same once the change has stopped falling: at high Reynolds numbers they never settle."""

PICARD_PATIENCE = 5
"""Picard iterations without a smaller change after which it is taken to have stopped falling.
Handed over at the first one that grows, a flow behind a step ended in another solution."""

LOOSE_STEP = 1.0e-6
"""Largest relative step of an evolving field accepted when a line search ends the solve."""


def field_key(label: str, name: str) -> str:
    """Key, in the solved states, of a field of a physics after its first."""
    return f"{label}{FIELD_KEY}{name}"


def has_several_fields(setup: PhysicsSetup) -> bool:
    """Whether the physics solves more than one field, so with one block per field."""
    return setup.several_fields


@dataclass(slots=True)
class FieldForms:
    """The block system of a physics with several fields (see the module docstring).

    Parameters
    ----------
    names : tuple of str
        The fields, in the order of the interface's ``variables``.
    spaces : list
        The dolfinx space of each field.
    a : list of list
        UFL bilinear forms ``a[i][j]`` (test function of field ``i``, trial function
        of field ``j``); ``None`` for an empty block.
    L : list
        UFL linear form of each row.
    bcs : list
        Dirichlet conditions of every field; where two share a degree of freedom
        the last one holds.
    nonlinear : callable, optional
        ``nonlinear(u)`` returns the nonlinear terms of each row (``None`` for a row
        without any), built on the list of functions ``u``; none when omitted.
    picard : callable, optional
        ``picard(w)`` returns, as ``a``, the bilinear blocks that stand for the nonlinear terms
        with their coefficients held at the functions ``w``: those terms themselves where the
        fields are ``w``. For ``solver.picard_iterations``.
    constant : int, optional
        Index of a field known only up to a constant.
    constant_parts : sequence of array of int
        Local degrees of freedom of that field in each separate part of the mesh whose
        constant is unknown; empty for one constant over the whole field.
    settle : callable, optional
        ``settle(u)``, called with the solution before anything reads it, e.g. to set
        the level of the field ``constant``.
    mass : list, optional
        UFL bilinear form of the mass of each field (``m(du/dt, v)`` in its row), ``None``
        for an algebraic one; needed by transient steps only.
    update : callable, optional
        Called after the time changed and ``FenicsxContext.update``: refreshes the data the
        formulation computes itself (conditions by component, a balanced right-hand side).
    constraint : BlockElimination, optional
        The periodic conditions of the physics
        (:func:`~omphys.infrastructure.fenicsx.elimination.block_elimination`). A formulation
        that needs them gives them; otherwise the solver finds them.
    advice : str, optional
        What to try when a stationary solve does not converge, in the words of the
        physics; it completes "try ...".
    symmetric : bool
        The block matrix is symmetric, definite or not: a direct solver factorises it as such
        (:mod:`~omphys.infrastructure.fenicsx.symmetric`). For a stationary linear system.
    schur : SchurForms, optional
        Given by the formulation of a velocity and a pressure when the step asks for
        ``linear_solver: iterative``: the linear systems are then solved by
        :class:`~omphys.infrastructure.fenicsx.saddle.SaddleSolver` (ADR 0077), and not by the
        PETSc options of the step.

    Raises
    ------
    SimulationError
        If a ``symmetric`` system has a ``mass`` or ``nonlinear`` terms.
    """

    names: tuple[str, ...]
    spaces: list[Any]
    a: list[list[Any | None]]
    L: list[Any]
    bcs: list[Any] = field(default_factory=list)
    nonlinear: Callable[[list[Any]], list[Any | None]] | None = None
    picard: Callable[[list[Any]], list[list[Any | None]]] | None = None
    constant: int | None = None
    constant_parts: Sequence[Any] = ()
    settle: Callable[[list[Any]], None] | None = None
    mass: list[Any | None] | None = None
    update: Callable[[], None] | None = None
    constraint: BlockElimination | None = None
    advice: str = STATIONARY_ADVICE
    symmetric: bool = False
    schur: SchurForms | None = None

    def __post_init__(self) -> None:
        """Refuse what no test covers with a symmetric matrix."""
        if self.symmetric and (self.nonlinear is not None or self.mass is not None):
            msg = "a symmetric block system takes no nonlinear terms and no mass"
            raise SimulationError(msg)


class SeveralFields(Protocol):
    """What the formulation of a physics with several fields defines (``omphys.fenicsx``).

    It takes the place of ``stationary``, ``mass`` and ``nonlinear`` of a
    :class:`~omphys.infrastructure.fenicsx.context.FenicsxFormulation`. Its
    ``boundary_quantities``, if any, receive the list of solutions, and a
    :class:`~omphys.infrastructure.fenicsx.context.BoundaryReaction` is the flow of
    the first field's equations (the momentum of a flow).
    """

    def fields(self, context: FenicsxContext, setup: PhysicsSetup) -> FieldForms:
        """Return the block system of the steady problem.

        Raises
        ------
        SimulationError
            If the setup uses a feature the formulation does not support.
        """
        ...


@dataclass(slots=True)
class FieldResult:
    """One solved field: what the backend records of it."""

    output: FieldOutput
    summary: FieldSummary
    dofs: int
    sampler: ProbeOutput | None
    departures: list[TableDeparture]
    derived: DerivedOutput = field(default_factory=DerivedOutput)
    statistics: NewtonStatistics = field(default_factory=NewtonStatistics)
    quantities: list[Any] = field(default_factory=list)
    """Boundary quantities (name, boundary, unit, value, time, sides); of the first field."""
    constraint: dict[str, Any] | None = None
    """Manifest entry of the physics' periodic constraints; of the first field."""


class FieldControl:
    """Convergence test and null space of a block system (see the module docstring).

    A ``ProblemPreconditioner`` of :class:`~.nonlinear.NewtonSolver`, which calls
    :meth:`configure` on each SNES problem it builds and :meth:`scope` around a solve.

    Parameters
    ----------
    forms : FieldForms
        The block system.
    scales : sequence of float
        Norm of the terms of each row at the start.
    saddle : SaddleSolver, optional
        The iterative solver of the linear systems, for forms with a ``schur``.
    """

    def __init__(
        self,
        forms: FieldForms,
        scales: Sequence[float],
        saddle: SaddleSolver | None = None,
    ) -> None:
        self.spaces = forms.spaces
        self.saddle = saddle
        self._floor = ROUND_OFF if forms.schur is None else forms.schur.tolerance
        self.evolving = [i for i, row in enumerate(forms.a) if row[i] is not None]
        self.floors = [self._floor * s for s in scales]
        self.constant = forms.constant
        self.constant_parts = forms.constant_parts
        self.constraint = forms.constraint
        self._attached = False

    def rescale(self, scales: Sequence[float]) -> None:
        """Take other norms of the terms of each row, for the solves to come."""
        self.floors[:] = [self._floor * s for s in scales]

    def configure(self, problem: Any) -> None:
        """Set the convergence test of a ``NonlinearProblem`` and its matrix's null space.

        Only the first problem, the solver's own, has the kernel: in the
        pseudo-transient one the mass of the field ``constant`` fixes its level, and
        a solver that projects the constants out would never meet that row.
        """
        snes = problem.solver
        snes.setConvergenceTest(_Test(self.spaces, self.evolving, self.floors, self.saddle))
        if self.saddle is not None:
            self.saddle.install(snes.getKSP())
        if self.constant is not None and not self._attached:
            kernel = attach_constant(
                problem.A,
                self.spaces,
                self.constant,
                self.constant_parts,
                self.constraint,
                singular=self.saddle is not None,
            )
            self._attached = True
            if self.saddle is None and self.constraint is not None:
                problem.pin(kernel[1])
            elif self.saddle is None:
                pin_newton(problem, kernel[1])
            release_constant(kernel)

    def scope(self) -> AbstractContextManager[None]:
        """Nothing to keep during a solve."""
        return nullcontext()


class _Test:
    """SNES convergence test by field; holds no PETSc object (no reference cycle)."""

    def __init__(
        self,
        spaces: Sequence[Any],
        evolving: Sequence[int],
        floors: list[float],
        saddle: SaddleSolver | None = None,
    ) -> None:
        self.spaces = list(spaces)
        self.saddle = saddle
        self.evolving = list(evolving)
        self.floors = floors  # the control's own list: see FieldControl.rescale
        self.start = 0.0
        self.rows: list[float] = []

    def __call__(self, snes: Any, iteration: int, norms: tuple[float, float, float]) -> int:
        """Return PETSc's reason: positive to stop converged, 0 to go on, negative to fail."""
        import math

        from petsc4py import PETSc

        reasons = PETSc.SNES.ConvergedReason
        norm = norms[2]
        if not math.isfinite(norm):
            return int(reasons.DIVERGED_FNORM_NAN)
        rtol, atol = snes.getTolerances()[:2]
        rows = block_norms(snes.getFunction()[0], self.spaces)
        if iteration == 0:
            self.start, self.rows = norm, rows
        # The algebraic rows are linear, so a direct solver solves them (to round-off) with the
        # others; an iterative one only to its tolerance.
        if iteration > 0 and self.saddle is not None and not self.constraint_met(rows):
            return 0
        if all(rows[i] <= self.floors[i] for i in self.evolving):
            return int(reasons.CONVERGED_FNORM_RELATIVE)
        if norm < atol:
            return int(reasons.CONVERGED_FNORM_ABS)
        if iteration == 0:
            return 0
        if norm <= rtol * self.start and all(
            rows[i] <= max(rtol * self.rows[i], self.floors[i]) for i in self.evolving
        ):
            return int(reasons.CONVERGED_FNORM_RELATIVE)
        if self.largest_step(snes) <= STEP_TOLERANCE:
            return int(reasons.CONVERGED_FNORM_RELATIVE)
        return 0

    def constraint_met(self, rows: Sequence[float]) -> bool:
        """Whether the algebraic rows, on the scale of the first field's, are solved."""
        assert self.saddle is not None
        others = [r for i, r in enumerate(rows) if i not in self.evolving]
        return self.saddle.scale * max(others) <= self.floors[0]

    def largest_step(self, snes: Any) -> float:
        """Largest Newton step of an evolving field, relative to the field."""
        return relative_step(snes, self.spaces, self.evolving)


def relative_step(snes: Any, spaces: Sequence[Any], blocks: Sequence[int]) -> float:
    """Largest of the last Newton step's norms over ``blocks``, each relative to its field."""
    steps = block_norms(snes.getSolutionUpdate(), spaces)
    values = block_norms(snes.getSolution(), spaces)
    return max(
        (0.0 if steps[i] == 0 else steps[i] / values[i] if values[i] > 0 else float("inf"))
        for i in blocks
    )


def attach_constant(
    matrix: Any,
    spaces: Sequence[Any],
    block: int,
    parts: Sequence[Any] = (),
    constraint: BlockElimination | None = None,
    *,
    singular: bool,
) -> Any:
    """Return the constants of one block of a block matrix, its null space, and its vectors.

    With ``singular`` the matrix gets it, for an iterative solver. One made regular
    (:mod:`~omphys.infrastructure.fenicsx.regular`) must not: PETSc would shift the solution by
    the constant, away from the zero where the row with the added number holds it. In Newton's
    method that number times the shift would then enter the slope of the line search, which cut
    steps that were right (2026-12-30).

    ``parts`` holds the local degrees of freedom of the block with a constant of their own
    (see ``FieldForms.constant_parts``), each a null vector; none for the whole block. With a
    ``constraint`` the matrix is the reduced one, where the slaves are zero.
    """
    import numpy as np
    from petsc4py import PETSc

    sizes = [V.dofmap.index_map.size_local * V.dofmap.index_map_bs for V in spaces]
    first = sum(sizes[:block])
    vectors = []
    for rows in parts or (slice(None),):  # no row in common, so they are orthogonal
        vector = matrix.createVecRight()
        values = np.zeros(vector.getLocalSize())  # not localForm: empty without ghosts, in MPI
        field_rows = values[first : first + sizes[block]]
        field_rows[rows if isinstance(rows, slice) else rows[rows < sizes[block]]] = 1.0
        if constraint is not None:
            field_rows[constraint.slaves[block]] = 0.0
        vector.setArray(values)
        vector.normalize()
        vectors.append(vector)
    kernel = PETSc.NullSpace().create(vectors=vectors, comm=matrix.comm)
    if singular:
        matrix.setNullSpace(kernel)
    return kernel, vectors


def release_constant(attached: tuple[Any, Sequence[Any]]) -> None:
    """Destroy what :func:`attach_constant` returned (collective); a matrix that has it keeps it.

    Left to Python, under MPI they would stay in PETSc's list of garbage for good, and keep
    MPI communicators, of which MPICH has 2048: a process could make some 700 such solves.
    """
    kernel, vectors = attached
    kernel.destroy()
    for vector in vectors:
        vector.destroy()


def solve_linear_part(
    context: FenicsxContext,
    forms: FieldForms,
    u: list[Any],
    options: Mapping[str, Any],
    prefix: str,
) -> None:
    """Solve ``sum_j a[i][j](u_j, v_i) = L[i](v_i)`` into ``u``.

    Raises
    ------
    SimulationError
        If the linear solver fails, or its solution does not satisfy the equations.
    """
    from omphys.infrastructure.fenicsx.fields_transient import _LinearSteps

    steps = _LinearSteps(context, forms, u, options, prefix)
    try:
        steps.solve(reassemble=True)
    finally:
        steps.close()


def load_norm(context: FenicsxContext, form: Any, space: Any) -> Callable[[], float]:
    """Compile a linear form on ``space``; return what gives its Euclidean norm now (global)."""
    import math

    from dolfinx import fem, la
    from mpi4py import MPI

    compiled = context.form(form)
    owned = space.dofmap.index_map.size_local * space.dofmap.index_map_bs

    def norm() -> float:
        vector = fem.assemble_vector(compiled)
        vector.scatter_reverse(la.InsertMode.add)
        local = float((vector.array[:owned] ** 2).sum())
        return math.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM))

    return norm


def term_norms(
    context: FenicsxContext, forms: FieldForms, u: list[Any]
) -> Callable[[], list[float]]:
    """Compile the terms of each row at ``u``; return what gives :func:`term_scales` now.

    Each source and each load of a row is a term of its own: two that cancel, as the buoyancies
    of heat and of a species may, leave a round-off of the size of either, not of their sum.
    Two written in one expression, ``a - b``, are one integral, and their sum is all it shows.
    """
    import ufl

    rows = []
    for row, load, space in zip(forms.a, forms.L, forms.spaces, strict=True):
        loads = [ufl.Form([integral]) for integral in load.integrals()]
        terms = [form for form in loads if form.arguments()]  # not one that UFL finds to be zero
        terms += [ufl.action(b, f) for b, f in zip(row, u, strict=True) if b is not None]
        rows.append([load_norm(context, form, space) for form in terms])
    return lambda: [sum(norm() for norm in row) for row in rows]


def term_scales(context: FenicsxContext, forms: FieldForms, u: list[Any]) -> list[float]:
    """Norm of the terms of each row at ``u``, added: the size its round-off is relative to."""
    return term_norms(context, forms, u)()


def _solve_newton(
    context: FenicsxContext,
    forms: FieldForms,
    residuals: list[Any],
    u: list[Any],
    solver: SolverSettings,
    options: Mapping[str, Any],
    prefix: str,
) -> NewtonStatistics:
    """Solve the nonlinear block system from the solution of its linear part, held in ``u``.

    With ``solver.picard_iterations``, from that of the Picard iterations; where they do not
    settle, or Newton's method does not converge from there, all starts again without them, so
    that asking for them never loses a solution.

    Raises
    ------
    SimulationError
        If neither Newton's method nor its continuation converges.
    """
    saddle = None if forms.schur is None else SaddleSolver(context, forms, u[0])
    sizes = term_norms(context, forms, u)
    control = FieldControl(forms, sizes(), saddle)
    snes = newton_options(solver, linear_options(forms.schur, options))
    newton = stationary_newton(context, forms, residuals, u, solver, snes, prefix, control)
    if solver.picard_iterations and _from_picard(
        context, forms, u, solver, options, prefix, newton, control
    ):
        return newton.statistics
    newton.continuation = saddle is None
    try:
        newton.solve()
    except SimulationError as error:
        if saddle is None or saddle.failed:  # it says why
            raise
        raise SimulationError(f"{error}; {WITHOUT_CONTINUATION}", error.location) from error
    accept_line_search_stop(newton, forms, control)
    return newton.statistics


def _from_picard(
    context: FenicsxContext,
    forms: FieldForms,
    u: list[Any],
    solver: SolverSettings,
    options: Mapping[str, Any],
    prefix: str,
    newton: NewtonSolver,
    control: FieldControl,
) -> bool:
    """Take Picard iterations from ``u``, then Newton's method; return whether it converged.

    If it did not, or they had not settled, ``u`` is the solution of the linear part again, and
    a note says so.
    """
    start = snapshot(u)
    taken, settled = take_picard(context, forms, u, solver, options, f"{prefix}picard_")
    newton.statistics.picard_iterations += taken
    if settled:
        newton.continuation = False
        try:
            newton.solve()
            accept_line_search_stop(newton, forms, control)
        except SimulationError:
            pass
        else:
            return True
    restore(u, start)
    context.notes.append(
        f"physics {context.setup.label}: the {taken} Picard iterations did not settle, or "
        "Newton's method did not converge from their result: the solve started again without them"
    )
    return False


def take_picard(
    context: FenicsxContext,
    forms: FieldForms,
    u: list[Any],
    solver: SolverSettings,
    options: Mapping[str, Any],
    prefix: str,
) -> tuple[int, bool]:
    """Take at most ``solver.picard_iterations`` Picard iterations from ``u``.

    Return how many, and whether the last change was :data:`PICARD_NEAR` or less.

    Each solves the linear system in which the coefficients of the nonlinear terms are those of
    the fields before it. They end when no evolving field changes by more than
    :data:`PICARD_CHANGE` of itself, or by more than :data:`PICARD_NEAR` once the change no
    longer falls: near enough for Newton's method, which is much faster there.
    One whose linear system fails is not counted, and the fields stay those before it.
    """
    from dolfinx import fem

    from omphys.infrastructure.fenicsx.fields_transient import _LinearSteps

    assert forms.picard is not None
    held = [fem.Function(V) for V in forms.spaces]
    copy_field(held, u)
    rows = [
        [b if extra is None else extra if b is None else b + extra for b, extra in pairs]
        for pairs in (
            zip(row, more, strict=True)
            for row, more in zip(forms.a, forms.picard(held), strict=True)
        )
    ]
    evolving = [i for i, row in enumerate(forms.a) if row[i] is not None]
    linear = replace(forms, a=rows, nonlinear=None, picard=None)
    steps = _LinearSteps(context, linear, u, options, prefix, held[0])
    taken, reached = 0, 0
    change = least = float("inf")
    try:
        while taken < solver.picard_iterations:
            try:
                steps.solve(reassemble=True)
            except SimulationError:
                copy_field(u, held)
                break
            taken += 1
            change = max(_relative_change(u[i], held[i]) for i in evolving)
            copy_field(held, u)
            if change < least:
                least, reached = change, taken
            stopped = taken - reached >= PICARD_PATIENCE
            if change <= PICARD_CHANGE or (stopped and change <= PICARD_NEAR):
                break
    finally:
        steps.close()
    return taken, change <= PICARD_NEAR


def _relative_change(new: Any, old: Any) -> float:
    """Euclidean norm of the change of the values of a field, relative to it (global)."""
    import math

    from mpi4py import MPI

    space = new.function_space
    owned = space.dofmap.index_map.size_local * space.dofmap.index_map_bs
    a, b = new.x.array[:owned], old.x.array[:owned]
    local = (float(((a - b) ** 2).sum()), float((a**2).sum()))
    moved, size = (space.mesh.comm.allreduce(value, op=MPI.SUM) for value in local)
    return math.sqrt(moved / size) if size > 0 else 0.0


def stationary_newton(
    context: FenicsxContext,
    forms: FieldForms,
    residuals: list[Any],
    u: list[Any],
    solver: SolverSettings,
    options: Mapping[str, Any],
    prefix: str,
    control: FieldControl,
    pointwise: Callable[[Any], None] | None = None,
) -> NewtonSolver:
    """Return the Newton solver of a stationary block system (``options``: of SNES)."""
    newton = NewtonSolver(
        residuals,
        u,
        forms.bcs,
        options,
        prefix,
        context.entity_maps,
        [context.dx()] * len(u),
        context.mesh,
        preconditioner=control,
        constraint=forms.constraint,
        pointwise=pointwise,
    )
    newton.advice = forms.advice
    newton.pseudo_steps = max(newton.pseudo_steps, solver.max_iterations)
    return newton


def accept_line_search_stop(
    newton: NewtonSolver, forms: FieldForms, control: FieldControl
) -> None:
    """Check a solve that SNES's line search ended, not :class:`FieldControl`'s test.

    The line search could not reduce the residual and the step was small against the
    whole solution: accept it only if it was small for each evolving field too.

    Raises
    ------
    SimulationError
        If it was not.
    """
    from petsc4py import PETSc

    snes = newton.problem.solver
    if snes.getConvergedReason() == PETSc.SNES.ConvergedReason.CONVERGED_SNORM_RELATIVE:
        step = relative_step(snes, forms.spaces, control.evolving)
        if step > LOOSE_STEP:
            msg = (
                "Newton's method stagnated: the line search found no decrease with a relative "
                f"step of {step:.2g} still to make; try {forms.advice}"
            )
            raise SimulationError(msg)


def solve_forms(
    context: FenicsxContext,
    forms: FieldForms,
    solver: SolverSettings,
    options: Mapping[str, Any],
    prefix: str,
) -> tuple[list[Any], list[Any], NewtonStatistics]:
    """Solve a block system: its linear part, then Newton's method if it is nonlinear.

    Parameters
    ----------
    context : FenicsxContext
        The context the forms were built with.
    forms : FieldForms
        The block system.
    solver : SolverSettings
        Tolerances of Newton's method.
    options : mapping
        PETSc options of the linear solver.
    prefix : str
        PETSc options prefix, unique per solve.

    Returns
    -------
    tuple
        The solution of each field, the residual of each row at it (UFL) and Newton's
        counts.

    Raises
    ------
    SimulationError
        If a solve fails.
    """
    from dolfinx import fem

    u = [fem.Function(V, name=n) for V, n in zip(forms.spaces, forms.names, strict=True)]
    statistics = NewtonStatistics()
    solve_linear_part(context, forms, u, options, f"{prefix}linear_")
    residuals = stationary_residuals(forms, u)
    if solver.picard_iterations and forms.picard is None:
        context.notes.append(
            f"physics {context.setup.label}: solver.picard_iterations was not used: the "
            "equations are linear"
        )
        solver = replace(solver, picard_iterations=0)
    if forms.nonlinear is not None:
        statistics = _solve_newton(context, forms, residuals, u, solver, options, prefix)
    if forms.settle is not None:
        forms.settle(u)
    return u, residuals, statistics


def stationary_residuals(forms: FieldForms, u: list[Any]) -> list[Any]:
    """Return the residual of each row at the functions ``u`` (UFL)."""
    rows = [acted - load for acted, load in zip(block_action(forms.a, u), forms.L, strict=True)]
    if forms.nonlinear is None:
        return rows
    return [
        row if extra is None else row + extra
        for row, extra in zip(rows, forms.nonlinear(u), strict=True)
    ]


def refuse_several_fields(setup: PhysicsSetup, where: str) -> None:
    """Refuse a physics with several fields in a solve path that handles one (ADR 0033).

    Raises
    ------
    SimulationError
        If the physics has more than one field.
    """
    if refusal := setup.several_fields_refusal(where):
        raise SimulationError(refusal)


def check_fields(model: SimulationModel, setup: PhysicsSetup, step: Step) -> SolverSettings:
    """Refuse what the block path does not solve yet; return the step's solver settings.

    In the words of the validation (``SimulationModel.several_fields_refusals``).
    """
    for refusal in model.several_fields_refusals(setup, step):
        raise SimulationError(refusal)
    if refused := model.antiperiodic_refusal(setup.label):
        raise SimulationError(refused)
    assert isinstance(step, Stationary | Transient)  # an eigenvalue step is refused above
    return step.solver


def size_note(
    model: SimulationModel, setup: PhysicsSetup, step: Step, spaces: Sequence[Any]
) -> str | None:
    """Point to the iterative solver in a large 3D system that goes to the direct one (ADR 0077).

    ``None`` if it is not large, or if the iterative solver does not take this physics or step.
    """
    if not isinstance(step, Stationary | Transient) or spaces[0].mesh.topology.dim < 3:
        return None
    if (
        step.solver.linear_solver is not LinearSolver.DIRECT
        or not setup.interface.iterative_fields
    ):
        return None
    unknowns = sum(s.dofmap.index_map.size_global * s.dofmap.index_map_bs for s in spaces)
    if unknowns < LARGE_3D:
        return None
    iterative = replace(step.solver, linear_solver=LinearSolver.ITERATIVE)
    if model.several_fields_refusals(setup, replace(step, solver=iterative)):
        return None
    return (
        f"physics {setup.label}: {unknowns} unknowns in 3D with the direct solver, whose memory "
        "and time grow much faster than the mesh; from about "
        f"{LARGE_3D} unknowns, solver: {{linear_solver: iterative}} gives the same answer in less "
        "memory, at low and moderate Reynolds numbers (ADR 0077)"
    )


def group_size_note(
    model: SimulationModel, setups: Sequence[PhysicsSetup], step: Step, spaces: Sequence[Any]
) -> str | None:
    """As :func:`size_note`, for a monolithic group (ADR 0080); ``spaces`` are all its fields'."""
    if (
        not isinstance(step, Stationary | Transient)
        or step.solver.linear_solver is not LinearSolver.DIRECT
        or spaces[0].mesh.topology.dim < 3
    ):
        return None
    unknowns = sum(s.dofmap.index_map.size_global * s.dofmap.index_map_bs for s in spaces)
    if unknowns < LARGE_3D_GROUP or not any(model.takes_iterative(s, step) for s in setups):
        return None
    return (
        f"physics {', '.join(str(s.label) for s in setups)} (monolithic): {unknowns} unknowns in "
        "3D with the direct solver, whose memory and time grow much faster than the mesh; from "
        f"about {LARGE_3D_GROUP} unknowns, solver: {{linear_solver: iterative}} gives the same "
        "answer in less memory, at low and moderate Reynolds and Rayleigh numbers (ADR 0080)"
    )


def solve_fields(
    formulation: Any,
    model: SimulationModel,
    mesh: MeshedGeometry,
    setup: PhysicsSetup,
    step: Step,
    output_dir: Path,
    stem: str,
    states: dict[str, Any],
    now: float,
    options: Mapping[str, Any],
    fields: Mapping[str, Any],
    points: ProbePoints | None = None,
    notes: list[str] | None = None,
    global_values: Any = None,
    stepping: StepStatistics | None = None,
) -> list[FieldResult]:
    """Solve a physics with several fields in a stationary or transient step; write each field.

    Parameters
    ----------
    formulation : SeveralFields
        The physics' formulation.
    model, mesh, setup, step
        The model, the physics' mesh, the physics and the step.
    output_dir : Path
        Results folder.
    stem : str
        Stem of the first field's files; the others go to ``<stem>_<name>``.
    states : dict
        Solved states: receives the first field under the physics' label and the
        others under :func:`field_key`.
    now : float
        Time of the step, in s.
    options : mapping
        PETSc options of the linear solver.
    fields : mapping of str to Any
        Fields of the physics solved before, held fixed (``FenicsxContext.fields``).
    points : ProbePoints, optional
        The model's probes on the physics' mesh.
    notes : list of str, optional
        Receives the formulation's notes.
    global_values : GlobalValues, optional
        The study's global variables (ADR 0043).
    stepping : StepStatistics, optional
        Receives the counts of adaptive time steps.

    Returns
    -------
    list of FieldResult
        One per field, in order; the first has Newton's counts and the boundary
        quantities.

    Raises
    ------
    SimulationError
        For a step or a setting not supported yet, or a failed solve.
    """
    label = str(setup.label)
    solver = check_fields(model, setup, step)
    context = FenicsxContext(model, mesh, setup, step)
    own = {str(v.name) for v in setup.interface.variables}
    context.fields = {name: f for name, f in fields.items() if name not in own}
    context.output_dir = output_dir
    context.time.value = step.span.start.si_value if isinstance(step, Transient) else now
    if global_values is not None:
        context.global_fields = global_values.fields_for(context.mesh)
    forms: FieldForms = formulation.fields(context, setup)
    if forms.constraint is None:
        forms.constraint = block_elimination(context, forms.spaces, forms.bcs)
    if forms.constraint is not None:
        context.notes.extend(forms.constraint.notes)
    if advice := size_note(model, setup, step, forms.spaces):
        context.notes.append(advice)
    if notes is not None:
        notes.extend(note for note in context.notes if note not in notes)
    stems = [stem, *(f"{stem}_{n}" for n in forms.names[1:])]

    def records(u: list[Any]) -> list[FieldRecord]:
        context.fields.update(zip(forms.names, u, strict=True))  # for the region integrals
        return [
            FieldRecord(model, context, setup, function, name, output_dir, own_stem, points)
            for name, function, own_stem in zip(forms.names, u, stems, strict=True)
        ]

    def boundary_values(u: list[Any], residuals: list[Any]) -> BoundaryValues:
        return BoundaryValues(formulation, context, setup, u, residuals[0], forms)

    instant = None
    history: BoundarySeries | None = None
    try:
        if isinstance(step, Transient):
            instant = step.span.end.si_value
            stepper = _started(context, forms, solver, options, f"omphys_{stem}_", step, states)
            u, residuals = stepper.u, stepper.residuals
            written = records(u)
            values = boundary_values(u, residuals)
            if model.output.boundary_series:
                rank = context.mesh.comm.rank
                history = BoundarySeries(
                    output_dir, stem, output_instants(step), values, root=rank == 0
                )
            _march(stepper, step, written, history, stepping, notes)
            statistics = stepper.statistics
        else:
            u, residuals, statistics = solve_forms(
                context, forms, solver, options, f"omphys_{stem}_"
            )
            written = records(u)
            values = boundary_values(u, residuals)
            with _all_open(written):
                for record in written:
                    record.observe()
                    record.write(now, stationary=True)
    except SimulationError as error:
        raise SimulationError(f"physics {label}: {error}", error.location) from error
    if notes is not None:  # and what the solve had to say
        notes.extend(note for note in context.notes if note not in notes)
    if forms.schur is not None and notes is not None:
        notes.append(forms.schur.work.note(label))
    results = [record.result(instant) for record in written]
    results[0].statistics = statistics
    results[0].quantities = values(None, instant, instant)
    results[0].constraint = None if forms.constraint is None else forms.constraint.entry
    if history is not None:
        results[0].derived.files.append(history.file)
        results[0].derived.histories.extend((history.file, h) for h in history.histories)
    states[label] = u[0]
    for name, function in zip(forms.names[1:], u[1:], strict=True):
        states[field_key(label, name)] = function
    return results


@contextmanager
def _all_open(records: Sequence[FieldRecord]) -> Iterator[None]:
    """Open the files of several fields."""
    with ExitStack() as stack:
        for record in records:
            stack.enter_context(record.open())
        yield


def _started(
    context: FenicsxContext,
    forms: FieldForms,
    solver: SolverSettings,
    options: Mapping[str, Any],
    prefix: str,
    step: Transient,
    states: Mapping[str, Any],
) -> FieldStepper:
    """Return the stepper of a transient step, its fields at the previous step's or initial ones.

    :func:`check_fields` has refused the schemes that are not for several fields.
    """
    from omphys.infrastructure.fenicsx.backend import _set_start
    from omphys.infrastructure.fenicsx.fields_transient import SCHEMES, FieldStepper

    label = str(context.setup.label)
    stepper = FieldStepper(context, forms, solver, options, prefix, SCHEMES[step.scheme])
    for i in stepper.evolving:
        key = label if i == 0 else field_key(label, forms.names[i])
        _set_start(stepper.u[i], context, states.get(key), None)
    return stepper


def _march(
    stepper: FieldStepper,
    step: Transient,
    records: Sequence[FieldRecord],
    history: BoundarySeries | None,
    stepping: StepStatistics | None,
    notes: list[str] | None,
) -> None:
    """March a transient step, writing the fields and the boundary series at every output."""
    from omphys.infrastructure.fenicsx.fields_transient import march

    start = step.span.start.si_value

    def write(at: float) -> None:
        for record in records:
            record.write(at)
        if history is not None and at > start:
            # Only backward Euler's flows are those a step balances over its length.
            interval = at - stepper.levels[-2][0] if stepper.order == 1 else None
            history.measure(at, None, at, interval)
            history.record(at)

    def observe(_: float) -> None:
        for record in records:
            record.observe()

    try:
        with _all_open(records), history if history is not None else nullcontext():
            counts = march(stepper, step, write, observe)
    finally:
        stepper.close()
    if stepping is not None and counts is not None:
        stepping.add(counts)
    if notes is not None and stepper.moved > MOVED:
        notes.append(start_note(stepper.context.setup, stepper.forms, stepper.moved))


def start_note(setup: PhysicsSetup, forms: FieldForms, moved: float) -> str:
    """Say that the fields given at the start of a transient step were ``moved``, and by what."""
    masses = zip(forms.names, forms.mass or [], strict=False)
    evolving = " and ".join(name for name, mass in masses if mass is not None)
    return (
        f"physics {setup.label}: the initial {evolving} did not satisfy the constraint and the "
        "conditions at the start; the step starts from the nearest one that does (changed by "
        f"{100 * moved:.3g} %)"
    )


class FieldRecord:
    """The files, probes, aggregates and table ranges of one field over a step."""

    def __init__(
        self,
        model: SimulationModel,
        context: FenicsxContext,
        setup: PhysicsSetup,
        function: Any,
        name: str,
        output_dir: Path,
        stem: str,
        points: ProbePoints | None,
    ) -> None:
        variable = setup.interface.variable(name)
        self.label = str(setup.label)
        self.name = name
        self.function = function
        self.unit = variable.si_symbol
        first = name == str(setup.interface.variables[0].name)
        self.monitor = TableRangeMonitor(context, name, variable.si_unit, read=first)
        self.sampler = (
            None if points is None else ProbeOutput(output_dir, stem, points, name, self.unit)
        )
        self.series = RegionSeries(
            model, context, setup, name, self.unit, output_dir, stem, integrals=first
        )
        self.output = FieldOutput(
            output_dir, stem, function.function_space, name, model.output.formats
        )

    @contextmanager
    def open(self) -> Iterator[None]:
        """Keep the files open while the step is solved."""
        with (
            self.output,
            self.sampler if self.sampler is not None else nullcontext(),
            self.series,
        ):
            yield

    def observe(self) -> None:
        """Check the field against the ranges of the tables that depend on it."""
        self.monitor.observe(self.function)

    def write(self, at: float, *, stationary: bool = False) -> None:
        """Write the field at the time ``at`` (s); a stationary one has no time in its files."""
        if stationary:
            self.output.write(self.function)
        else:
            self.output.write(self.function, at)
        if self.sampler is not None:
            self.sampler.write(self.function, at)
        self.series.write(at, self.function)

    def result(self, instant: float | None) -> FieldResult:
        """Summarise the field at the end of the step (``instant`` s; ``None``: stationary)."""
        derived = DerivedOutput()
        if self.series:
            derived.files.extend(self.series.files)
            derived.quantities.extend(self.series.keep(instant))
        dofmap = self.function.function_space.dofmap
        low, high = value_range(self.function)
        return FieldResult(
            self.output,
            FieldSummary(self.label, self.name, self.unit, low, high, instant),
            dofmap.index_map.size_global * dofmap.index_map_bs,
            self.sampler,
            self.monitor.departures(),
            derived,
        )


def _on_boundary(integrand: Any, name: str) -> Any | None:
    """Return the integrand of a boundary; ``None`` where the quantity is not reported."""
    return integrand.get(name) if isinstance(integrand, Mapping) else integrand


class BoundaryValues:
    """The formulation's boundary quantities, their forms compiled once.

    A :class:`~omphys.infrastructure.fenicsx.context.BoundaryReaction` is that of the first
    field's rows. In a transient step every term is taken at its end, inertia included.
    """

    def __init__(
        self,
        formulation: Any,
        context: FenicsxContext,
        setup: PhysicsSetup,
        u: list[Any],
        residual: Any,
        forms: FieldForms,
    ) -> None:
        report = getattr(formulation, "boundary_quantities", None)
        items: list[BoundaryIntegrand | BoundaryReaction] = (
            [] if report is None else report(context, setup, u)
        )
        self.context = context
        fixed = bcs_by_block(forms.spaces, forms.bcs)[0]
        self.reactions = Reactions(context, residual, fixed, forms.constraint)
        self.items: list[tuple[BoundaryIntegrand | BoundaryReaction, list[tuple[str, Any]]]] = [
            (
                item,
                [
                    (str(name), context.form(integrand * context.ds([name])))
                    for name in context.outer_faces()
                    if (integrand := _on_boundary(item.integrand, str(name))) is not None
                ]
                if isinstance(item, BoundaryIntegrand)
                else [],
            )
            for item in items
        ]

    def __call__(
        self, _: Any, flow_at: float | None, at: float | None
    ) -> list[tuple[str, str, str, float, float | None, tuple[str, str] | None]]:
        """Return every quantity now; ``flow_at`` and ``at`` label the flows and the integrals."""
        from dolfinx import fem
        from mpi4py import MPI

        comm = self.context.mesh.comm
        found: list[tuple[str, str, str, float, float | None, tuple[str, str] | None]] = []
        for item, compiled in self.items:
            if isinstance(item, BoundaryIntegrand):
                for name, form in compiled:
                    value = comm.allreduce(float(fem.assemble_scalar(form)), op=MPI.SUM)
                    found.append((item.name, name, item.unit, float(value), at, None))
                continue
            sign = -1.0 if item.inward else 1.0
            boundaries, interfaces = self.reactions(item.component, item.density)
            found.extend(
                (item.name, b, item.unit, sign * v + 0.0, flow_at, None) for b, v in boundaries
            )
            found.extend(
                (item.name, b, item.unit, sign * v + 0.0, flow_at, (leaves, enters))
                for b, leaves, enters, v in interfaces
            )
        return found
