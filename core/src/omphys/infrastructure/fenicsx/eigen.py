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

For a second-order field (``eigenfrequency``) ``lambda = omega^2`` and the natural
frequency is ``omega / (2 pi)``; for a first-order field (``eigenvalue``) ``lambda``
is a decay rate in 1/s. ``slepc4py``, ``petsc4py`` and dolfinx are imported inside
the functions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from omphys.application.ports.eigen import EigenPairs, EigenProblem, EigenRequest
from omphys.application.ports.simulation import MeshedGeometry, ModeSummary, SimulationError
from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.domain.physics import FieldRank, PhysicsSetup
from omphys.domain.study import Eigenfrequency, EigenStep, Normalization
from omphys.domain.study.settings import DEFAULT_EIGEN_TOLERANCE
from omphys.infrastructure.fenicsx.context import FenicsxContext, FenicsxFormulation
from omphys.infrastructure.fenicsx.output import FieldOutput, mode_file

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


class SlepcEigenSolver:
    """SLEPc adapter of the ``EigenSolver`` port: shift-and-invert Krylov-Schur, MUMPS LU.

    The problem is ``GHEP`` (``A`` symmetric, ``B`` symmetric positive
    semi-definite). The request's options are set under its prefix before
    ``setFromOptions`` and removed after the solve; the command line can still
    override any of them (``-<prefix>eps_...``).
    """

    def solve(self, a: Any, b: Any, request: EigenRequest) -> EigenPairs:
        """Find the ``request.count`` eigenpairs closest to ``request.target``.

        Raises
        ------
        SimulationError
            If SLEPc is not installed or the solve fails.
        """
        try:
            from petsc4py import PETSc
            from slepc4py import SLEPc
        except ImportError as error:  # pragma: no cover - SLEPc ships with dolfinx
            msg = f"eigenvalue steps need slepc4py ({error}); see environment.yml"
            raise SimulationError(msg) from error

        eps = SLEPc.EPS().create(a.getComm())
        database = PETSc.Options()
        given = [f"{request.prefix}{name}" for name in request.options]
        try:
            for name, value in request.options.items():
                database.setValue(f"{request.prefix}{name}", value)
            eps.setOptionsPrefix(request.prefix)
            eps.setOperators(a, b)
            eps.setProblemType(SLEPc.EPS.ProblemType.GHEP)
            eps.setType(SLEPc.EPS.Type.KRYLOVSCHUR)
            eps.setDimensions(request.count, PETSc.DECIDE, PETSc.DECIDE)
            eps.setTolerances(request.tolerance, request.max_iterations)
            eps.setTarget(request.target)
            eps.setWhichEigenpairs(SLEPc.EPS.Which.TARGET_REAL)
            transform = eps.getST()
            transform.setType(SLEPc.ST.Type.SINVERT)
            transform.setShift(request.target)
            ksp = transform.getKSP()
            ksp.setType(PETSc.KSP.Type.PREONLY)
            pc = ksp.getPC()
            pc.setType(PETSc.PC.Type.LU)
            pc.setFactorSolverType("mumps")
            try:
                eps.setFromOptions()
                eps.solve()
            except PETSc.Error as error:
                msg = f"the eigensolver failed (PETSc error {error.ierr})"
                raise SimulationError(msg) from error
            converged = int(eps.getConverged())
            pairs: list[tuple[float, Any]] = []
            for index in range(min(converged, request.count)):
                vector = a.createVecRight()
                value = eps.getEigenpair(index, vector)
                pairs.append((float(complex(value).real), vector))
        finally:
            eps.destroy()
            for name in given:
                database.delValue(name)
        pairs.sort(key=lambda pair: pair[0])
        residuals = tuple(_residual(a, b, value, x) for value, x in pairs)
        return EigenPairs(
            tuple(value for value, _ in pairs),
            tuple(x for _, x in pairs),
            residuals,
            converged,
        )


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

    k = stiffness.getDiagonal().array_r
    m = mass.getDiagonal().array_r
    rows = m > 0
    local = float((k[rows] / m[rows]).max(initial=0.0))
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
    """

    files: list[Path] = field(default_factory=list)
    modes: list[ModeSummary] = field(default_factory=list)
    dofs: int = 0
    notes: list[str] = field(default_factory=list)
    settings: dict[str, Any] = field(default_factory=dict)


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
        The physics' formulation; ``stationary`` and ``mass`` are used.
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

    Raises
    ------
    SimulationError
        For a physics with nonlinear or non-local terms or a nonlinear stored
        quantity (their linearisation is not offered yet), or if the solver fails.
    """
    from dolfinx import fem
    from dolfinx.fem.petsc import assemble_matrix

    label = str(setup.label)
    context = FenicsxContext(model, mesh, setup, step)
    context.fields = {k: v for k, v in (fields or {}).items()}
    context.output_dir = output_dir
    context.time.value = now
    forms = formulation.stationary(context, setup)
    probe = fem.Function(forms.space, name=forms.field_name)
    kind = "eigenfrequency" if isinstance(step, Eigenfrequency) else "eigenvalue"
    if formulation.nonlinear(context, setup, probe) is not None:
        msg = (
            f"physics {label}: it has nonlinear terms; {kind} steps linearised around the "
            "previous step's solution come later (ADR 0028, section 5)"
        )
        raise SimulationError(msg)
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
    m = formulation.mass(context, setup, forms.space)
    stiffness = assemble_matrix(context.form(forms.a), bcs=forms.bcs, diag=1.0)
    stiffness.assemble()
    mass = assemble_matrix(context.form(m), bcs=forms.bcs, diag=0.0)
    mass.assemble()
    result = ModeResult()
    try:
        ratio = diagonal_ratio(stiffness, mass)
        target = step.target
        if target == 0:
            target = -SHIFT_FRACTION * ratio
        settings = step.eigensolver
        request = EigenRequest(
            step.modes,
            target,
            settings.tolerance,
            f"omphys_{stem}_",
            settings.max_iterations,
            EigenProblem.SYMMETRIC_DEFINITE,
            settings.option_map,
        )
        pairs = (solver or SlepcEigenSolver()).solve(stiffness, mass, request)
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
        largest = max((abs(v) for v in pairs.values), default=0.0)
        threshold = max(RELATIVE_ZERO * largest, ZERO_FRACTION * ratio)
        variable = setup.interface.variable(forms.field_name)
        mode = fem.Function(forms.space, name=forms.field_name)
        with FieldOutput(
            output_dir, stem, forms.space, forms.field_name, model.output.formats
        ) as output:
            for number, (value, vector, residual) in enumerate(
                zip(pairs.values, pairs.vectors, pairs.residuals, strict=True), start=1
            ):
                normalise_mode(vector, mass, step.normalization)
                vector.copy(mode.x.petsc_vec)
                mode.x.scatter_forward()
                output.write(mode, float(number))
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
                        abs(value) < threshold,
                        mode_file(output_dir, stem, model.output.formats),
                    )
                )
                vector.destroy()
        result.files.extend(output.files)
        if output.note is not None:
            result.notes.append(output.note)
    finally:
        stiffness.destroy()
        mass.destroy()
    if pairs.converged < step.modes:
        result.notes.append(
            f"study {where[0]}, step {where[1]}, physics {label}: {pairs.converged} of "
            f"{step.modes} modes converged"
        )
    space = model.geometry.space
    if space is Space.AXISYMMETRIC:
        result.notes.append(
            f"physics {label}: the modes of a 2d_axisymmetric model are axisymmetric "
            "(circumferential wave number 0)"
        )
    elif space is Space.PLANE and variable.rank is FieldRank.VECTOR:
        result.notes.append(f"physics {label}: a plane 2d model has in-plane modes only")
    index_map = forms.space.dofmap.index_map
    result.dofs = index_map.size_global * forms.space.dofmap.index_map_bs
    return result


def normalise_mode(vector: Any, mass: Any, normalization: Normalization) -> None:
    """Scale a mode: ``phi^T M phi = 1`` or largest value 1; largest value positive."""
    from mpi4py import MPI

    comm = vector.getComm().tompi4py()
    if normalization is Normalization.MASS:
        product = mass.createVecLeft()
        mass.mult(vector, product)
        size = math.sqrt(max(float(vector.dot(product)), 0.0))
        product.destroy()
    else:
        size = float(vector.norm(_infinity()))
    if size > 0:
        vector.scale(1 / size)
    local = vector.array_r
    high = comm.allreduce(float(local.max(initial=-math.inf)), op=MPI.MAX)
    low = comm.allreduce(float(local.min(initial=math.inf)), op=MPI.MIN)
    if -low > high:
        vector.scale(-1.0)


def _infinity() -> Any:
    """PETSc's maximum norm type."""
    from petsc4py import PETSc

    return PETSc.NormType.NORM_INFINITY
