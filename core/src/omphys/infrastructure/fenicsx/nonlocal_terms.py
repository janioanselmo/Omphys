r"""Non-local residual terms in Newton's method (ADR 0022, §3).

A formulation with :class:`~omphys.infrastructure.fenicsx.context.NonlocalTerm` items
writes them in its ``nonlinear`` forms through coefficients (dolfinx constants or
functions) that ``update(u)`` computes from the whole field. Three ways to solve:

- **Exact residual, exact Jacobian** (option C, the default when every term
  gives its ``jacobian``): :func:`install_update` wraps the residual callback of
  a dolfinx ``NonlinearProblem`` so that SNES updates the coefficients from its
  current iterate before every residual evaluation (line search and
  convergence test included), and :func:`install_jacobian` makes the SNES
  operator :math:`J = J_\mathrm{local} + \sum \ell_i K_{ij} r_j^\mathsf{T}`
  (a :class:`~omphys.infrastructure.fenicsx.context.LowRankJacobian` per term)
  without forming it: a PETSc ``python`` matrix applies the assembled local
  Jacobian and the low-rank correction, and the local Jacobian is the matrix
  the preconditioner is built from. A rank-:math:`p` correction of an exactly
  inverted matrix leaves at most :math:`p + 1` distinct eigenvalues, so GMRES
  preconditioned by the LU factorisation of :math:`J_\mathrm{local}` (the
  direct solver) solves each Newton step in at most :math:`p + 1` iterations:
  :func:`exact_jacobian_options` turns ``preonly`` (and ``cg``, since :math:`J`
  is not symmetric) into ``gmres``, with a relative tolerance of
  :data:`DIRECT_KSP_RTOL` for the direct solver. Newton's method then converges
  quadratically. A :class:`~omphys.infrastructure.fenicsx.context.FactoredJacobian`
  (rank growing with the mesh, ADR 0022 PR 5) gives sparse matrices :math:`L`, :math:`R`
  and a map :math:`C` applied without forming it: the correction is
  :math:`L C R^\mathsf{T}`. Dense assembly of the coupling into the sparse matrix was not
  chosen: it would couple every degree of freedom of each radiating boundary
  with every other one (fill-in of :math:`O(n_\Gamma^2)`).
- **Exact residual, local Jacobian** (option B, for a term without
  ``jacobian``): the residual as above; the Jacobian is UFL's derivative with
  the coefficients held fixed, which makes Newton's method a quasi-Newton
  method (linear convergence).
- **Lagged** (option A, a fallback): :func:`solve_lagged` keeps the coefficients
  fixed during each Newton solve and repeats update and solve until they change
  by less than the study's relative tolerance (a fixed-point iteration).

Neither knows what the coefficients mean: the physics does (ADR 0022 keeps the
radiosity balance in the heat module). dolfinx and petsc4py are imported
lazily.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx.context import FactoredJacobian, LowRankJacobian, NonlocalTerm

DIRECT_KSP_RTOL = 1.0e-12
"""Relative tolerance of GMRES in a Newton step with the exact Jacobian and the direct
solver (the local Jacobian factorised as preconditioner): tight, so that the step is
the exact Newton step and the convergence quadratic."""


def combined_update(terms: Sequence[NonlocalTerm]) -> Callable[[Any], None]:
    """Return ``update(u)`` calling every term's update, in order."""

    def update(u: Any) -> None:
        for term in terms:
            term.update(u)

    return update


def install_update(
    problem: Any, u: Any, update: Callable[[Any], None], constraint: Any = None
) -> None:
    """Make SNES call ``update(u)`` at its iterate before every residual evaluation.

    Parameters
    ----------
    problem : dolfinx.fem.petsc.NonlinearProblem
        The problem whose SNES residual callback is wrapped.
    u : Any
        The function (or list of block functions) the forms are written on; it
        receives the iterate before ``update`` runs.
    update : callable
        The coefficients' update.
    constraint : Any, optional
        The :class:`~omphys.infrastructure.fenicsx.constraints.PeriodicSpace` of ``u``: its
        dependent values are set from the others before ``update`` (the problem's own
        evaluation then sets ``u`` again as it needs it).
    """
    from dolfinx.fem.petsc import assign
    from petsc4py import PETSc

    snes = problem.solver
    vector, callback = snes.getFunction()
    function, args, kargs = callback

    def residual(solver: Any, x: Any, b: Any, *extra: Any, **named: Any) -> None:
        x.ghostUpdate(addv=PETSc.InsertMode.INSERT, mode=PETSc.ScatterMode.FORWARD)
        assign(x, u)
        if constraint is not None:
            constraint.complete(u)
        update(u)
        function(solver, x, b, *extra, **named)

    snes.setFunction(residual, vector, args=args, kargs=kargs)


def scaled(
    jacobian: Callable[[], LowRankJacobian | FactoredJacobian], factor: Callable[[], float]
) -> Callable[[], LowRankJacobian | FactoredJacobian]:
    """Return ``jacobian`` times ``factor()`` (read at each call), e.g. θ in a θ-scheme step.

    The θ scheme weights the new time level's terms by θ, so their derivative is
    θ times the term's own.
    """

    def weighted() -> LowRankJacobian | FactoredJacobian:
        import numpy as np

        d = jacobian()
        w = float(factor())
        if isinstance(d, FactoredJacobian):
            coupling = d.coupling
            return FactoredJacobian(d.left, lambda y, t: w * coupling(y, t), d.right)
        return LowRankJacobian(d.left, w * np.asarray(d.coupling, dtype=float), d.right)

    return weighted


def exact_jacobian_options(options: Mapping[str, Any]) -> dict[str, Any]:
    """Return the SNES options for the exact Jacobian of non-local terms (module docstring).

    The operator is not symmetric and only its preconditioner matrix is
    assembled: ``preonly`` (the direct solver, LU of the local Jacobian)
    becomes GMRES with :data:`DIRECT_KSP_RTOL`, ``cg`` becomes GMRES with the
    same preconditioner and tolerances; other Krylov methods are kept.
    """
    settings = dict(options)
    kind = settings.get("ksp_type")
    if kind == "preonly":
        settings["ksp_type"] = "gmres"
        settings["ksp_rtol"] = DIRECT_KSP_RTOL
    elif kind == "cg":
        settings["ksp_type"] = "gmres"
    return settings


class _Factored:
    """Assembled factors of a :class:`FactoredJacobian` and the work vectors to apply it."""

    def __init__(self, left: Any, coupling: Any, right: Any) -> None:
        self.left = left
        self.coupling = coupling
        self.right = right
        self.column = right.createVecRight()  # in W
        self.image = right.createVecRight()
        self.row = left.createVecLeft()  # in the field's space

    def destroy(self) -> None:
        for item in (self.left, self.right, self.column, self.image, self.row):
            item.destroy()

    def add(self, x: Any, y: Any, free: Any, transpose: bool) -> None:
        """``y += L C R^T x`` (or ``R C^T L^T x``), leaving out the fixed rows and columns."""
        import numpy as np

        first, last = (self.left, self.right) if transpose else (self.right, self.left)
        masked = x.copy()
        masked.getArray()[:] *= free
        first.multTranspose(masked, self.column)
        values = np.asarray(self.coupling(self.column.getArray(readonly=True), transpose))
        self.image.getArray()[:] = values
        last.mult(self.image, self.row)
        self.row.getArray()[:] *= free
        y.axpy(1.0, self.row)
        masked.destroy()


class _LowRankOperator:
    """Context of the PETSc ``python`` matrix ``J_local + sum_i l_i (K r^T)_i`` (option C)."""

    def __init__(self, local: Any) -> None:
        self.local = local
        self.blocks: list[tuple[list[Any], Any, list[Any]]] = []
        self.factored: list[_Factored] = []
        self.free_mask: Any = None

    def refresh(
        self, derivatives: Sequence[LowRankJacobian | FactoredJacobian], bcs: Sequence[Any]
    ) -> None:
        """Assemble the vectors (or matrices) of every derivative at the current field."""
        import numpy as np
        from dolfinx.fem.petsc import assemble_matrix, assemble_vector, set_bc
        from petsc4py import PETSc

        def vector(form: Any) -> Any:
            if isinstance(form, np.ndarray):  # its values
                b = self.local.createVecRight()
                b.setArray(form)
                return b
            b = assemble_vector(form)
            b.ghostUpdate(addv=PETSc.InsertMode.ADD, mode=PETSc.ScatterMode.REVERSE)
            set_bc(b, bcs, alpha=0.0)  # no coupling through rows or columns of fixed values
            return b

        def matrix(form: Any) -> Any:
            a = assemble_matrix(form)
            a.assemble()
            return a

        self.free()
        for d in derivatives:
            if isinstance(d, FactoredJacobian):
                if self.free_mask is None:
                    ones = self.local.createVecLeft()
                    ones.set(1.0)
                    set_bc(ones, bcs, alpha=0.0)
                    self.free_mask = np.array(ones.getArray(readonly=True), copy=True)
                    ones.destroy()
                self.factored.append(_Factored(matrix(d.left), d.coupling, matrix(d.right)))
                continue
            coupling = np.asarray(d.coupling, dtype=float)
            self.blocks.append(
                ([vector(f) for f in d.left], coupling, [vector(f) for f in d.right])
            )

    def free(self) -> None:
        """Free the vectors now (the same point on every process; see ``_PseudoTransient``)."""
        for left, _, right in self.blocks:
            for v in (*left, *right):
                v.destroy()
        self.blocks = []
        for f in self.factored:
            f.destroy()
        self.factored = []

    def destroy(self, mat: Any) -> None:
        """Free the vectors when PETSc destroys the matrix."""
        del mat
        self.free()

    def mult(self, mat: Any, x: Any, y: Any) -> None:
        """``y = J x``."""
        import numpy as np

        del mat
        self.local.mult(x, y)
        for left, coupling, right in self.blocks:
            y.maxpy(coupling @ np.array([r.dot(x) for r in right]), left)
        for f in self.factored:
            f.add(x, y, self.free_mask, transpose=False)

    def multTranspose(self, mat: Any, x: Any, y: Any) -> None:  # noqa: N802 - PETSc's name
        """``y = J^T x``."""
        import numpy as np

        del mat
        self.local.multTranspose(x, y)
        for left, coupling, right in self.blocks:
            y.maxpy(coupling.T @ np.array([v.dot(x) for v in left]), right)
        for f in self.factored:
            f.add(x, y, self.free_mask, transpose=True)


def install_jacobian(
    problem: Any,
    jacobians: Sequence[Callable[[], LowRankJacobian | FactoredJacobian]],
    bcs: Sequence[Any],
) -> None:
    """Make the SNES operator of ``problem`` the exact Jacobian of its non-local terms.

    The local Jacobian is still assembled by dolfinx, into ``problem.A``, which
    stays the matrix the preconditioner is built from; the operator is a PETSc
    ``python`` matrix that adds the low-rank derivative of each term (see the
    module docstring). The SNES options must suit a non-symmetric operator
    (:func:`exact_jacobian_options`).

    Parameters
    ----------
    problem : dolfinx.fem.petsc.NonlinearProblem
        A problem of a single field, or a block one with derivatives given as arrays.
    jacobians : sequence of callable
        The terms' ``jacobian``, called after the local Jacobian is assembled
        at the iterate (which the problem's function then holds).
    bcs : sequence
        The problem's Dirichlet conditions: the correction leaves out their rows
        and columns, as the local Jacobian does.
    """
    from petsc4py import PETSc

    snes = problem.solver
    local = problem.A
    _, _, (assemble, args, kargs) = snes.getJacobian()
    operator = _LowRankOperator(local)
    shell = PETSc.Mat().createPython(local.getSizes(), operator, comm=local.comm)
    shell.setUp()

    def jacobian(solver: Any, x: Any, matrix: Any, preconditioner: Any) -> None:
        del matrix, preconditioner  # the local Jacobian goes to problem.A, always
        assemble(solver, x, local, local, *args, **(kargs or {}))
        operator.refresh([j() for j in jacobians], bcs)

    snes.setJacobian(jacobian, shell, local)
    problem.exact_jacobian = (shell, operator)  # freed by release_jacobian


def release_jacobian(problem: Any) -> None:
    """Destroy the operator :func:`install_jacobian` gave ``problem``, now, on every process.

    Measured (09/12/2026, ``mpirun -n 2``): with the problem gone, the
    ``python`` matrix and the vectors of its context were never freed, not even
    by Python's cycle collector (the matrix's context is referenced from
    PETSc), so every solve left them behind until the end of the program;
    serially they went with the problem. The problem's SNES is destroyed first
    (it holds the matrix), so the problem can no longer be solved. Nothing
    happens to a problem without the exact Jacobian; calling it twice is safe.
    """
    exact = getattr(problem, "exact_jacobian", None)
    if exact is None:
        return
    shell, operator = exact
    operator.free()
    problem.solver.destroy()
    shell.destroy()
    problem.exact_jacobian = None


def _values(terms: Sequence[NonlocalTerm]) -> list[Any]:
    """Copy the local values of every coefficient (a constant's value, a function's array)."""
    import numpy as np

    values = []
    for term in terms:
        for c in term.coefficients:
            data = c.x.array if hasattr(c, "x") else c.value
            values.append(np.array(data, dtype=float, copy=True))
    return values


def coefficient_change(before: list[Any], after: list[Any], comm: Any) -> float:
    """Largest change of the coefficients relative to their largest size, over the processes."""
    from mpi4py import MPI

    change = max(
        (float(abs(a - b).max(initial=0.0)) for a, b in zip(after, before, strict=True)), default=0
    )
    size = max((float(abs(a).max(initial=0.0)) for a in after), default=0.0)
    change = comm.allreduce(change, op=MPI.MAX)
    size = comm.allreduce(size, op=MPI.MAX)
    return float(change / size) if size > 0 else float(change)


def solve_lagged(
    solve: Callable[[], int],
    terms: Sequence[NonlocalTerm],
    u: Any,
    tolerance: float,
    max_iterations: int,
    comm: Any,
) -> tuple[int, float]:
    """Iterate ``update`` and the Newton solve until the coefficients settle (option A).

    The coefficients must already be updated at the start of ``u``. Each
    iteration solves with them fixed, updates them from the result and measures
    their change (:func:`coefficient_change`).

    Parameters
    ----------
    solve : callable
        One Newton solve with the coefficients fixed; returns its iterations.
    terms : sequence of NonlocalTerm
        The lagged terms.
    u : Any
        The unknown the terms are updated from.
    tolerance : float
        Largest relative change of the coefficients at convergence.
    max_iterations : int
        Most iterations.
    comm : Any
        The mesh's communicator.

    Returns
    -------
    tuple of (int, float)
        Iterations made and the last relative change.

    Raises
    ------
    SimulationError
        If the coefficients still change by more than ``tolerance`` after
        ``max_iterations`` iterations.
    """
    update = combined_update(terms)
    change = float("inf")
    for iteration in range(1, max_iterations + 1):
        solve()
        before = _values(terms)
        update(u)
        change = coefficient_change(before, _values(terms), comm)
        if change <= tolerance:
            return iteration, change
    names = ", ".join(term.name for term in terms)
    msg = (
        f"the lagged iteration of {names} did not converge in {max_iterations} iterations "
        f"(last relative change {change:.3g}); use the exact residual (the default) or "
        "more iterations (solver.max_iterations)"
    )
    raise SimulationError(msg)


def refuse_nonlocal(formulation: Any, context: Any, setup: Any, u: Any, reason: str) -> None:
    """Raise if the formulation has non-local terms for this setup, which a path cannot solve.

    Raises
    ------
    SimulationError
        Naming the terms and ``reason`` (e.g. ``"in a coupled group (ADR 0018)"``).
    """
    terms_of = getattr(formulation, "nonlocal_terms", None)
    if terms_of is None:
        return
    terms = terms_of(context, setup, u)
    if terms:
        names = ", ".join(term.name for term in terms)
        msg = f"physics {setup.label}: {names} cannot be solved {reason} yet"
        raise SimulationError(msg)
