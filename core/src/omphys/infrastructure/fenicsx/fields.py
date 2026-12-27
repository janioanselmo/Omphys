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
prescribes the velocity). Its constant vector is attached to the matrix as the
null space and MUMPS is told to expect the null pivot; ``FieldForms.settle`` then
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

Not yet: eigenvalue steps, events, state variables, contact interfaces, co-simulation, iterative
solvers, and periodic constraints in a coupled group; each is refused with a message.
dolfinx is imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import dataclass, field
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
    newton_options,
)
from omphys.infrastructure.fenicsx.output import FieldOutput
from omphys.infrastructure.fenicsx.probes import ProbeOutput, ProbePoints
from omphys.infrastructure.fenicsx.reaction import Reactions
from omphys.infrastructure.fenicsx.region_series import RegionSeries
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

LOOSE_STEP = 1.0e-6
"""Largest relative step of an evolving field accepted when a line search ends the solve."""

_MUMPS_SINGULAR = {"mat_mumps_icntl_24": 1, "mat_mumps_icntl_25": 0}
"""MUMPS: detect null pivots, and return one solution of the singular system."""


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
    """

    names: tuple[str, ...]
    spaces: list[Any]
    a: list[list[Any | None]]
    L: list[Any]
    bcs: list[Any] = field(default_factory=list)
    nonlinear: Callable[[list[Any]], list[Any | None]] | None = None
    constant: int | None = None
    constant_parts: Sequence[Any] = ()
    settle: Callable[[list[Any]], None] | None = None
    mass: list[Any | None] | None = None
    update: Callable[[], None] | None = None
    constraint: BlockElimination | None = None
    advice: str = STATIONARY_ADVICE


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
    """

    def __init__(self, forms: FieldForms, scales: Sequence[float]) -> None:
        self.spaces = forms.spaces
        self.evolving = [i for i, row in enumerate(forms.a) if row[i] is not None]
        self.floors = [ROUND_OFF * s for s in scales]
        self.constant = forms.constant
        self.constant_parts = forms.constant_parts
        self.constraint = forms.constraint
        self._prefixes: list[str] = []
        self._kept: list[Any] = []

    def rescale(self, scales: Sequence[float]) -> None:
        """Take other norms of the terms of each row, for the solves to come."""
        self.floors[:] = [ROUND_OFF * s for s in scales]

    def configure(self, problem: Any) -> None:
        """Set the convergence test of a ``NonlinearProblem`` and its matrix's null space.

        Only the first problem, the solver's own, has the kernel: in the
        pseudo-transient one the mass of the field ``constant`` fixes its level, and
        a solver that projects the constants out would never meet that row.
        """
        snes = problem.solver
        snes.setConvergenceTest(_Test(self.spaces, self.evolving, self.floors))
        if self.constant is not None and not self._kept:
            kernel = attach_constant(
                problem.A, self.spaces, self.constant, self.constant_parts, self.constraint
            )
            self._kept.append(kernel)
            if self.constraint is not None:
                problem.pin(kernel[1])  # regular: no option for a singular matrix
            else:
                self._prefixes.append(snes.getOptionsPrefix() or "")

    @contextmanager
    def scope(self) -> Iterator[None]:
        """Keep MUMPS's options for a singular matrix in PETSc's database during a solve."""
        with singular_options(self._prefixes):
            yield


class _Test:
    """SNES convergence test by field; holds no PETSc object (no reference cycle)."""

    def __init__(
        self, spaces: Sequence[Any], evolving: Sequence[int], floors: list[float]
    ) -> None:
        self.spaces = list(spaces)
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
        # The algebraic rows are linear, so they are solved (to round-off) with the others.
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
) -> Any:
    """Attach the constants of one block to a block matrix as its null space, and return it.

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
    matrix.setNullSpace(kernel)
    return kernel, vectors


@contextmanager
def singular_options(prefixes: Sequence[str]) -> Iterator[None]:
    """Put :data:`_MUMPS_SINGULAR` in PETSc's database for some prefixes, then remove it."""
    from petsc4py import PETSc

    database = PETSc.Options()
    keys = [(prefix + key, value) for prefix in prefixes for key, value in _MUMPS_SINGULAR.items()]
    try:
        for key, value in keys:
            database[key] = value
        yield
    finally:
        for key, _ in keys:
            database.delValue(key)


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
        If the linear solver fails.
    """
    import numpy as np
    from dolfinx.fem.petsc import LinearProblem
    from mpi4py import MPI

    if forms.constraint is not None:
        from omphys.infrastructure.fenicsx.fields_transient import _LinearSteps

        steps = _LinearSteps(context, forms, u, options, prefix)
        try:
            steps.solve(reassemble=True)
        finally:
            steps.close()
        return
    problem = LinearProblem(
        forms.a,
        forms.L,
        bcs=forms.bcs,
        u=u,
        petsc_options=dict(options),
        petsc_options_prefix=prefix,
        entity_maps=context.entity_maps or None,
        kind="mpi",
    )
    kept = None
    prefixes = []
    if forms.constant is not None:
        kept = attach_constant(problem.A, forms.spaces, forms.constant, forms.constant_parts)
        prefixes.append(prefix)
    with singular_options(prefixes):
        problem.solve()
    reason = problem.solver.getConvergedReason()
    finite = all(bool(np.isfinite(f.x.array).all()) for f in u)
    finite = context.mesh.comm.allreduce(finite, op=MPI.LAND)
    del kept
    if reason < 0 or not finite:
        msg = (
            f"linear solver did not converge (PETSc reason {reason}); the system may be "
            "singular: check the boundary conditions"
        )
        raise SimulationError(msg)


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
    """Compile the terms of each row at ``u``; return what gives :func:`term_scales` now."""
    import ufl

    rows = []
    for row, load, space in zip(forms.a, forms.L, forms.spaces, strict=True):
        terms = [load]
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

    Raises
    ------
    SimulationError
        If neither Newton's method nor its continuation converges.
    """
    control = FieldControl(forms, term_scales(context, forms, u))
    newton = stationary_newton(
        context, forms, residuals, u, solver, newton_options(solver, options), prefix, control
    )
    newton.solve()
    accept_line_search_stop(newton, forms, control)
    return newton.statistics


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
        from mpi4py import MPI

        derived = DerivedOutput()
        if self.series:
            derived.files.extend(self.series.files)
            derived.quantities.extend(self.series.keep(instant))
        dofmap = self.function.function_space.dofmap
        local = self.function.x.array[: dofmap.index_map.size_local * dofmap.index_map_bs]
        comm = self.function.function_space.mesh.comm
        low = comm.allreduce(float(local.min(initial=float("inf"))), op=MPI.MIN)
        high = comm.allreduce(float(local.max(initial=float("-inf"))), op=MPI.MAX)
        return FieldResult(
            self.output,
            FieldSummary(self.label, self.name, self.unit, low, high, instant),
            dofmap.index_map.size_global * dofmap.index_map_bs,
            self.sampler,
            self.monitor.departures(),
            derived,
        )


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
                    (str(name), context.form(item.integrand * context.ds([name])))
                    for name in context.outer_faces()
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
