r"""Newton's method for nonlinear problems, with PETSc SNES and a continuation fallback.

The backend builds the residual ``F(u; v)`` from a formulation's linear forms
and its :class:`~omphys.infrastructure.fenicsx.context.NonlinearTerms`; the
Jacobian is derived by UFL. dolfinx is imported lazily.

Globalisation
-------------
Each solve is first tried with Newton's method and a backtracking line search
(``newtonls`` with ``bt``), exactly as before the fallback existed: a problem
that converges this way gives the same iterates and the same result.

Only if that fails does :class:`NewtonSolver` restart from the starting value
with *pseudo-transient continuation* (Kelley and Keyes, SIAM J. Numer. Anal.
35, 1998): it marches

.. math::

    F(u^{k+1}) + \frac{s}{\tau_k}\, M (u^{k+1} - u^k) = 0

in a pseudo-time towards the steady state ``F(u) = 0``, each step solved by
the same SNES. ``M`` is the mass matrix of the field (``inner(u, v) dx``) and
``s`` the ratio of the mean diagonals of the Jacobian at the start and of
``M``: the pseudo-time ``tau`` is dimensionless, and ``tau = 1`` damps as
much as the Jacobian's own diagonal, whatever the units of the physics.
``tau`` starts at :data:`PSEUDO_START` and follows the residual (switched
evolution relaxation: ``tau_{k+1} = tau_k ||F(u^{k-1})|| / ||F(u^k)||``,
bounded to a factor :data:`PSEUDO_GROWTH`); a step that took at most
:data:`EASY_STEP` Newton iterations at least doubles ``tau`` (while the field
still travels, the residual alone would hold ``tau`` back); a step that fails
is retried from the same state with a quarter of ``tau``. Once ``tau``
reaches :data:`PSEUDO_END` the pseudo-time term is negligible and plain
Newton is tried again from there. Dirichlet rows are ``u - g`` in the
residual, so the conditions hold in every step. The method gives up after
:data:`MAX_PSEUDO_STEPS` steps or when ``tau`` falls below :data:`PSEUDO_MIN`.
In a transient step the same fallback applies to the residual of one time
step. The continuation is compiled only when first needed.

For heat this is a march towards steady state with an artificial capacity;
it needs nothing from the physics (no scale, no parameter to ramp).

Block systems
-------------
A field broken along contact interfaces (ADR 0020, J2) has one function per
continuity group, on a sub-mesh. :class:`NewtonSolver` then takes the residual
as a list of forms (one row per group, integrated on the parent mesh), the
unknown as the list of functions, the sub-meshes' entity maps and the volume
measure of each group; the Jacobian is the block derivative and the PETSc
objects are one matrix and one vector (``kind="mpi"``), so the line search,
the convergence test and the continuation work unchanged. The mass term of the
continuation is ``inner(u_i - u_i^old, v_i)`` over each group's own cells.

Convergence test
----------------
SNES stops when ``||F(u)|| <= max(atol, rtol ||F(u_0)||)``, ``u_0`` being the
start. Relative to the start alone, the test loosens as the start gets worse:
a radiation plate whose walls and surroundings are at 300 K, started from
1e5 K, has ``||F(u_0)|| = 2.4e11`` and SNES stopped after 17 iterations at a
field of up to 717 K, "converged" (so the continuation never ran). Each plain
Newton run therefore uses the relative tolerance

.. math::

    \mathrm{rtol}_\mathrm{eff} = \mathrm{rtol}
        \min\left(1, \frac{\|F(0)\|}{\|F(u_0)\|}\right),

so that it stops at ``||F|| <= max(atol, rtol min(||F(u_0)||, ||F(0)||))``:
the result is at least as converged as if Newton had started from the zero
field. ``F(0)`` (Dirichlet rows ``0 - g`` included) does not depend on the
start and carries the problem's own data (Dirichlet values, sources, ambient
temperatures, the previous step of a transient), in the residual's own units,
so the test is dimensionless and scale-free; ``rtol`` keeps its meaning. A
start at least as close as zero keeps ``rtol`` and the same iterates. If
``F(0)`` is zero (a homogeneous problem) or not finite (a property undefined
at 0), it is not a reference and ``rtol`` is unchanged. The pseudo-time steps
keep plain ``rtol`` (their states are intermediate; the plain Newton run that
ends the continuation uses the test above). Both norms are global, so every
MPI process takes the same decision; the cost is two residual assemblies per
Newton run.

Rejected: checking ``atol`` after a stop by ``rtol`` (``atol`` is absolute, in
the residual's units: ``1e-10`` is round-off for a residual of order 1e3 W and
loose for one of order 1e-12, so it would wrongly fail or pass depending on the
scale); the residual of the start with ``u`` replaced by the Dirichlet data
only (the same as ``F(0)`` without Dirichlet conditions, and its rows at the
conditions vanish, so it is often smaller than ``F(0)`` with no gain: ``F(0)``
already passes the reproducer).

Absolute and step tests (ADR 0029)
----------------------------------
``atol`` is in the residual's units, which carry the physics' scales: the old
default ``1e-10`` was round-off for a heat residual of order 1e3 W and loose
for a 1 cm species slab with ``D = 1e-9 m^2/s``, fed at ``0.05 mol/m^3`` and
consuming of order ``5e-5 mol/(m^3 s)``, whose residual starts between 1e-11
and 1e-9 mol/s. With Michaelis-Menten kinetics (``K = 79 mol/m^3``) SNES
accepted the initial value without an iteration, ``c(L) = 0.05`` instead of
``0.048459``; with ``K = 1 mol/m^3``, after one iteration, ``0.009809``
instead of ``0.010766`` (9 %). Unless the study sets ``absolute_tolerance``,
the absolute test is therefore off (:data:`NO_ABSOLUTE_TOLERANCE`: only a
residual of zero passes it) and Newton stops by one of two scale-free
tests: the relative residual above, or a Newton step below
:data:`STEP_TOLERANCE` times the solution (SNES ``stol``,
``||du|| < stol ||u||``), which ends a solve whose residual is already at
round-off (a start on the solution takes one iteration). An explicit
``absolute_tolerance`` keeps its meaning; if SNES stops by it after iterating
while the residual fell by less than :data:`POOR_DECREASE`, a
``RuntimeWarning`` says it is loose for the problem
(:func:`poor_absolute_stop`). PETSc asks for the step after a failed line search
too, with the norms of the search before it, which may be the previous solve's: a
solve that it so accepts without an iteration failed (:func:`not_solved`). So did one whose steps
are tiny only because the Jacobian is huge, if it leaves more than the zero field does and that is
no round-off (:meth:`NewtonSolver.left_unsolved`).
The linear iterative solver and the coupling checks have no absolute test either when none is given
(:attr:`~omphys.domain.study.SolverSettings.absolute_floor`). Rejected: an
absolute tolerance relative to ``||F(0)||`` (its Dirichlet rows, ``-g``, are in
the field's units and dominate it: in the slab ``||F(0)|| = 0.05`` against
interior rows of order 1e-6, so the test would follow the units of the
Dirichlet values, not the physics), and one relative to ``||F(u_0)||`` (that
is the relative test again; at a start on the solution it is round-off and
never met).

Measured (08/12/2026): the reproducer above now takes 23 iterations to 300 K
(``300.00000000003``), with no continuation. In the integration suite only
the k(T) reproducer started at 600 K has ``||F(u_0)|| > ||F(0)||`` (1.7e5
against 3.9e4); it still takes 5 iterations, to the same result to the last
digit. Every other case keeps ``rtol`` and its iterates.

Measurements (08/12/2026, WSL, dolfinx 0.11): the radiation MMS (3 iterations
per solve, P1 and P2), the radiating wall (5), lumped radiative cooling (CN
404, Euler 4000 over the step), the Kirchhoff k(T) wall (5; transient 69) and
the k(T) MMS (5) converge at the first try with the same iterations and
bit-identical results. The reproducer (``test_heat_newton_continuation``: k
tabulated from 1 to 1000 W/(m K) between 300 and 1000 K, radiation from
2000 K, start at 10 K where k is constant, so the Jacobian misses the rise of
k) stagnated with every SNES line search tried: ``bt`` (the default, also with
100 iterations or quadratic order), ``l2``, ``cp``, ``basic``, ``nleqerr`` and
the trust region ``newtontr``; ``l2``, ``cp``, ``basic`` and ``newtontr`` even
broke radiation cases that converge with ``bt``, so the line search stays
``bt``. A Newton homotopy ``F(u) = (1 - lambda) F(u_0)`` stagnated as well.
Pseudo-transient continuation solves it in 47 pseudo-steps (403 iterations,
the failed first attempt included), to the solution Newton finds from a good
start; remeasured at commit 4e56fc1, before and after the convergence test
above: 25 pseudo-steps, 229 iterations (241 in the transient warm-up).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from typing import Any, Protocol

from omphys.application.ports.simulation import SimulationError
from omphys.domain.study import LineSearch, SolverSettings
from omphys.infrastructure.fenicsx.krylov import prepare_linear_solver
from omphys.infrastructure.fenicsx.not_finite import (
    LIBRARY_ERROR,
    NOT_A_NUMBER,
    WHAT_TO_CHECK,
    library_failure,
    rows_not_finite,
    said_of,
)
from omphys.infrastructure.fenicsx.progress import monitor_newton, warn_once


class NewtonFailedError(SimulationError):
    """Newton's method did not converge, or could not start.

    What adds where and when to the message raises another error from this one.

    Parameters
    ----------
    message : str
        What happened.
    physics : sequence of str, optional
        The physics whose equations are not solved, if the message names them.
    """

    def __init__(self, message: str = "", physics: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.physics = tuple(physics)


class ProblemPreconditioner(Protocol):
    """A preconditioner set up on a problem's PETSc objects, beyond its options.

    E.g. the field split of a monolithic block system
    (:class:`~omphys.infrastructure.fenicsx.fieldsplit.FieldSplit`).
    """

    def configure(self, problem: Any) -> None:
        """Set up the preconditioner of a just-built ``NonlinearProblem``."""

    def scope(self) -> AbstractContextManager[None]:
        """Context around a solve (e.g. the sub-solvers' options in PETSc's database)."""


PSEUDO_START = 1.0
"""First dimensionless pseudo-time step of the continuation."""

PSEUDO_END = 1.0e6
"""Pseudo-time step from which plain Newton's method is tried again."""

PSEUDO_MIN = 1.0e-8
"""Smallest pseudo-time step before the continuation gives up."""

PSEUDO_GROWTH = 10.0
"""Largest factor by which the pseudo-time step grows (or shrinks) per step."""

EASY_STEP = 4
"""Newton iterations up to which a pseudo-time step at least doubles the next one."""

MAX_PSEUDO_STEPS = 100
"""Most pseudo-time steps (converged or not) in one solve."""

ADVICE = (
    "a closer initial value, more iterations (solver.max_iterations) or, in a transient step, "
    "a smaller time step"
)
"""What to try when neither Newton's method nor its continuation converges."""

STATIONARY_ADVICE = (
    "a closer initial value, a finer mesh or more iterations (solver.max_iterations)"
)
"""The same where the solve is known to be stationary: there is no time step."""


NO_ABSOLUTE_TOLERANCE = 1.0e-150
"""SNES absolute tolerance when the study gives none: only a residual of zero passes it.

Zero means that its square, with which the norms and the line search work, is close to underflow
(1e-308). A field whose data have gone back to zero, such as the potential after a pulse, loses 15
orders of magnitude in each solve: at 1e-300 the line search failed, near 1e-162, before this
tolerance was reached.
"""

STEP_TOLERANCE = 1.0e-8
"""SNES step tolerance: Newton stops when its step is below this fraction of the solution."""

POOR_DECREASE = 1.0e-4
"""Residual decrease (final over start) above which a stop by the absolute tolerance warns."""

ROUND_OFF = 1.0e-13
"""Residual of a row, relative to the size of the terms it adds up, that is round-off."""

LOOSE_STEP = 1.0e-6
"""Largest relative step still to make of a solve accepted when its line search failed."""

LOST_STEP = 0.1
"""Relative step still to make above which no digit of the field is known."""

JITTER = 100.0
"""Residual, relative to its change when the field changes in its last digit, that is round-off."""

NO_ROUND_OFF = 1.0e6
"""The same ratio from which a residual is none of it, when only the free values change."""

LINE_SEARCHES = {LineSearch.BACKTRACKING: "bt", LineSearch.BASIC: "basic"}
"""PETSc's ``snes_linesearch_type`` of each line search."""

OUT_OF_ITERATIONS = -5
"""``SNES_DIVERGED_MAX_IT``."""

LINE_SEARCH_FAILED = (-6, -8)
"""Reasons of a solve whose line search found no step that lowers the residual enough:
``SNES_DIVERGED_LINE_SEARCH``, and ``SNES_DIVERGED_LOCAL_MIN`` when the norm has a local
minimum there."""

HUGE_VALUES = "; look for a source, a property or a rate that takes huge values"
"""What makes a line search fail at the first iteration (:func:`not_solved`)."""


NO_SOLUTION = (
    "the residual left in the equations is above that of a field of zeros, or of the start, "
    "though the steps of Newton's method are tiny: the field found is no solution; look for "
    "a source, a property or a rate that takes huge values between the nodes of an element"
)
"""Why a field that Newton's method accepted is refused (:meth:`NewtonSolver.left_unsolved`)."""


def newton_options(settings: SolverSettings, linear: Mapping[str, Any]) -> dict[str, Any]:
    """PETSc SNES options: Newton with line search, the study's tolerances and linear solver.

    Without an ``absolute_tolerance`` in the study, the absolute test is off
    (:data:`NO_ABSOLUTE_TOLERANCE`): Newton stops by the relative residual or
    by its step (:data:`STEP_TOLERANCE`), see the module docstring (ADR 0029).
    """
    atol = settings.absolute_tolerance
    return {
        "snes_type": "newtonls",
        "snes_linesearch_type": LINE_SEARCHES[settings.line_search],
        "snes_rtol": settings.relative_tolerance,
        "snes_atol": NO_ABSOLUTE_TOLERANCE if atol is None else atol,
        "snes_stol": STEP_TOLERANCE,
        "snes_max_it": settings.max_iterations,
        **linear,
    }


def scaled_rtol(rtol: float, start: float, reference: float) -> float:
    """SNES relative tolerance that makes ``rtol`` relative to ``min(start, reference)``.

    ``start`` is ``||F(u_0)||``, ``reference`` is ``||F(0)||`` (see the module
    docstring); a zero or non-finite ``reference`` is not a reference, and
    ``rtol`` is returned unchanged, as it is when the start is no worse.
    """
    import math

    if not (math.isfinite(reference) and 0 < reference < start):
        return rtol
    return rtol * reference / start


def poor_absolute_stop(
    reason: int, iterations: int, start: float, final: float, atol: float
) -> bool:
    """Whether a converged SNES stopped by an explicit absolute tolerance alone, too early.

    True when SNES gave ``SNES_CONVERGED_FNORM_ABS`` (reason 2) after at least
    one iteration, the study set an absolute tolerance, and the residual fell
    by less than :data:`POOR_DECREASE` from ``start`` to ``final``: the
    absolute tolerance is then loose for the scale of the problem. A start
    already below it (no iteration) is accepted silently, as asked.
    """
    return (
        reason == 2
        and iterations > 0
        and atol > NO_ABSOLUTE_TOLERANCE
        and start > 0
        and final > POOR_DECREASE * start
    )


def early_step_stop(start: float, final: float, round_off: float) -> bool:
    """Whether a solve that Newton's step ended, not its residual, was ended too early.

    The residual fell by less than :data:`POOR_DECREASE`, from ``start`` to ``final``, and what is
    left is more than the ``round_off`` of the terms that it adds up (:func:`round_off_of`), so
    another iteration could still lower it.
    """
    return final > POOR_DECREASE * start and final > round_off


def not_solved(iterations: int, step: float, size: float) -> bool:
    """Whether a solve that Newton's step ended made no step, with one still to make.

    PETSc asks whether the last step was small after a failed line search too, and a search that
    fails leaves the norms of the one before it: those of the previous solve, if this one has made
    no iteration. A solve that ended by its step, as at a steady state, so makes it accept the next
    one wherever that starts. ``step`` is the one that the search refused, next to the ``size`` of
    the unknown; whether the residual is at round-off remains to be asked.
    """
    return iterations == 0 and not step <= LOOSE_STEP * size  # one that is not a number too


def worse_than_zero(final: float, data: float) -> bool:
    """Whether a residual is larger than the one its solution is measured by.

    ``data`` is the residual at the zero field or, without one (:func:`data_of`), at the start.
    What Newton's method accepts is normally far below it, so nothing else is computed. A residual
    above it may still be the round-off of terms that are larger than the data:
    :func:`changes_of_last_digit` tells.
    """
    return not final <= data  # one that is not a number too


def data_of(zero: float, start: float) -> float:
    """Return the residual at the zero field, or that at the start if it is zero or not finite."""
    import math

    return zero if math.isfinite(zero) and zero > 0 else start


@dataclass(frozen=True, slots=True)
class EarlyStop:
    """A solve that Newton's step ended too early (:func:`early_step_stop`).

    Parameters
    ----------
    start, final : float
        Residual norms at the start and at the end.
    time : float or None
        End of its time step, in s; ``None`` in a stationary step.
    """

    start: float
    final: float
    time: float | None

    def said(self) -> str:
        """Return the warning."""
        at = "" if self.time is None else f" at t = {self.time:g} s"
        return (
            f"Newton's method stopped too soon{at}: its last step was tiny, but the residual of "
            f"the equations fell only from {self.start:.3g} to {self.final:.3g}. The field hardly "
            "changes any more, but fluxes and balances may be wrong. Look for a source, a "
            "property or a rate that changes almost at once within a very narrow range of the "
            "field; make that change more gradual, and compare the results"
        )


@dataclass(slots=True)
class NewtonStatistics:
    """Work done by Newton's method over one or more solves.

    Attributes
    ----------
    iterations : int
        Newton iterations, those of failed attempts and of the continuation included.
    solves : int
        Nonlinear solves (one per stationary step or time step).
    continued : int
        Solves that needed the continuation fallback.
    pseudo_steps : int
        Pseudo-time steps of the continuation, failed ones included.
    linear_iterations : int
        Iterations of the linear solver over all those Newton iterations (one
        per Newton iteration with a direct solver).
    line_searches : frozenset of str
        PETSc names of the line searches used (steps may differ).
    start : float
        Residual norm at the start of one solve, before any continuation.
    zero : float
        Residual norm of that solve at the zero field.
    picard_iterations : int
        Picard iterations taken before Newton's method, by what solves several fields.
    """

    iterations: int = 0
    solves: int = 0
    continued: int = 0
    pseudo_steps: int = 0
    linear_iterations: int = 0
    line_searches: frozenset[str] = frozenset()
    start: float = 0.0
    picard_iterations: int = 0
    zero: float = 0.0

    def add(self, other: NewtonStatistics) -> None:
        """Add the counts of ``other`` to these."""
        self.iterations += other.iterations
        self.solves += other.solves
        self.continued += other.continued
        self.pseudo_steps += other.pseudo_steps
        self.linear_iterations += other.linear_iterations
        self.line_searches |= other.line_searches
        self.picard_iterations += other.picard_iterations

    @property
    def line_search(self) -> str:
        """The line searches used, by the names of the model file (``solver.line_search``)."""
        return ", ".join(k.value for k, v in LINE_SEARCHES.items() if v in self.line_searches)

    @property
    def strategy(self) -> str:
        """``"line_search"``, or ``"line_search+pseudo_transient"`` if any solve needed it."""
        return "line_search+pseudo_transient" if self.continued else "line_search"


def parts(u: Any) -> list[Any]:
    """Return the functions of a field: itself, or each block of a broken field."""
    return list(u) if isinstance(u, list | tuple) else [u]


def snapshot(u: Any) -> list[Any]:
    """Copy the local values (ghosts included) of each function of a field."""
    return [p.x.array.copy() for p in parts(u)]


def restore(u: Any, values: Sequence[Any]) -> None:
    """Put back values taken by :func:`snapshot` (or the arrays of another field).

    Arrays of another length come from a function of a space that numbers the
    owned degrees of freedom alike but has other ghosts (the constrained space
    of a periodic condition, ADR 0052): only the owned values are copied, and
    the ghosts are left as they were (whether the lengths differ can change from
    one process to another, so no collective update is made here; use
    :func:`copy_field` between functions).
    """
    for p, v in zip(parts(u), values, strict=True):
        if len(v) == len(p.x.array):
            p.x.array[:] = v
            continue
        space = p.function_space
        owned = space.dofmap.index_map.size_local * space.dofmap.index_map_bs
        p.x.array[:owned] = v[:owned]


def copy_field(target: Any, source: Any) -> None:
    """Copy the values of ``source`` into ``target``, block by block.

    Between functions of different spaces that number the owned degrees of
    freedom alike (a field and the unknown on the constrained space of a
    periodic condition, ADR 0052) the owned values are copied and the ghosts
    of ``target`` updated, on every process alike.
    """
    for t, s in zip(parts(target), parts(source), strict=True):
        if t.function_space is s.function_space:
            t.x.array[:] = s.x.array
            continue
        space = t.function_space
        owned = space.dofmap.index_map.size_local * space.dofmap.index_map_bs
        t.x.array[:owned] = s.x.array[:owned]
        t.x.scatter_forward()


class NewtonSolver:
    """Solve ``F(u; v) = 0`` for a dolfinx function ``u``, starting from its current value.

    Newton's method with a backtracking line search; if it fails,
    pseudo-transient continuation from the starting value (see the module
    docstring).

    Parameters
    ----------
    residual : Any
        UFL form ``F(u; v)``, or a list of forms (one row per block).
    u : Any
        The unknown; holds the initial guess and receives the solution. A list
        of functions with a block residual.
    bcs : sequence
        Dirichlet conditions.
    options : Mapping
        PETSc options (see :func:`newton_options`).
    prefix : str
        PETSc options prefix, unique per solve.
    entity_maps : sequence, optional
        Entity maps of the sub-meshes the blocks live on (block residuals).
    measures : sequence, optional
        Volume measure of each block, for the continuation's mass term (block
        residuals); by default ``dx`` over the unknown's mesh.
    mesh : Any, optional
        The mesh the residual is integrated on (the parent mesh of block
        residuals); by default the unknown's.
    update : callable, optional
        ``update(u)``, called with the iterate before every residual
        evaluation, also those of the continuation: the coefficients of
        non-local terms (ADR 0022, see
        :mod:`~omphys.infrastructure.fenicsx.nonlocal_terms`).
    jacobians : sequence of callable, optional
        The ``jacobian`` of those non-local terms (of block residuals, with arrays):
        Newton's method then uses the exact Jacobian, also in the continuation,
        with the options of
        :func:`~omphys.infrastructure.fenicsx.nonlocal_terms.exact_jacobian_options`
        (ADR 0022 option C).
    preconditioner : ProblemPreconditioner, optional
        Set up on the problem (and on the continuation's) after it is built,
        and entered around every solve (block residuals: the field split).
    constraint : Any, optional
        The periodic conditions (ADR 0052; not with non-local terms). Of a single field, the
        :class:`~omphys.infrastructure.fenicsx.constraints.PeriodicSpace`: ``u`` lives on its
        constrained space and the problems assemble the constrained system. Of a block
        residual, the :class:`~omphys.infrastructure.fenicsx.elimination.BlockElimination`,
        which reduces the assembled one. The slave values are set back after every solve
        and every pseudo-time step.
    pointwise : callable, optional
        ``pointwise(u)``, called with the iterate before every residual evaluation, and
        before ``update``: values at the points that the forms hold frozen and whose
        dependence on ``u`` they write themselves (the eliminated state variables, ADR
        0042). Allowed with a constraint, for which ``u`` is then complete.
    match_quadrature : bool, optional
        Integrate the Jacobian with the quadrature of the residual
        (:func:`~omphys.infrastructure.fenicsx.joint_forms.with_degrees_of`).
    """

    def __init__(
        self,
        residual: Any,
        u: Any,
        bcs: Sequence[Any],
        options: Mapping[str, Any],
        prefix: str,
        entity_maps: Sequence[Any] = (),
        measures: Sequence[Any] = (),
        mesh: Any = None,
        update: Callable[[Any], None] | None = None,
        jacobians: Sequence[Callable[[], Any]] = (),
        preconditioner: ProblemPreconditioner | None = None,
        constraint: Any = None,
        pointwise: Callable[[Any], None] | None = None,
        match_quadrature: bool = False,
    ) -> None:
        """Compile the residual and its Jacobian; the continuation is compiled on first need."""
        from omphys.infrastructure.fenicsx.nonlocal_terms import (
            exact_jacobian_options,
            install_jacobian,
            install_update,
        )

        self.u = u
        self.residual = residual
        self.bcs = list(bcs)
        self.jacobians = list(jacobians)
        self.options = exact_jacobian_options(options) if self.jacobians else dict(options)
        self.prefix = prefix
        self.blocked = isinstance(residual, list | tuple)
        self.entity_maps = list(entity_maps)
        self.measures = list(measures)
        self.mesh = parts(u)[0].function_space.mesh if mesh is None else mesh
        self.constraint = constraint
        if constraint is not None and (
            self.jacobians or update is not None or self.blocked != hasattr(constraint, "reduce")
        ):
            msg = (
                "periodic constraints are not available with non-local terms or coupled blocks "
                "yet (ADR 0052)"
            )
            raise SimulationError(msg)
        self.match_quadrature = match_quadrature
        self.problem = _problem(
            residual,
            u,
            self.bcs,
            self.options,
            prefix,
            self.entity_maps,
            constraint,
            match_quadrature,
        )
        self.preconditioner = preconditioner
        if preconditioner is not None:
            preconditioner.configure(self.problem)
        self.update = update
        if update is not None:
            install_update(self.problem, u, update)
        self.pointwise = pointwise
        if pointwise is not None:  # last installed, first called
            install_update(self.problem, u, pointwise, constraint)
        if self.jacobians:
            install_jacobian(self.problem, self.jacobians, self.bcs)
        self.rtol = float(self.problem.solver.getTolerances()[0])
        """The study's relative tolerance (see :func:`scaled_rtol`)."""
        self.statistics = NewtonStatistics()
        """Counts over every call of :meth:`solve`."""
        self._pseudo: _PseudoTransient | None = None
        self.advice = ADVICE
        """What to try if the continuation fails too; a stationary solve sets its own."""
        self.pseudo_steps = MAX_PSEUDO_STEPS
        """Most pseudo-time steps of the continuation."""
        self.full_steps = False
        """Whether Newton's method takes its whole step whatever the line search of the settings.

        For a state already accepted: where one row of a group is at round-off, no step lowers the
        norm of the whole, and a line search would refuse the one that the other rows need.
        """
        self.continuation = True
        """Whether a failed solve falls back to the continuation; an adaptive time
        step turns it off and shrinks the step instead (ADR 0023, answer 3)."""
        self.tells = False
        """Whether to look at what a solve that Newton's step ended has left: one that made no step
        (:func:`not_solved`) fails, and one that ended too early (:func:`early_step_stop`) warns.

        For one physics on its own: what solves a group checks each of its rows.
        """
        self.holds = False
        """Whether that warning waits in :attr:`early`, for a time step that may be refused."""
        self.early: EarlyStop | None = None
        """The first solve since this was last cleared that ended too early, if any."""
        self.time: float | None = None
        """End of the time step being solved, in s, for that warning."""

    def solve(self) -> int:
        """Run Newton's method, with continuation if needed; return the iterations.

        The iterations are those of this call, failed attempts and
        continuation included; the running totals are in :attr:`statistics`.

        Raises
        ------
        NewtonFailedError
            If neither Newton's method nor the continuation converges, or the equations have a
            value that is not finite at the start.
        """
        from dolfinx.fem.petsc import assign

        if self.constraint is not None:  # the Dirichlet values of this solve
            self.constraint.refresh()
        start = self.problem.x.duplicate()
        assign(self.u, start)
        used = str(self.options.get("snes_linesearch_type", "bt"))
        done = NewtonStatistics(solves=1, line_searches=frozenset({used}))
        scope = nullcontext() if self.preconditioner is None else self.preconditioner.scope()
        search = self.problem.solver.getLineSearch()
        if self.full_steps:
            search.setType("basic")
        try:
            with scope:
                return self._solve(start, done)
        finally:
            if self.full_steps:
                search.setType(used)

    def _solve(self, start: Any, done: NewtonStatistics) -> int:
        """Body of :meth:`solve`; ``start`` holds the starting value and is destroyed here."""
        from dolfinx.fem.petsc import assign

        try:
            refused = False
            unsolved = False
            if self.run(self.problem, done, self.rtol):
                refused = self.made_no_step(done)
                unsolved = not refused and self.left_unsolved(done)
                if not (refused or unsolved):
                    self._look_at_stop(done)
                    return done.iterations
            first = int(self.problem.solver.getConvergedReason())
            if refused:  # what PETSc gives to the same failure in a first solve
                first = LINE_SEARCH_FAILED[0]
            hint = self._advice(first) + (HUGE_VALUES if refused else "")
            if unsolved:
                hint = f"; {NO_SOLUTION}"
            said = f"PETSc reason {first}" if first else f"PETSc error {LIBRARY_ERROR}"
            assign(start, self.u)
            self._refuse_not_finite(start)
            if not self.continuation:
                msg = (
                    f"Newton's method did not converge ({said}, "
                    f"{done.iterations} iterations){hint}"
                )
                raise NewtonFailedError(msg)
            done.continued = 1
            if self._pseudo is None:
                self._pseudo = _PseudoTransient(self)
            if self._pseudo.march(self, done):
                self._look_at_stop(done)
                return done.iterations
            msg = (
                f"Newton's method did not converge ({said}), nor its "
                f"pseudo-transient continuation ({done.pseudo_steps} steps, "
                f"{done.iterations} iterations in all); try {self.advice}{hint}"
            )
            raise NewtonFailedError(msg)
        finally:
            start.destroy()
            self.statistics.add(done)

    def run(self, problem: Any, done: NewtonStatistics, rtol: float | None = None) -> bool:
        """Solve this problem or that of the continuation from ``u``; say if it converged.

        :func:`_run`, and a new linear solver if MUMPS or LAPACK broke off the one it has: the
        next solve, of this call or of a shorter time step, needs one that works (ADR 0029).
        """
        named = {} if self.constraint is None else {"constraint": self.constraint}
        converged = _run(problem, self.u, done, rtol, **named)
        if int(problem.solver.getConvergedReason()) == 0:
            _renew(problem, self.u, self.options, self.preconditioner)
        return converged

    def made_no_step(self, done: NewtonStatistics) -> bool:
        """Whether PETSc accepted a solve that left the field where it was, unsolved (ADR 0029).

        Where the residual is at round-off no step can lower it, as in a start on the solution.
        It may also be that of a few very large rows, which hide that the others are not solved:
        whole steps are then taken, and kept if they settle. If they do not, the field is accepted
        as it was, unless the step still to make is above :data:`LOST_STEP` of it: nothing is then
        known of it. Only a solve without an iteration costs something.
        """
        import math

        from petsc4py import PETSc

        problem = self.problem
        snes, x = problem.solver, problem.x
        if (
            not self.tells
            or snes.getConvergedReason() != PETSc.SNES.ConvergedReason.CONVERGED_SNORM_RELATIVE
        ):
            return False
        step, size = float(snes.getSolutionUpdate().norm()), float(x.norm())
        if not not_solved(snes.getIterationNumber(), step, size):
            return False
        final = float(snes.getFunctionNorm())
        matrix = problem.P_mat or problem.A
        bounds = []
        if matrix.getType() != "python":
            bounds += round_off_of(matrix, x, [x.getLocalSize()])
        bounds.append(JITTER * self._jitter())
        known = [bound for bound in bounds if math.isfinite(bound)]  # the others overflowed
        if any(final <= bound for bound in known):
            return not self._take_whole_steps(done) and not step <= LOST_STEP * size
        return len(known) == len(bounds) or not self._take_whole_steps(done)

    def left_unsolved(self, done: NewtonStatistics) -> bool:
        """Whether a field whose last step was small is no solution of the equations.

        The Jacobian is integrated at other points than the residual. Where a source is huge at one
        of them alone, as where an element of degree 2 overshoots, every step is tiny, whatever the
        residual, and the round-off of the terms of the Jacobian is as huge (ADR 0029). The
        residual itself tells: it is above that of the zero field, and hardly changes when the
        free values change in their last digit.
        """
        from petsc4py import PETSc

        snes = self.problem.solver
        if (
            not self.tells
            or snes.getConvergedReason() != PETSc.SNES.ConvergedReason.CONVERGED_SNORM_RELATIVE
        ):
            return False
        final, data = float(snes.getFunctionNorm()), data_of(done.zero, done.start)
        if not worse_than_zero(final, data):
            return False
        [change] = self.change_of_free_values()
        return final > NO_ROUND_OFF * change  # one that is not a number says nothing

    def change_of_free_values(self, sizes: Sequence[int] | None = None) -> list[float]:
        """Return :func:`changes_of_last_digit` of all but the prescribed values, at ``problem.x``.

        Of each row of blocks, whose local ``sizes`` are given, or of the whole.
        """
        import numpy as np

        from omphys.infrastructure.fenicsx.blocks import bcs_by_block

        spaces = [p.function_space for p in parts(self.u)]
        owned = [space.dofmap.index_map.size_local * space.dofmap.index_map_bs for space in spaces]
        rows = bcs_by_block(spaces, self.bcs) if self.blocked else [self.bcs]
        fixed = np.zeros(sum(owned), dtype=bool)
        for end, size, bcs in zip(np.cumsum(owned), owned, rows, strict=True):
            for bc in bcs:
                dofs = bc.dof_indices()[0]
                fixed[end - size + dofs[dofs < size]] = True
        sizes = [self.problem.x.getLocalSize()] if sizes is None else sizes
        return self._changes(sizes, np.flatnonzero(fixed))

    def _changes(self, sizes: Sequence[int], fixed: Any = ()) -> list[float]:
        """Return :func:`changes_of_last_digit`, the constrained values complete again."""
        found = changes_of_last_digit(self.problem, sizes, fixed)
        if self.constraint is not None:  # an evaluation leaves out the offset of the slaves
            self.constraint.complete(self.u)
        return found

    def _take_whole_steps(self, done: NewtonStatistics) -> bool:
        """Solve on from the field without a line search, until the steps are small.

        Return whether they were; the field is left as it was if not.
        """
        from dolfinx.fem.petsc import assign

        before = snapshot(self.u)
        search = self.problem.solver.getLineSearch()
        used = search.getType()
        search.setType("basic")
        try:
            settled = self.run(self.problem, done, 0.0)
        finally:
            search.setType(used)
        if not settled:
            restore(self.u, before)
            x = self.problem.x
            assign(self.u, x)
            residual = x.duplicate()
            self.problem.solver.computeFunction(x, residual)  # what the forms hold of the field
            residual.destroy()
            if self.constraint is not None:  # an evaluation leaves out the offset of the slaves
                self.constraint.complete(self.u)
        return settled

    def _look_at_stop(self, done: NewtonStatistics) -> None:
        """Warn if Newton's step ended the solve while the residual could still fall (ADR 0029).

        Only a solve whose residual hardly fell costs something: at most a copy of the matrix that
        is there already, and a product with it.
        """
        from petsc4py import PETSc

        problem = self.problem
        snes = problem.solver
        if (
            not self.tells
            or self.early is not None
            or snes.getConvergedReason() != PETSc.SNES.ConvergedReason.CONVERGED_SNORM_RELATIVE
        ):
            return
        final = float(snes.getFunctionNorm())
        matrix = problem.P_mat or problem.A
        if final <= POOR_DECREASE * done.start or matrix.getType() == "python":
            return
        # a part of the round-off, without a copy of the matrix: enough at a steady state
        diagonal = matrix.getDiagonal()
        diagonal.pointwiseMult(diagonal, problem.x)
        least = ROUND_OFF * float(diagonal.norm())
        diagonal.destroy()
        if final <= least:
            return
        [noise] = round_off_of(matrix, problem.x, [problem.x.getLocalSize()])
        if not early_step_stop(done.start, final, noise):
            return
        if not early_step_stop(done.start, final, JITTER * self._jitter()):
            return
        self.early = EarlyStop(done.start, final, self.time)
        if not self.holds:
            self.tell()

    def _jitter(self) -> float:
        """Norm of the change of the residual when the field changes in its last digit.

        It sees the round-off inside a term, such as a reaction that is the difference of two
        large rates, which the Jacobian does not show.
        """
        return self._changes([self.problem.x.getLocalSize()])[0]

    def tell(self) -> None:
        """Warn of what waits in :attr:`early`, if anything; once in each step of a study."""
        if self.early is not None:
            warn_once(self.early.said(), "newton")
        self.early = None

    def _refuse_not_finite(self, start: Any) -> None:
        """Refuse equations with a value that is not finite at the start, naming them.

        Neither a line search nor the continuation gets anywhere from there. The constrained
        values of the unknown are complete again afterwards.

        Raises
        ------
        NewtonFailedError
            If the residual or the Jacobian has such a value.
        """
        problem = self.problem
        matrix = problem.P_mat or problem.A
        if matrix.getType() == "python":  # its action only: nothing to look into
            return
        residual = start.duplicate()
        x = start.copy()
        try:
            problem.solver.computeFunction(x, residual)
            problem.solver.computeJacobian(x, problem.A, matrix)
            unknowns = parts(self.u)
            found = rows_not_finite([p.function_space for p in unknowns], matrix, residual)
        finally:
            residual.destroy()
            x.destroy()
        if self.constraint is not None:  # an evaluation leaves out the offset of the slaves
            self.constraint.complete(self.u)
        if found:
            where = said_of([unknowns[i].name for i in found]) if self.blocked else "the equation"
            msg = (
                "Newton's method cannot start: a value that is not a number (NaN) or is infinite "
                f"in {where}, at the fields it starts from; {WHAT_TO_CHECK}"
            )
            raise NewtonFailedError(msg)

    def _advice(self, reason: int) -> str:
        """Say what else to try for what stopped the first attempt; empty if nothing special."""
        if reason == NOT_A_NUMBER:
            return (
                "; it met a value that is not a number (NaN) or is infinite on the way, though "
                f"not at its start: {WHAT_TO_CHECK}"
            )
        if self.options.get("snes_linesearch_type", "bt") != "bt":
            return ""
        if reason in LINE_SEARCH_FAILED:
            return (
                "; the backtracking line search found no step that lowers the residual: "
                "solver.line_search: basic takes the full steps instead"
            )
        if reason == OUT_OF_ITERATIONS:  # it may be cutting every step short
            return "; if more iterations do not help, try solver.line_search: basic"
        return ""

    def close(self) -> None:
        """Free the exact Jacobian's operator of this solver and its continuation, now.

        Collective: every process calls it at the same point (see
        :func:`~omphys.infrastructure.fenicsx.nonlocal_terms.release_jacobian`).
        The solver cannot be used afterwards. Nothing to do without non-local
        Jacobians.
        """
        from omphys.infrastructure.fenicsx.nonlocal_terms import release_jacobian

        release_jacobian(self.problem)
        if self._pseudo is not None:
            release_jacobian(self._pseudo.problem)


def _problem(
    residual: Any,
    u: Any,
    bcs: list[Any],
    options: Mapping[str, Any],
    prefix: str,
    entity_maps: Sequence[Any],
    constraint: Any,
    match_quadrature: bool = False,
) -> Any:
    """Build the SNES problem: dolfinx's, or a constrained one (ADR 0052)."""
    problem = _built(residual, u, bcs, options, prefix, entity_maps, constraint, match_quadrature)
    prepare_linear_solver(problem.solver.getKSP(), [p.function_space for p in parts(u)])
    return problem


def _built(
    residual: Any,
    u: Any,
    bcs: list[Any],
    options: Mapping[str, Any],
    prefix: str,
    entity_maps: Sequence[Any],
    constraint: Any,
    match_quadrature: bool = False,
) -> Any:
    """Body of :func:`_problem`, before its linear solver is set."""
    blocked = isinstance(residual, list | tuple)
    if constraint is not None and not blocked:
        from omphys.infrastructure.fenicsx.constraints import constrained_nonlinear_problem

        return constrained_nonlinear_problem(
            residual, u, constraint, bcs, dict(options), prefix, entity_maps, match_quadrature
        )
    from dolfinx.fem.petsc import NonlinearProblem

    from omphys.infrastructure.fenicsx.joint_forms import compile_residual

    unknowns = list(parts(u)) if blocked else u
    form, jacobian = compile_residual(
        list(residual) if blocked else residual, unknowns, entity_maps, match_quadrature
    )
    problem = NonlinearProblem(
        form,
        unknowns,
        J=jacobian,
        bcs=bcs,
        petsc_options=dict(options),
        petsc_options_prefix=prefix,
        kind="mpi" if blocked else None,
    )
    return problem if constraint is None else constraint.reduce(problem)


def _renew(
    problem: Any, u: Any, options: Mapping[str, Any], preconditioner: ProblemPreconditioner | None
) -> None:
    """Give a problem a new linear solver and residual vector (collective).

    An error that leaves ``KSPSolve`` halfway leaves the vector locked for reading and the
    preconditioner as if the solve went on: the next solve would stop at either, with an error
    about PETSc's own state. The problem owns its first vector and the SNES any later one, so at
    most one is there to no use. What is replaced is destroyed here: left to Python, PETSc would
    keep it until the end of a program of several processes.
    """
    from petsc4py import PETSc

    snes = problem.solver
    vector, (residual, args, kargs) = snes.getFunction()
    snes.setFunction(residual, vector.duplicate(), args=args, kargs=kargs)
    vector.destroy()  # this reference to it
    broken = snes.getKSP()
    solver = PETSc.KSP().create(snes.comm)
    prefix = snes.getOptionsPrefix() or ""
    solver.setOptionsPrefix(prefix)
    database = PETSc.Options()
    chosen = {k: v for k, v in options.items() if not k.startswith("snes_")}
    for key, value in chosen.items():
        database[prefix + key] = value
    solver.setFromOptions()
    for key in chosen:
        del database[prefix + key]
    snes.setKSP(solver)
    broken.destroy()
    prepare_linear_solver(solver, [p.function_space for p in parts(u)])
    if preconditioner is not None:
        preconditioner.configure(problem)


def _run(
    problem: Any,
    u: Any,
    done: NewtonStatistics,
    rtol: float | None = None,
    constraint: Any = None,
) -> bool:
    """Solve ``problem`` from ``u`` (which receives the last iterate); return whether it converged.

    Same steps as ``NonlinearProblem.solve`` of dolfinx. With ``rtol`` (the
    study's relative tolerance) the relative test is measured against the
    smaller of the starting residual and the zero-field residual (see
    :func:`scaled_rtol`), and a stop by a loose explicit absolute tolerance
    warns (see :func:`poor_absolute_stop`); without it, against the starting
    residual only. With a periodic ``constraint`` (ADR 0052) the slave values
    of ``u`` are set from its masters after the solve.

    A failure inside MUMPS or LAPACK that PETSc raises as an error (:data:`LIBRARY_ERROR`), as
    some that a NaN causes, is a solve that did not converge, with the reason 0. MUMPS gives
    its error to every process, so all of them get here.
    """
    from dolfinx.fem.petsc import assign
    from petsc4py import PETSc

    snes, x = problem.solver, problem.x
    monitor_newton(problem)
    assign(u, x)
    start = 0.0
    if rtol is not None:
        start, reference = _start_and_zero_norms(snes, x)
        if done.start == 0.0:
            done.start, done.zero = start, reference
        snes.setTolerances(rtol=scaled_rtol(rtol, start, reference))
    broken = False
    try:
        snes.solve(None, x)
    except PETSc.Error as error:
        if not library_failure(error):
            raise
        broken = True
        snes.setConvergedReason(PETSc.SNES.ConvergedReason.CONVERGED_ITERATING)
    x.ghostUpdate(addv=PETSc.InsertMode.INSERT, mode=PETSc.ScatterMode.FORWARD)
    assign(x, u)
    if constraint is not None:
        constraint.complete(u)
    iterations = int(snes.getIterationNumber())
    done.iterations += iterations
    done.linear_iterations += int(snes.getLinearSolveIterations())
    reason = int(snes.getConvergedReason())
    if rtol is not None and not broken:
        final = float(snes.getFunctionNorm())
        atol = float(snes.getTolerances()[1])
        if poor_absolute_stop(reason, iterations, start, final, atol):
            import warnings

            warnings.warn(
                f"Newton's method stopped by solver.absolute_tolerance ({atol:g}) with the "
                f"residual down only from {start:.3g} to {final:.3g} in {iterations} "
                "iterations: the tolerance is loose for the scale of this problem; remove "
                "it (the default criterion is scale-free) or lower it",
                RuntimeWarning,
                stacklevel=3,
            )
    return reason > 0


def round_off_of(matrix: Any, x: Any, sizes: Sequence[int]) -> list[float]:
    r"""Norm of each row of blocks that is round-off of its terms at ``x`` (collective).

    :data:`ROUND_OFF` times :math:`\|\sum_j |J_{ij}|\,|x_j|\|` of the Jacobian ``matrix``, which
    stays as it is; ``sizes`` holds the local size of each row of blocks. Infinite where the
    square of a norm overflows.
    """
    import math

    import numpy as np
    from mpi4py import MPI

    size, total, matrix = x.copy(), x.duplicate(), matrix.copy()
    try:
        starts, columns, entries = matrix.getValuesCSR()
        matrix.setValuesCSR(starts, columns, np.abs(entries))
        matrix.assemble()
        size.abs()
        matrix.mult(size, total)
        values = total.getArray(readonly=True)
        with np.errstate(over="ignore"):  # infinite then: it says nothing
            squares = [float(np.dot(row, row)) for row in np.split(values, np.cumsum(sizes)[:-1])]
        sums = x.comm.tompi4py().allreduce(np.array(squares), op=MPI.SUM)
        return [ROUND_OFF * math.sqrt(float(value)) for value in sums]
    finally:
        for thing in (size, total, matrix):
            thing.destroy()


def changes_of_last_digit(problem: Any, sizes: Sequence[int], fixed: Any = ()) -> list[float]:
    """Norm of the change of each row of blocks when the field changes in its last digit.

    Round-off as the residual itself has it, whatever the Jacobian says. Two evaluations at the
    ``x`` of the ``problem``, where its unknown, and what the forms hold of it, are afterwards.
    ``sizes`` holds the local size of each row of blocks and ``fixed`` the local places that keep
    their value: what a prescribed one is off by is multiplied by its column of the Jacobian.
    Collective.
    """
    import numpy as np
    from mpi4py import MPI

    snes, x = problem.solver, problem.x
    moved, other, residual = x.copy(), x.duplicate(), x.duplicate()
    try:
        signs = np.random.default_rng(0).choice([-1.0, 1.0], moved.getLocalSize())
        signs[np.asarray(fixed, dtype=np.int64)] = 0.0
        moved.array[:] *= 1.0 + 4 * np.finfo(float).eps * signs
        snes.computeFunction(moved, other)
        snes.computeFunction(x, residual)
        other.axpy(-1.0, residual)
        values = other.getArray(readonly=True)
        with np.errstate(over="ignore"):  # infinite then
            squares = [float(np.dot(row, row)) for row in np.split(values, np.cumsum(sizes)[:-1])]
        total = x.comm.tompi4py().allreduce(np.array(squares), op=MPI.SUM)
        return [float(np.sqrt(value)) for value in total]
    finally:
        for vector in (moved, other, residual):
            vector.destroy()


def _start_and_zero_norms(snes: Any, x: Any) -> tuple[float, float]:
    """``(||F(x)||, ||F(0)||)``, global norms (the same on every MPI process).

    The evaluation at zero overwrites the problem's unknown, which ``snes.solve``
    sets again from ``x``.
    """
    residual = x.duplicate()
    zero = x.duplicate()
    try:
        snes.computeFunction(x, residual)
        start = float(residual.norm())
        zero.set(0.0)
        snes.computeFunction(zero, residual)
        reference = float(residual.norm())
    finally:
        residual.destroy()
        zero.destroy()
    return start, reference


class _PseudoTransient:
    """Pseudo-transient continuation of a :class:`NewtonSolver` (see the module docstring).

    It does not keep a reference to its :class:`NewtonSolver` (which owns it):
    a reference cycle would leave both, and their PETSc objects, to Python's
    cycle collector, which runs at different moments on different MPI
    processes; dolfinx destroys a problem's SNES, matrices and vectors in
    ``__del__``, and those destructions are collective, so one process would
    wait for the others inside an unrelated solve (measured 08/12/2026: the
    integration suite hung with ``mpirun -n 2``). Freed by reference counting,
    the objects go at the same point of the program on every process.
    """

    def __init__(self, newton: NewtonSolver) -> None:
        """Compile ``F(u) + kappa inner(u - u_old, v) dx`` and the mass matrix."""
        import ufl
        from dolfinx import default_scalar_type, fem
        from dolfinx.fem.petsc import assemble_matrix

        unknowns = parts(newton.u)
        rows = list(newton.residual) if newton.blocked else [newton.residual]
        measures = newton.measures or [ufl.dx(domain=p.function_space.mesh) for p in unknowns]
        mesh = newton.mesh  # where the residual is integrated
        self.old = [fem.Function(p.function_space) for p in unknowns]
        self.kappa = fem.Constant(mesh, default_scalar_type(0.0))
        pseudo = []
        self.mass_norm = 0.0
        """Sum of the absolute diagonal of the mass matrix of every block."""
        maps = newton.entity_maps or None
        for u, old, row, dx in zip(unknowns, self.old, rows, measures, strict=True):
            v = row.arguments()[0]
            pseudo.append(row + self.kappa * ufl.inner(u - old, v) * dx)
            # the test function's space: with a periodic constraint the unknown lives on the
            # constrained space, whose ghosts differ (ADR 0052); otherwise it is the same
            trial = ufl.TrialFunction(
                u.function_space if newton.constraint is None else v.ufl_function_space()
            )
            mass = assemble_matrix(fem.form(ufl.inner(trial, v) * dx, entity_maps=maps))
            mass.assemble()
            diagonal = mass.getDiagonal()
            self.mass_norm += float(diagonal.norm(1))
            diagonal.destroy()
            mass.destroy()
        self.problem = _problem(
            pseudo if newton.blocked else pseudo[0],
            newton.u,
            newton.bcs,
            newton.options,
            f"{newton.prefix}ptc_",
            newton.entity_maps,
            newton.constraint,
            newton.match_quadrature,
        )
        if newton.preconditioner is not None:
            newton.preconditioner.configure(self.problem)
        if newton.update is not None:
            from omphys.infrastructure.fenicsx.nonlocal_terms import install_update

            install_update(self.problem, newton.u, newton.update)
        if newton.pointwise is not None:
            from omphys.infrastructure.fenicsx.nonlocal_terms import install_update

            install_update(self.problem, newton.u, newton.pointwise, newton.constraint)
        if newton.jacobians:
            from omphys.infrastructure.fenicsx.nonlocal_terms import install_jacobian

            install_jacobian(self.problem, newton.jacobians, newton.bcs)

    def march(self, newton: NewtonSolver, done: NewtonStatistics) -> bool:
        """March in pseudo-time from ``newton.u``, then finish with Newton; return if converged."""
        from dolfinx.fem.petsc import assign

        snes = newton.problem.solver
        x = newton.problem.x
        residual = x.duplicate()
        assign(newton.u, x)
        jacobian = newton.problem.A
        snes.computeFunction(x, residual)
        snes.computeJacobian(x, jacobian, newton.problem.P_mat or jacobian)
        if newton.constraint is not None:  # an evaluation leaves out the offset of the slaves
            newton.constraint.complete(newton.u)
        diagonal = jacobian.getDiagonal()
        scale = diagonal.norm(1) / max(self.mass_norm, 1e-300)
        diagonal.destroy()
        norm = residual.norm()
        tau = PSEUDO_START
        try:
            while done.pseudo_steps < newton.pseudo_steps and tau >= PSEUDO_MIN:
                if tau >= PSEUDO_END:
                    reached = snapshot(newton.u)
                    if (
                        newton.run(newton.problem, done, newton.rtol)
                        and not newton.made_no_step(done)
                        and not newton.left_unsolved(done)
                    ):
                        return True
                    restore(newton.u, reached)  # keep marching from the last pseudo-step
                    tau = PSEUDO_END / PSEUDO_GROWTH
                    continue
                copy_field(self.old, newton.u)
                self.kappa.value = scale / tau
                done.pseudo_steps += 1
                before = done.iterations
                if not newton.run(self.problem, done):
                    copy_field(newton.u, self.old)
                    tau /= 4
                    continue
                assign(newton.u, x)
                snes.computeFunction(x, residual)
                if newton.constraint is not None:
                    newton.constraint.complete(newton.u)
                new = residual.norm()
                ratio = norm / new if new > 0 else PSEUDO_GROWTH
                if done.iterations - before <= EASY_STEP:
                    ratio = max(ratio, 2.0)
                tau *= min(max(ratio, 1 / PSEUDO_GROWTH), PSEUDO_GROWTH)
                norm = new
            return False
        finally:
            residual.destroy()
