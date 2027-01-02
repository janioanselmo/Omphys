r"""Eigenvalue steps (ADR 0028): ``K phi = lambda M phi`` from a formulation's own forms.

The stiffness ``K`` is the bilinear form ``a`` of :meth:`FenicsxFormulation.stationary`
and the mass ``M`` the form of :meth:`FenicsxFormulation.mass` (the one multiplying
the highest time derivative). Both are assembled with the Dirichlet conditions of
the stationary forms as homogeneous conditions: their rows and columns are zeroed,
with 1 on the diagonal of ``K`` and 0 on that of ``M`` (option D1 of the ADR), so
each constrained degree of freedom gives an eigenvalue at infinity, which a shift
near the spectrum of interest never finds. Loads and the values of Dirichlet
conditions are ignored; Robin terms (convection, springs) stay in ``K``.

:class:`SlepcEigenSolver`, the adapter of the
:class:`~omphys.application.ports.eigen.EigenSolver` port, solves the generalized
Hermitian problem (``GHEP``) with Krylov-Schur on the shift-and-invert
transformation, ``(K - sigma M)^{-1} M``, factorised once by MUMPS. With a target of
zero (the lowest modes, the default) the shift is a small negative number,
``-1e-6`` times the largest ratio of the diagonals of ``K`` and ``M``, so that a
free body (singular ``K``, rigid-body modes at zero) factorises without relying
on MUMPS' handling of null pivots; the modes found are the same.

A Krylov method can pass over copies of a repeated eigenvalue, which any symmetric
body has, and return the next ones instead. So the modes found are deflated and
the solver looks again, with the same factorisation, until what is left holds nothing nearer
(:meth:`SlepcEigenSolver.solve`).

For a second-order field (``eigenfrequency``) ``lambda = omega^2`` and the natural
frequency is ``omega / (2 pi)``; for a first-order field (``eigenvalue``) ``lambda``
is a decay rate in 1/s.

A ``buckling`` step (ADR 0051, section 3) solves ``K phi = -lambda K_sigma phi``,
with ``K_sigma`` the formulation's geometric stiffness of the previous step's
solution, written ``K_sigma phi = mu K phi`` with ``mu = -1/lambda``: ``B = K`` is
positive definite once the body is supported, ``A = K_sigma`` indefinite with 0 on
the Dirichlet rows (``mu = 0``, never found). ``GHEP``, Krylov-Schur, spectral
transformation ``shift`` at 0 (one MUMPS factorisation of ``K``), largest ``|mu|``.

An ``eigenfrequency`` step with ``prestress: previous`` (ADR 0051, PR 4) replaces
``K`` by ``K + K_sigma`` about the previous step's solution ``u_0``. A physics with
nonlinear terms (a hyperelastic solid) has no separate ``K_sigma``: its tangent
at ``u_0``, ``K_T(u_0) = a + dN/du(u_0)``, the exact Jacobian of Newton's method,
already holds it and replaces ``K``. A buckling step of such a physics takes
``K = K_T(0)`` and ``K_sigma = K_T(u_0) - K_T(0)``: the change of the tangent from
the unloaded body to the reference load, extrapolated linearly in the load
factor (it holds the initial-displacement stiffness too, ``O(u_0)`` smaller than
``K_sigma`` when the strains are small). A tangent must be symmetric (no follower
loads) for the ``GHEP`` solve.

In a mixed formulation of a nonlinear model (``incompressible_neo_hookean``) that
difference also acts on the pressure, and neither matrix is definite: no elimination
of the pressure leaves a pencil linear in ``lambda``. So ``K phi = -lambda K_sigma phi`` is
solved as a general problem, by inversion of ``K``, for the ``lambda`` closest to zero; the
real ones are load factors (ADR 0051, note of 2026-12-27 on that model).

An ``eigenvalue`` step whose ``K`` is not symmetric, that of a field carried by a flow, is a
non-symmetric problem (``GNHEP``; :mod:`.eigen_nonsymmetric`), with complex pairs of
eigenvalues; its symmetry is measured (:func:`asymmetry`).

An ``eigenfrequency`` step of a formulation with a first time derivative next to its inertia
(``viscous_damping``) gives damped modes, ``(lambda^2 M + lambda C + K) u = 0``
(:mod:`.eigen_quadratic`). The Rayleigh damping of a physics, used with ``damped: true``, needs
no such problem: ``C = a_M M + b_K K`` leaves the undamped modes as they are
(:func:`rayleigh_root`). About a prestress that holds for ``a_M`` only: ``C = a_M M + b_K K_0``,
with the stiffness ``K_0`` of the unloaded body as in transient steps, and the problem is
quadratic if ``b_K`` is not zero.

What a formulation with ``mode_quantities`` reports of each real mode goes with it
(:class:`~.context.ModeQuantities`). What any formulation notes in the context goes to the run's
notes, once.

The modes of an ``eigenfrequency`` step of a displacement field (a vector of
time order 2 in a unit of length) carry their participation factors and effective
masses (:class:`ModalMasses`; ADR 0051, section 6), with the same ``M``.

With periodic constraints (ADR 0052) both matrices are assembled on the constrained
space, ``C^T K C`` and ``C^T M C`` for ``u = C w``. The target degrees of freedom
are left with the diagonals of the Dirichlet rows, so they too give eigenvalues at
infinity (``mu = 0`` when buckling); the modes written have them set from the source.

``slepc4py``, ``petsc4py`` and dolfinx are imported inside the functions.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from omphys.application.ports.eigen import EigenPairs, EigenProblem, EigenRequest, ModalMass
from omphys.application.ports.simulation import (
    SENSITIVE,
    MeshedGeometry,
    ModeSummary,
    SimulationError,
)
from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.domain.physics import FieldRank, FieldVariable, PhysicsSetup, Translation
from omphys.domain.shared import Quantity
from omphys.domain.study import (
    Buckling,
    Eigenfrequency,
    EigenStep,
    Eigenvalue,
    Normalization,
    Prestress,
)
from omphys.domain.study.settings import DEFAULT_EIGEN_TOLERANCE
from omphys.infrastructure.fenicsx.constraints import ConstrainedAssembly, periodic_space
from omphys.infrastructure.fenicsx.context import (
    FenicsxContext,
    FenicsxFormulation,
    LinearForms,
    LoadStiffness,
)
from omphys.infrastructure.fenicsx.direct import set_up_eigensolver
from omphys.infrastructure.fenicsx.free_level import fix_free_constant
from omphys.infrastructure.fenicsx.mixed import FieldView
from omphys.infrastructure.fenicsx.output import FieldOutput, mode_file
from omphys.infrastructure.fenicsx.property_signs import PropertyDeparture, PropertySigns
from omphys.infrastructure.fenicsx.transient import viscous_form

TOLERANCE = DEFAULT_EIGEN_TOLERANCE
"""Relative tolerance of each eigenpair by default (SLEPc's ``eps_tol``); ``solver.tolerance``."""

SHIFT_FRACTION = 1e-6
"""The default shift is ``-SHIFT_FRACTION`` times the largest diagonal ratio of K to M."""

ZERO_FRACTION = 1e-14
"""An eigenvalue below ``ZERO_FRACTION`` times the largest diagonal ratio of K to M is zero.

That ratio is of the order of the largest eigenvalue of the discrete problem;
the rounding error of a zero eigenvalue (a rigid-body mode) is about the machine
precision times it (measured 2.5e-17 on the free-free bar of ADR 0028).
"""

RELATIVE_ZERO = 1e-8
"""An eigenvalue below ``RELATIVE_ZERO`` times the largest one returned is also zero."""

SYMMETRY_TOLERANCE = 1e-10
"""A matrix is symmetric when ``||A - A^T||_F <= SYMMETRY_TOLERANCE ||A||_F``."""

NEARER = 1e-8
"""A mode was missed if it is nearer than the last one found by this relative margin."""

NOTHING_LEFT = 77
"""PETSc's code (inconsistent data) when a search's start vector lies in the deflated space."""

GENERAL = (EigenProblem.NON_SYMMETRIC, EigenProblem.INDEFINITE)
"""Problems solved without a definite matrix (``GNHEP``; :mod:`.eigen_nonsymmetric`)."""

BUCKLING_SEARCH = 2
"""A buckling step asks SLEPc for this many times its ``modes`` (both signs of ``mu``)."""


class SlepcEigenSolver:
    """SLEPc adapter of the ``EigenSolver`` port: Krylov-Schur, MUMPS LU.

    The problem is ``GHEP`` (``A`` symmetric, ``B`` symmetric positive
    semi-definite). :attr:`EigenProblem.SYMMETRIC_DEFINITE`: shift-and-invert
    at the target, the eigenvalues closest to it. :attr:`EigenProblem.BUCKLING`:
    the transformation ``shift`` at 0 (``B^-1 A``, ``B`` factorised), the
    eigenvalues of largest magnitude. :attr:`EigenProblem.NON_SYMMETRIC` is ``GNHEP``
    (:func:`.eigen_nonsymmetric.solve_nonsymmetric`). The request's options are set under its
    prefix before ``setFromOptions`` and removed after the solve; the command
    line can still override any of them (``-<prefix>eps_...``).

    When all the pairs asked for converge, the search is repeated in the complement of
    their vectors for the one pair that comes next, as long as that one is nearer than
    the last kept: it is then a missed copy of a repeated eigenvalue.
    """

    def solve(self, a: Any, b: Any, request: EigenRequest) -> EigenPairs:
        """Find the ``request.count`` eigenpairs the request's problem asks for.

        Raises
        ------
        SimulationError
            If SLEPc is not installed or the solve fails.
        """
        try:
            from petsc4py import PETSc
            from slepc4py import SLEPc  # noqa: F401
        except ImportError as error:  # pragma: no cover - SLEPc ships with dolfinx
            msg = f"eigenvalue steps need slepc4py ({error}); see environment.yml"
            raise SimulationError(msg) from error

        if request.problem in GENERAL:
            from omphys.infrastructure.fenicsx.eigen_nonsymmetric import solve_nonsymmetric

            return solve_nonsymmetric(a, b, request)
        with configured(a, b, request, request.count) as eps:
            try:
                eps.solve()
                converged = int(eps.getConverged())
                pairs = [_pair(eps, a, index) for index in range(min(converged, request.count))]
                if converged >= request.count:
                    _add_missed(eps, a, pairs)
            except (PETSc.Error, SystemError) as error:  # SystemError: raised in a callback
                msg = f"the eigensolver failed (PETSc error {petsc_code(error)})"
                raise SimulationError(msg) from error
        pairs.sort(key=lambda pair: pair[0])
        residuals = tuple(_residual(a, b, value, x) for value, x in pairs)
        return EigenPairs(
            tuple(value for value, _ in pairs),
            tuple(x for _, x in pairs),
            residuals,
            converged,
        )


@contextmanager
def configured(a: Any, b: Any, request: EigenRequest, count: int) -> Iterator[Any]:
    """Give the ``EPS`` of a request, options applied; it and they go at the end. Collective.

    Raises
    ------
    SimulationError
        If the options are not taken.
    """
    from petsc4py import PETSc
    from slepc4py import SLEPc

    which, types = SLEPc.EPS.Which, SLEPc.EPS.ProblemType
    eps = SLEPc.EPS().create(a.getComm())
    database = PETSc.Options()
    given = [f"{request.prefix}{name}" for name in request.options]
    try:
        for name, value in request.options.items():
            database.setValue(f"{request.prefix}{name}", value)
        eps.setOptionsPrefix(request.prefix)
        eps.setOperators(a, b)
        symmetric = request.problem not in GENERAL
        eps.setProblemType(types.GHEP if symmetric else types.GNHEP)
        eps.setType(SLEPc.EPS.Type.KRYLOVSCHUR)
        eps.setDimensions(count, PETSc.DECIDE, PETSc.DECIDE)
        eps.setTolerances(request.tolerance, request.max_iterations)
        transform = eps.getST()
        if request.problem is EigenProblem.BUCKLING:
            eps.setWhichEigenpairs(which.LARGEST_MAGNITUDE)
            transform.setType(SLEPc.ST.Type.SHIFT)
            transform.setShift(0.0)
        else:
            eps.setTarget(request.target)
            eps.setWhichEigenpairs(which.TARGET_REAL if symmetric else which.TARGET_MAGNITUDE)
            transform.setType(SLEPc.ST.Type.SINVERT)
            transform.setShift(request.target)
        ksp = transform.getKSP()
        ksp.setType(PETSc.KSP.Type.PREONLY)
        pc = ksp.getPC()
        pc.setType(PETSc.PC.Type.LU)
        pc.setFactorSolverType("mumps")
        # kept beyond the eigensolver, they would be Python's to free, which under MPI nobody does
        del transform, ksp, pc
        try:
            eps.setFromOptions()
            set_up_eigensolver(eps)
        except (PETSc.Error, SystemError) as error:
            msg = f"the eigensolver failed (PETSc error {petsc_code(error)})"
            raise SimulationError(msg) from error
        yield eps
    except BaseException as failure:
        free_failed(eps, failure)
        raise
    else:
        eps.destroy()
    finally:
        for name in given:
            database.delValue(name)


def free_failed(solver: Any, failure: BaseException) -> None:
    """Free an ``EPS`` or ``PEP`` after ``failure``, which stays the error that is raised.

    A solve that stops half way may leave the small dense problem of SLEPc (``DS``) with a
    matrix in use, which PETSc then refuses to free (error 58). It happens where the matrix of the
    inner product turns out not to be positive after some vectors, as the stiffness of a body
    without supports, whose zeros have the sign of their round-off. That object, of a few
    hundred numbers a side, is left in memory: freeing it again, as the collector would, gives
    the same error. What else cannot be freed goes as a note to ``failure``. Collective.
    """
    from petsc4py import PETSc

    try:
        small = solver.getDS()
        small.incRef()  # never given back
        solver.destroy()
    except (PETSc.Error, SystemError) as error:
        failure.add_note(f"the eigensolver was not freed either (PETSc error {petsc_code(error)})")


def petsc_code(error: BaseException) -> int | None:
    """PETSc's code of an error raised by a call or, as its cause, inside a callback."""
    return getattr(error, "ierr", None) or getattr(error.__cause__, "ierr", None)


def _pair(eps: Any, a: Any, index: int) -> tuple[float, Any]:
    """Return an eigenvalue of ``eps`` and a new vector with its eigenvector."""
    vector = a.createVecRight()
    value = eps.getEigenpair(index, vector)
    return float(complex(value).real), vector


def _distance(eps: Any) -> Callable[[float], float] | None:
    """How far an eigenvalue is, as ``eps`` ranks them after its options; ``None`` if unknown.

    ``None`` too for a method other than Krylov-Schur (``-eps_type``), which may not
    take a deflation space.
    """
    from slepc4py import SLEPc

    if eps.getType() != SLEPc.EPS.Type.KRYLOVSCHUR:
        return None
    which, target = SLEPc.EPS.Which, float(complex(eps.getTarget()).real)
    ranks: dict[Any, Callable[[float], float]] = {
        which.TARGET_REAL: lambda value: abs(value - target),
        which.TARGET_MAGNITUDE: lambda value: abs(value - target),
        which.LARGEST_MAGNITUDE: lambda value: -abs(value),
        which.SMALLEST_MAGNITUDE: abs,
        which.LARGEST_REAL: lambda value: -value,
        which.SMALLEST_REAL: lambda value: value,
    }
    return ranks.get(eps.getWhichEigenpairs())


def _add_missed(eps: Any, a: Any, pairs: list[tuple[float, Any]]) -> None:
    """Put in ``pairs`` the copies of repeated eigenvalues the solve passed over. Collective.

    Each replaces the farthest pair. A search that finds nothing ends it.
    """
    from petsc4py import PETSc

    distance = _distance(eps)
    if distance is None:
        return
    pairs.sort(key=lambda pair: distance(pair[0]))
    known = [vector for _, vector in pairs]
    eps.setDimensions(1, PETSc.DECIDE, PETSc.DECIDE)
    try:
        for _ in range(len(pairs)):
            eps.setDeflationSpace(known)
            try:
                eps.solve()
            except (PETSc.Error, SystemError) as error:
                if petsc_code(error) == NOTHING_LEFT:
                    return
                raise
            if eps.getConverged() < 1:
                return
            value, vector = _pair(eps, a, 0)
            last = distance(pairs[-1][0])
            if distance(value) >= last - NEARER * abs(last):
                vector.destroy()
                return
            known.append(vector)
            pairs[-1] = (value, vector)
            pairs.sort(key=lambda pair: distance(pair[0]))
    finally:
        kept = [vector for _, vector in pairs]
        for vector in known:  # those replaced
            if not any(vector is other for other in kept):
                vector.destroy()


def _residual(a: Any, b: Any, value: float, x: Any) -> float:
    """Return ``||A x - lambda B x|| / ||lambda B x||`` (``||A x||`` if ``lambda B x`` is 0)."""
    ax = a.createVecLeft()
    bx = b.createVecLeft()
    a.mult(x, ax)
    b.mult(x, bx)
    bx.scale(value)
    scale = float(bx.norm())
    ax.axpy(-1.0, bx)
    residual = float(ax.norm()) / scale if scale > 0 else float(ax.norm())
    ax.destroy()
    bx.destroy()
    return residual


def diagonal_ratio(stiffness: Any, mass: Any) -> float:
    """Largest ``K_ii / M_ii`` over the rows with ``M_ii > 0``, on every process.

    Of the order of the largest eigenvalue of the discrete problem; 0 if ``M``
    has no positive diagonal.
    """
    from mpi4py import MPI

    diagonals = stiffness.getDiagonal(), mass.getDiagonal()
    k, m = (diagonal.array_r for diagonal in diagonals)
    rows = m > 0
    local = float((k[rows] / m[rows]).max(initial=0.0))
    for diagonal in diagonals:
        diagonal.destroy()
    ratio: float = stiffness.getComm().tompi4py().allreduce(local, op=MPI.MAX)
    return ratio


@dataclass
class ModeResult:
    """What an eigenvalue step produced for one physics.

    Attributes
    ----------
    files : list of Path
        Result files (the mode shapes, one instant per mode).
    modes : list of ModeSummary
        The modes, ascending.
    dofs : int
        Degrees of freedom of the field.
    notes : list of str
        Lines for the run summary (fewer modes than requested, axisymmetric or
        in-plane modes only, a note of the output).
    settings : dict
        The eigensolver settings used, for the manifest's ``engine.eigensolver``
        list (ADR 0051, section 5): problem, tolerance, iteration limit,
        options and the number of converged pairs.
    constraint : dict, optional
        The physics' periodic constraints, for the manifest's ``engine.constraints``.
    forms : LinearForms
        The forms of the physics: their space gives its finite elements to the manifest.
    departures : list of PropertyDeparture
        Properties below the least value they may have (ADR 0090). One that reads the solved
        field is not looked at: a mode has no size.
    """

    forms: LinearForms

    files: list[Path] = field(default_factory=list)
    modes: list[ModeSummary] = field(default_factory=list)
    dofs: int = 0
    notes: list[str] = field(default_factory=list)
    settings: dict[str, Any] = field(default_factory=dict)
    constraint: dict[str, Any] | None = None
    departures: list[PropertyDeparture] = field(default_factory=list)


def solve_modes(
    formulation: FenicsxFormulation,
    model: SimulationModel,
    mesh: MeshedGeometry,
    setup: PhysicsSetup,
    step: EigenStep,
    output_dir: Path,
    stem: str,
    where: tuple[str, int],
    now: float = 0.0,
    fields: dict[str, Any] | None = None,
    solver: Any = None,
    state: Any = None,
) -> ModeResult:
    """Solve one physics in an eigenvalue step and write its modes.

    The modes go to ``<stem>`` in the model's formats, one instant per mode
    whose time value is the mode number (1, 2, ...): a frequency would repeat
    for symmetric parts and the readers would drop one of the equal times.
    Each mode is scaled as ``step.normalization`` says, with its sign chosen
    so that its largest value is positive (the same on any number of
    processes, unless the largest positive and negative values are equal).

    Parameters
    ----------
    formulation : FenicsxFormulation
        The physics' formulation; ``stationary`` and ``mass`` are used, and
        ``geometric_stiffness`` (or ``nonlinear``, for the tangent) in a
        buckling step or with ``prestress: previous``.
    model, mesh, setup, step
        The model, the mesh the physics is formulated on, the physics and the step.
    output_dir : Path
        Results folder.
    stem : str
        File name of the modes, without suffix.
    where : tuple of (str, int)
        Study name and step number, for the summaries.
    now : float, optional
        Time at which time-dependent data are evaluated (the end of the
        previous step), in s.
    fields : dict, optional
        Fields of physics solved before, by name (held fixed).
    solver : EigenSolver, optional
        The eigensolver; :class:`SlepcEigenSolver` by default.
    state : Any, optional
        The physics' own solution of the previous step (dolfinx function): the
        reference load of a buckling step, the prestress state with
        ``prestress: previous``.

    Raises
    ------
    SimulationError
        For a physics with non-local terms or a nonlinear stored quantity, with
        nonlinear terms outside a buckling or prestressed step, or whose
        stiffness or tangent is not symmetric in such a step or an eigenfrequency
        one (e.g. a follower pressure); for damped modes of a free body, with periodic
        constraints, a mixed element or around a frequency (but for a Rayleigh damping that
        keeps the undamped modes); a buckling or
        prestressed step of a linear physics without a geometric stiffness,
        without a previous solution, with an antiperiodic constraint, or
        (buckling) of an unsupported body; or if the solver fails.
    """
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import assemble_matrix

    label = str(setup.label)
    if isinstance(step, Buckling) and (refusal := setup.buckling_refusal()):
        raise SimulationError(refusal)  # the validation says it too
    context = FenicsxContext(model, mesh, setup, step)
    context.fields = {k: v for k, v in (fields or {}).items()}
    context.output_dir = output_dir
    context.time.value = now
    forms = formulation.stationary(context, setup)
    probe = fem.Function(forms.space, name=forms.field_name)
    kind = _kind(step)
    buckling = isinstance(step, Buckling)
    prestressed = isinstance(step, Eigenfrequency) and step.prestress is Prestress.PREVIOUS
    about_state = buckling or prestressed
    nonlinear = formulation.nonlinear(context, setup, probe) is not None
    if nonlinear and not about_state:
        later = (
            "solve its modes about the previous step's solution with prestress: previous "
            "(ADR 0051)"
            if isinstance(step, Eigenfrequency)
            else f"{kind} steps linearised around the previous step's solution come later "
            "(ADR 0028, section 5)"
        )
        msg = f"physics {label}: it has nonlinear terms; {later}"
        raise SimulationError(msg)
    if about_state and not nonlinear and getattr(formulation, "geometric_stiffness", None) is None:
        msg = (
            f"physics {label}: {_with_prestress(kind, prestressed)} needs a geometric "
            "stiffness, which its formulation does not offer"
        )
        raise SimulationError(msg)
    for refusal in (
        model.reversed_stress_refusal(label, step),
        model.damped_constraint_refusal(label, step),
    ):
        if refusal:
            raise SimulationError(refusal)  # the validation says it too
    terms_of = getattr(formulation, "nonlocal_terms", None)
    if terms_of is not None and terms_of(context, setup, probe):
        msg = f"physics {label}: non-local terms cannot be solved in a {kind} step yet"
        raise SimulationError(msg)
    storage_of = getattr(formulation, "storage", None)
    if storage_of is not None and storage_of(context, setup, probe) is not None:
        msg = (
            f"physics {label}: its stored quantity is nonlinear in the field (a tabulated "
            f"property); {kind} steps need it constant (ADR 0028, section 5)"
        )
        raise SimulationError(msg)
    # K of a mixed element is indefinite; its product is still positive on what the solver
    # iterates on, K^-1 K_sigma x, as long as K_sigma acts on the primary field only. The
    # change of a tangent also acts on the auxiliary unknowns.
    indefinite = buckling and nonlinear and forms.primary is not None
    if indefinite and step.normalization is Normalization.STIFFNESS:
        msg = (
            f"physics {label}: normalization: stiffness needs a positive phi^T K phi, which a "
            "nonlinear model in a mixed formulation does not give; use max (ADR 0051)"
        )
        raise SimulationError(msg)
    stiffness = unloaded_stiffness = forms.a  # K
    geometric: Any = None  # K_sigma
    following: LoadStiffness | None = None  # of the loads that follow the body (ADR 0081)
    if about_state:
        reference = _reference(
            state,
            forms.space,
            label,
            _with_prestress(kind, prestressed),
            mixed=forms.primary is not None,
        )
        if nonlinear:
            trial = ufl.TrialFunction(forms.space)
            at_state = _tangent(formulation, context, setup, reference, trial)
            unloaded = fem.Function(forms.space, name="unloaded")
            at_zero = _tangent(formulation, context, setup, unloaded, trial)
            unloaded_stiffness = forms.a + at_zero
            if buckling:
                stiffness = unloaded_stiffness
                geometric = at_state - at_zero
            else:
                stiffness = forms.a + at_state
        else:
            hook = formulation.geometric_stiffness  # type: ignore[attr-defined]
            geometric = hook(context, setup, forms.space, reference)
            if geometric is None:
                msg = (
                    f"physics {label}: {_with_prestress(kind, prestressed)} needs a geometric "
                    "stiffness, which its formulation does not offer"
                )
                raise SimulationError(msg)
            loads = getattr(formulation, "load_stiffness", None)
            following = loads(context, setup, forms.space) if loads is not None else None
            if following is not None:
                geometric = geometric + following.form
            if prestressed:
                stiffness = forms.a + geometric
    periodic = periodic_space(model, context, setup, forms, homogeneous=True)  # ADR 0052
    viscous = None
    if isinstance(step, Eigenfrequency):
        viscous = viscous_form(formulation, context, setup, forms.space)
        if viscous is None and prestressed and step.damped and setup.damping is not None:
            a_m, b_k = setup.damping.coefficients
            if b_k:  # not b_K times the K of this step: no mode of it is one of the damped body
                viscous = b_k * unloaded_stiffness
                if a_m:
                    viscous = viscous + a_m * formulation.mass(context, setup, forms.space)
    if viscous is not None:
        refused = _undamped_only(periodic is not None, forms.primary is not None)
        if refused:
            msg = f"physics {label}: damped modes are not solved {refused} yet (ADR 0051)"
            raise SimulationError(msg)

    def assembled(form: Any, diagonal: float) -> Any:
        """Assemble a form; ``diagonal`` on the prescribed rows and those of the targets."""
        if periodic is not None:
            assembly = ConstrainedAssembly(periodic)
            return assembly.assemble_matrix(context.form(form), forms.bcs, diagonal)
        matrix = assemble_matrix(context.form(form), bcs=forms.bcs, diag=diagonal)
        matrix.assemble()
        return matrix

    if following is not None:  # on its own: next to K the skew part would not show
        change = assembled(following.form, 0.0)
        skew = asymmetry(change)
        change.destroy()
        if skew > SYMMETRY_TOLERANCE:
            msg = f"physics {label}: {following.refusal} (relative asymmetry {skew:.2g})"
            raise SimulationError(msg)
    if buckling:
        a = assembled(geometric, 0.0)  # K_sigma
        b = assembled(stiffness, 1.0)  # K
    else:
        a = assembled(stiffness, 1.0)  # K
        m = formulation.mass(context, setup, forms.space)
        b = assembled(m, 0.0)  # M
    carried = False  # by a flow: a non-symmetric problem
    if isinstance(step, Eigenvalue):
        carried = asymmetry(a) > SYMMETRY_TOLERANCE
    else:
        for matrix in (a, b) if buckling else (a,):  # K_sigma and K of a buckling step, else K
            _require_symmetric(matrix, label, kind)
    view = FieldView(forms.space, forms.primary, forms.field_name)
    if view.mixed:  # K and M (or K_sigma) may share a null vector: no shift would help
        try:
            undetermined = fix_free_constant(b if buckling else a, view)
        except SimulationError as error:
            a.destroy()
            b.destroy()
            raise SimulationError(f"physics {label}: {error}") from error
        if undetermined and indefinite:
            a.destroy()
            b.destroy()
            msg = (
                f"physics {label}: a buckling step of a nonlinear model in a mixed formulation "
                "is not solved where the prescribed values enclose the body and leave its "
                "pressure undetermined (not verified; ADR 0051)"
            )
            raise SimulationError(msg)
    result = ModeResult(forms)
    if periodic is not None:
        result.constraint = periodic.entry
        result.notes.extend(periodic.notes)
    variable = setup.interface.variable(forms.field_name)
    quantities_of = getattr(formulation, "mode_quantities", None)
    if viscous is not None:
        from omphys.infrastructure.fenicsx.eigen_quadratic import solve_damped_modes

        assert isinstance(step, Eigenfrequency)
        c = assembled(viscous, 0.0)
        try:
            _require_symmetric(c, label, kind)
            solve_damped_modes(
                result, (a, c, b), view, variable, step, model, output_dir, stem, (*where, label)
            )
        finally:
            for matrix in (a, b, c):
                matrix.destroy()
        return _described(result, context, forms.space, variable, label)
    rayleigh: tuple[float, float] | None = None
    if isinstance(step, Eigenfrequency) and step.damped:
        assert setup.damping is not None  # the model requires it
        rayleigh = setup.damping.coefficients
    elif isinstance(step, Eigenfrequency) and _has_rayleigh(setup):
        result.notes.append(
            f"study {where[0]}, step {where[1]}, physics {label}: its Rayleigh damping is not "
            "used in an eigenfrequency step; the frequencies and modes given are the undamped "
            "ones; damped: true in the step gives the damped ones (ADR 0051)"
        )
    try:
        settings = step.eigensolver
        if buckling:
            ratio, target, problem = 0.0, 0.0, EigenProblem.BUCKLING
            count = BUCKLING_SEARCH * step.modes
        else:
            assert not isinstance(step, Buckling)
            ratio = diagonal_ratio(a, b)
            target = step.target
            if target == 0:
                target = -SHIFT_FRACTION * ratio
            count = step.modes
            problem = EigenProblem.NON_SYMMETRIC if carried else EigenProblem.SYMMETRIC_DEFINITE
        request = EigenRequest(
            count,
            target,
            settings.tolerance,
            f"omphys_{stem}_",
            settings.max_iterations,
            problem,
            settings.option_map,
        )
        try:
            if indefinite:  # K x = lambda (-K_sigma) x, the lambda closest to 0
                a.scale(-1.0)
                request = replace(request, problem=EigenProblem.INDEFINITE)
                pairs = (solver or SlepcEigenSolver()).solve(b, a, request)
            else:
                pairs = (solver or SlepcEigenSolver()).solve(a, b, request)
        except SimulationError as error:
            if not buckling:
                raise
            msg = (
                f"physics {label}: buckling needs a body supported against rigid motion "
                f"(the factorisation of its stiffness failed: {error})"
            )
            raise SimulationError(msg, error.location) from error
        result.settings = {
            "study": where[0],
            "step": where[1],
            "physics": label,
            "problem": request.problem.value,
            "target": target,
            "tolerance": request.tolerance,
            "max_iterations": request.max_iterations,
            "options": dict(request.options),
            "prefix": request.prefix,
            "converged": pairs.converged,
        }
        if rayleigh is not None:
            a_m, b_k = rayleigh
            result.settings["rayleigh"] = {"mass_1/s": a_m, "stiffness_s": b_k}
        if buckling:
            shown_pairs = _real_factors(pairs) if indefinite else pairs
            found = _load_factors(shown_pairs, step.modes)
            if indefinite:
                result.notes.extend(
                    f"study {where[0]}, step {where[1]}, physics {label}: {text}"
                    for text in _factor_notes(pairs, found)
                )
            threshold = 0.0
        else:
            found = list(zip(pairs.values, pairs.vectors, pairs.residuals, strict=True))
            sizes = [math.hypot(*v) for v in _parts(pairs)]
            largest = max(sizes, default=0.0)
            threshold = max(RELATIVE_ZERO * largest, ZERO_FRACTION * ratio)
        shapes = [
            fem.Function(forms.space, name=forms.field_name) for _ in range(2 if carried else 1)
        ]
        rows = view.space.dofmap.index_map.size_local * view.space.dofmap.index_map_bs
        modal = None
        missing = ""  # why a displacement's natural modes have no modal mass
        if isinstance(step, Eigenfrequency) and has_modal_mass(variable):
            if all(
                isinstance(c.transform, Translation) and not c.antiperiodic
                for c in model.constraints_of(label)
            ):
                modal = ModalMasses(context, view, m, b)
            else:
                missing = (
                    "no participation factors nor effective masses with a "
                    "rotated or antiperiodic constraint (a rigid translation does not satisfy it, "
                    "and the mass of the part modelled is not that of the whole body)"
                )
                result.notes.append(f"physics {label}: {missing}")
        with FieldOutput(
            output_dir, stem, view.space, forms.field_name, model.output.formats
        ) as output:

            def shape(vector: Any, into: Any) -> Any:
                """Return the field to write for a vector of the eigenproblem."""
                if periodic is None:
                    vector.copy(into.x.petsc_vec)
                else:
                    whole = fem.Function(periodic.space)
                    owned = vector.getLocalSize()
                    whole.x.array[:owned] = vector.array_r
                    whole.x.scatter_forward()
                    periodic.complete(whole, offset=False)  # the targets, from the source
                    into.x.array[:owned] = whole.x.array[:owned]
                into.x.scatter_forward()
                return view.of(into)

            second: Any = None  # the imaginary part of a complex mode, after its real part
            for number, (value, vector, residual) in enumerate(found, start=1):
                imaginary = pairs.imaginary[number - 1] if carried else None
                size = abs(value) if imaginary is None else math.hypot(value, imaginary)
                if imaginary is not None and imaginary < 0:
                    shown = second
                else:
                    shown = shape(vector, shapes[0])
                    if imaginary:
                        other = found[number][1]
                        second = shape(other, shapes[1])
                        parts = (shown.x.array[:rows], second.x.array[:rows])
                        normalise_pair((vector, other), b, step.normalization, parts)
                        second.x.scatter_forward()
                    else:
                        normalise_mode(vector, b, step.normalization, shown.x.array[:rows])
                    shown.x.scatter_forward()
                output.write(shown, float(number))
                found_of = ()
                if quantities_of is not None and not carried:
                    exact = 0.0 if size < threshold else value
                    found_of = tuple(quantities_of(context, setup, shown, exact))
                off = pairs.errors[number - 1] if carried else math.inf
                root = None
                if rayleigh is not None:
                    root = rayleigh_root(0.0 if size < threshold else value, *rayleigh)
                result.modes.append(
                    ModeSummary(
                        where[0],
                        where[1],
                        label,
                        str(variable.name),
                        kind,
                        number,
                        value,
                        residual,
                        size < threshold,
                        mode_file(output_dir, stem, model.output.formats),
                        None if modal is None else modal.of(vector),
                        missing,
                        imaginary,
                        off if math.isfinite(off) else None,
                        root,
                        root is not None,
                        quantities=found_of,
                        zero_flag=variable.zero_mode,
                    )
                )
        if modal is not None:
            modal.destroy()
        for vector in pairs.vectors:
            vector.destroy()
        result.files.extend(output.files)
        if output.note is not None:
            result.notes.append(output.note)
    finally:
        a.destroy()
        b.destroy()
    unstable = [m.number for m in result.modes if m.flag == "unstable"]
    if unstable:
        result.notes.append(
            f"study {where[0]}, step {where[1]}, physics {label}: mode(s) "
            f"{', '.join(str(n) for n in unstable)} unstable under this prestress (negative "
            "omega^2: beyond a buckling load)"
        )
    sensitive = [m for m in result.modes if m.flag == "sensitive"]
    if sensitive:
        worst = max(
            math.inf if m.error is None else m.error / math.hypot(m.eigenvalue, m.imaginary or 0)
            for m in sensitive
        )
        spread = f"{100 * worst:.1g} %" if worst < 1 else "100 % or more"
        result.notes.append(
            f"study {where[0]}, step {where[1]}, physics {label}: mode(s) "
            f"{', '.join(str(m.number) for m in sensitive)} sensitive: rounding and the solver's "
            f"tolerance may move the eigenvalues by up to {spread}, whatever the mesh, because "
            "the velocity carries the field much farther than it diffuses (ADR 0051)"
        )
    wanted = step.modes
    got = sum(1 for m in result.modes if m.eigenvalue > 0) if buckling else pairs.converged
    if got < wanted:
        what = "positive load factors found" if buckling else "modes converged"
        result.notes.append(
            f"study {where[0]}, step {where[1]}, physics {label}: {got} of {wanted} {what}"
        )
    return _described(result, context, forms.space, variable, label)


def _undamped_only(periodic: bool, mixed: bool) -> str:
    """Say what of a step damped modes do not take; empty if nothing. The validation too."""
    if periodic:
        return "with periodic constraints"
    return "in a mixed formulation" if mixed else ""


def _has_rayleigh(setup: PhysicsSetup) -> bool:
    """Whether a Rayleigh coefficient of the physics is not zero."""
    return setup.damping is not None and any(setup.damping.coefficients)


def rayleigh_root(square: float, mass: float, stiffness: float) -> complex:
    """``lambda`` of an undamped mode ``omega^2 = square`` damped by ``C = a_M M + b_K K``.

    The shape stays, and ``lambda^2 + (a_M + b_K omega^2) lambda + omega^2 = 0`` (ADR 0051): the
    root with ``Im lambda > 0``, or the larger of two real ones, the one that decays last.
    """
    half = (mass + stiffness * square) / 2
    inside = half**2 - square
    if inside < 0:
        return complex(-half, math.sqrt(-inside))
    faster = -(half + math.sqrt(inside))
    return complex(square / faster) if square and faster else 0j


def _described(
    result: ModeResult, context: FenicsxContext, function_space: Any, variable: Any, label: str
) -> ModeResult:
    """Return the result with the unknowns of the field and the notes on its modes.

    Those of the physics, left in the context while its forms were built or its modes read,
    each once, and what the space says.
    """
    for note in context.notes:
        if note not in result.notes:
            result.notes.append(note)
    signs = PropertySigns(context, str(variable.name))
    signs.observe()
    result.departures.extend(signs.departures())
    space = context.model.geometry.space
    if space is Space.AXISYMMETRIC:
        result.notes.append(
            f"physics {label}: the modes of a 2d_axisymmetric model are axisymmetric "
            "(circumferential wave number 0)"
        )
    elif space is Space.PLANE and variable.rank is FieldRank.VECTOR:
        result.notes.append(f"physics {label}: a plane 2d model has in-plane modes only")
    index_map = function_space.dofmap.index_map
    result.dofs = index_map.size_global * function_space.dofmap.index_map_bs
    return result


def _kind(step: EigenStep) -> str:
    """Name of an eigenvalue step's type, as in the model file."""
    if isinstance(step, Buckling):
        return "buckling"
    return "eigenfrequency" if isinstance(step, Eigenfrequency) else "eigenvalue"


def _with_prestress(kind: str, prestressed: bool) -> str:
    """Return the step's type for a message, with ``prestress: previous`` if it has it."""
    return f"{kind} with prestress: previous" if prestressed else kind


def _reference(state: Any, space: Any, label: str, what: str, *, mixed: bool) -> Any:
    """Return the previous step's solution on the step's space (ADR 0051, section 2).

    Raises
    ------
    SimulationError
        If there is no previous solution (the model refuses it too).
    """
    from dolfinx import fem

    if state is None:
        msg = (
            f"physics {label}: {what} needs the reference load, the solution of an earlier "
            "step of the study"
        )
        raise SimulationError(msg)
    reference = fem.Function(space, name="reference")
    if mixed:  # dolfinx interpolates a mixed function part by part
        for part in range(space.num_sub_spaces):
            reference.sub(part).interpolate(state.sub(part))
        reference.x.scatter_forward()
    else:
        reference.interpolate(state)
    return reference


def _tangent(
    formulation: FenicsxFormulation,
    context: FenicsxContext,
    setup: PhysicsSetup,
    at: Any,
    trial: Any,
) -> Any:
    """``dN/du`` of the formulation's nonlinear terms at the function ``at`` (bilinear)."""
    import ufl

    terms = formulation.nonlinear(context, setup, at)
    assert terms is not None  # the caller checked
    return ufl.derivative(terms.form, at, trial)


def _parts(pairs: EigenPairs) -> list[tuple[float, float]]:
    """Real and imaginary parts of the eigenvalues."""
    return list(zip(pairs.values, pairs.imaginary or (0.0,) * len(pairs.values), strict=True))


def asymmetry(matrix: Any) -> float:
    """Return ``||A - A^T||_F / ||A||_F`` (0 for a zero matrix). Collective."""
    from petsc4py import PETSc

    size = float(matrix.norm(PETSc.NormType.FROBENIUS))
    transposed = matrix.transpose(PETSc.Mat())
    transposed.axpy(-1.0, matrix, PETSc.Mat.Structure.DIFFERENT_NONZERO_PATTERN)
    skew = float(transposed.norm(PETSc.NormType.FROBENIUS))
    transposed.destroy()
    return skew / size if skew > 0 else 0.0


def _require_symmetric(matrix: Any, label: str, kind: str) -> None:
    """Refuse a non-symmetric matrix (follower loads, convection): ``GHEP`` needs symmetry.

    Raises
    ------
    SimulationError
        If ``||A - A^T||_F > SYMMETRY_TOLERANCE ||A||_F``.
    """
    skew = asymmetry(matrix)
    if skew > SYMMETRY_TOLERANCE:
        msg = (
            f"physics {label}: its tangent is not symmetric (relative {skew:.2g}; "
            "follower loads such as a pressure on the deformed surface, or transport by a "
            f"velocity); {kind} steps need a symmetric one"
        )
        raise SimulationError(msg)


def _real_factors(pairs: EigenPairs) -> EigenPairs:
    """Return the real pairs of ``K x = lambda (-K_sigma) x`` as those of ``mu = -1 / lambda``."""
    kept = [i for i, (_, imaginary) in enumerate(_parts(pairs)) if imaginary == 0]
    return replace(
        pairs,
        values=tuple(-1.0 / pairs.values[i] for i in kept),
        vectors=tuple(pairs.vectors[i] for i in kept),
        residuals=tuple(pairs.residuals[i] for i in kept),
    )


def _factor_notes(pairs: EigenPairs, found: list[tuple[float, Any, float]]) -> list[str]:
    """Return the notes of an indefinite problem: nearer complex pairs, factors in doubt."""
    notes = []
    farthest = max((abs(factor) for factor, _, _ in found), default=math.inf)
    lost = [v for v in _parts(pairs) if v[1] > 0 and math.hypot(*v) < farthest]
    if lost:
        first = min(lost, key=lambda v: math.hypot(*v))
        notes.append(
            f"{len(lost)} complex pair(s) of load factors left out, the nearest "
            f"{first[0]:.4g} +- {first[1]:.4g} i: no load of the linearised path gives them; "
            "take a reference load closer to the critical one (ADR 0051)"
        )
    errors = {id(vector): e for vector, e in zip(pairs.vectors, pairs.errors, strict=True)}
    doubtful = [f for f, vector, _ in found if not errors[id(vector)] <= SENSITIVE * abs(f)]
    if doubtful:
        notes.append(
            "rounding and the solver's tolerance may move the load factor(s) "
            f"{', '.join(f'{f:.4g}' for f in doubtful)} by more than {SENSITIVE:g} of their size "
            "(ADR 0051)"
        )
    return notes


def _load_factors(pairs: EigenPairs, modes: int) -> list[tuple[float, Any, float]]:
    """Load factors ``lambda = -1/mu`` of a buckling solve, as ADR 0051 section 3 orders them.

    The ``modes`` smallest positive factors, ascending, then the negative ones
    (buckling under the reversed load) whose magnitude does not exceed the
    largest positive one reported, by magnitude (all of them, up to ``modes``,
    when there is no positive factor). ``mu = 0`` (constrained rows, a stress-free
    direction) is skipped. The residual of ``K_sigma x = mu K x`` relative to
    ``||mu K x||`` equals that of ``K x = -lambda K_sigma x`` relative to ``||K x||``.
    """
    largest = max((abs(mu) for mu in pairs.values), default=0.0)
    factors = [
        (-1.0 / mu, x, residual)
        for mu, x, residual in zip(pairs.values, pairs.vectors, pairs.residuals, strict=True)
        if abs(mu) > RELATIVE_ZERO * largest
    ]
    positive = sorted((f for f in factors if f[0] > 0), key=lambda f: f[0])[:modes]
    reversed_ = sorted((f for f in factors if f[0] < 0), key=lambda f: -f[0])
    if positive:
        bound = positive[-1][0]
        reversed_ = [f for f in reversed_ if -f[0] <= bound]
    return positive + reversed_[:modes]


def normalise_mode(
    vector: Any, matrix: Any, normalization: Normalization, shown: Any = None
) -> None:
    """Scale a mode: ``phi^T B phi = 1`` or largest value 1; largest value positive.

    ``matrix`` is ``B`` of the problem: the mass ``M`` (``normalization`` mass)
    or the stiffness ``K`` of a buckling step (``normalization`` stiffness).
    ``shown`` is the array of the owned values of the mode as it is written, whose
    largest value counts; it is scaled alike. By default the values of ``vector``;
    they differ with periodic constraints (the target values are zero in ``vector``)
    and for a mixed element (``vector`` holds the auxiliary unknowns too, in another unit).
    """
    from mpi4py import MPI

    def scale(factor: float) -> None:
        vector.scale(factor)
        if shown is not None:
            shown[:] *= factor

    comm = vector.getComm().tompi4py()
    if normalization in (Normalization.MASS, Normalization.STIFFNESS):
        product = matrix.createVecLeft()
        matrix.mult(vector, product)
        size = math.sqrt(max(float(vector.dot(product)), 0.0))
        product.destroy()
    else:
        values = vector.array_r if shown is None else shown
        size = comm.allreduce(float(abs(values).max(initial=0.0)), op=MPI.MAX)
    if size > 0:
        scale(1 / size)
    values = vector.array_r if shown is None else shown
    high = comm.allreduce(float(values.max(initial=-math.inf)), op=MPI.MAX)
    low = comm.allreduce(float(values.min(initial=math.inf)), op=MPI.MIN)
    if -low > high:
        scale(-1.0)


def normalise_pair(
    vectors: tuple[Any, Any], matrix: Any, normalization: Normalization, shown: tuple[Any, Any]
) -> None:
    """Scale a complex mode ``a + i b`` and choose its phase, in place (ADR 0051).

    ``a^T B a + b^T B b = 1``, or the largest ``|a + i b|`` is 1; where that largest value is,
    the mode is real and positive. ``vectors`` are ``a`` and ``b``, and ``shown`` the
    arrays of the owned values of what is written, as in :func:`normalise_mode`.
    """
    import numpy as np

    first, second = vectors
    comm = first.getComm().tompi4py()
    values = shown[0] + 1j * shown[1]
    peak = complex(values[int(np.abs(values).argmax())]) if values.size else 0j
    peak = max(comm.allgather(peak), key=abs)
    if peak == 0:
        return
    if normalization is Normalization.MASS:
        product = matrix.createVecLeft()
        square = 0.0
        for vector in vectors:
            matrix.mult(vector, product)
            square += float(vector.dot(product))
        product.destroy()
        size = math.sqrt(max(square, 0.0))
    else:
        size = abs(peak)
    turn = peak.conjugate() / abs(peak) / size if size > 0 else 1.0 + 0j
    before = first.copy()
    first.scale(turn.real)
    first.axpy(-turn.imag, second)
    second.scale(turn.real)
    second.axpy(turn.imag, before)
    before.destroy()
    values = turn * values
    shown[0][:], shown[1][:] = values.real, values.imag


MASS_UNITS = {
    Space.LINE: "kg/m^2",
    Space.PLANE: "kg/m",
    Space.AXISYMMETRIC: "kg",
    Space.SOLID: "kg",
}
"""Unit of the integral of a density over the mesh (``2 pi r`` in the axisymmetric measure)."""


def has_modal_mass(variable: FieldVariable) -> bool:
    """Whether the modes of a field have participation factors and effective masses.

    A vector field of time order 2 in a unit of length: its ``mass`` form is an
    inertia, and a unit vector is a rigid translation.
    """
    return (
        variable.rank is FieldRank.VECTOR
        and variable.time_order == 2
        and Quantity.of(1, variable.unit).has_dimension_of("m")
    )


class ModalMasses:
    """Participation factors and effective masses of the modes of one step.

    Holds ``M r_d`` for each rigid translation ``r_d`` along a coordinate of the
    model (only ``z`` on axisymmetric models: a uniform radial displacement is not
    a rigid motion), so that a mode costs one product with ``M`` and a few dot
    products.

    Parameters
    ----------
    context : FenicsxContext
        The physics' context.
    view : FieldView
        The displacement (a vector) in the space of the unknowns.
    form : Any
        The mass form ``m(u, v)`` in UFL.
    matrix : Any
        ``M`` as the eigenproblem has it, 0 on the rows and columns of the
        constrained degrees of freedom.
    """

    def __init__(self, context: FenicsxContext, view: FieldView, form: Any, matrix: Any) -> None:
        """Build ``M r_d``, the free mass of each direction and the total mass."""
        import ufl
        from dolfinx import fem
        from mpi4py import MPI

        spatial = context.model.geometry.space
        self.matrix = matrix
        self.unit = MASS_UNITS[spatial]
        self.directions: list[str] = []
        self.products: list[Any] = []
        self.free: list[float] = []
        rigid = fem.Function(view.parent, name="rigid")
        field = fem.Function(view.space, name="translation")
        # not rigid.x.petsc_vec: the form below keeps rigid until Python's cyclic collector
        # runs, at a different moment on each process, and PETSc objects must go together
        translation = matrix.createVecRight()
        for index, name in enumerate(spatial.coordinates):
            if spatial is Space.AXISYMMETRIC and name == "r":
                continue

            def unit(x: Any, component: int = index) -> Any:
                import numpy as np

                values = np.zeros((len(spatial.coordinates), x.shape[1]))
                values[component] = 1.0
                return values

            field.interpolate(unit)
            field.x.scatter_forward()
            view.put(field, rigid)
            translation.array[:] = rigid.x.array[: translation.getLocalSize()]
            product = matrix.createVecLeft()
            matrix.mult(translation, product)
            self.directions.append(name)
            self.products.append(product)
            self.free.append(float(translation.dot(product)))
        translation.destroy()
        # rigid holds the last translation; a scalar density gives the same mass along any
        mass = context.form(ufl.action(ufl.action(form, rigid), rigid))
        local = fem.assemble_scalar(mass)
        self.total = float(view.space.mesh.comm.allreduce(local, op=MPI.SUM))

    def of(self, vector: Any) -> ModalMass:
        """Return the modal mass of a mode, whatever its scale (the sign is kept)."""
        product = self.matrix.createVecLeft()
        self.matrix.mult(vector, product)
        size = math.sqrt(max(float(vector.dot(product)), 0.0))
        product.destroy()
        factors = tuple(
            float(vector.dot(column)) / size if size > 0 else 0.0 for column in self.products
        )
        return ModalMass(
            tuple(self.directions),
            factors,
            tuple(factor**2 for factor in factors),
            tuple(self.free),
            self.total,
            self.unit,
        )

    def destroy(self) -> None:
        """Free the PETSc vectors."""
        for product in self.products:
            product.destroy()
        self.products.clear()
