r"""Keep the matrix and the load of a member whose residual is affine in its field (ADR 0018).

A member of a coupled cluster is solved by Newton's method. Each solve
assembles the residual four times (at the start, at zero, at the first iterate
and in the line search) and the Jacobian once, and factorises it, also when the
residual is affine in the member's own field :math:`u` (a heat equation with
constant properties and the Joule source of a potential),

.. math::

    R(u) = J u + r, \qquad r = R(0),

where one vector, :math:`r`, is all that a new time level changes.
:class:`AffineResidual` replaces the two callbacks of the solver's SNES: while
the assembled :math:`J` is current, the residual at any :math:`u` is a product
with it plus :math:`r`, assembled once per change of its data, and the Jacobian
is left untouched, so PETSc keeps its factorisation too. Newton's method, its
line search and its convergence test run as before, on the same numbers but for
round-off.

Measured (23/12/2026: a flow chamber with SUPG advection and a Joule source, P2
potential, 100 Crank-Nicolson steps, one process): of the 610 s of CPU time in
the solves, the 408 residual assemblies took 478 s, the 102 Jacobians 134 s and
the factorisations 14 s; the work is in the forms, not in the linear algebra.

When it applies
---------------
Nothing is declared by the user or guessed from the physics:

- :func:`affine_in` proves from the residual's UFL that it is affine in
  :math:`u`: sums, products with one factor that has :math:`u`, derivatives and
  the like. Any other operation on :math:`u` (a table or a condition in it, a
  power, an absolute value, a quotient by it) or an operation not known here is
  "no", and the solver is left exactly as it was. The derivative alone would not
  do: that of a step in :math:`u` is zero.
- Everything else that can change is the value of a function, a constant or a
  Dirichlet condition of the residual (the other members' fields, state
  variables, the previous level, the time, :math:`1/\Delta t`, :math:`\theta`).
  Before each use the values are compared, exactly, with those :math:`J` and
  :math:`r` were assembled with, and any difference, on any process, makes them
  stale. With a stale :math:`J` the residual is assembled in full and the
  Jacobian again, as without this module.

The mesh is taken as fixed during a study step. dolfinx is imported lazily.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from omphys.infrastructure.fenicsx.near_nullspace import NearNullspace
from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver


def affine_in(form: Any, u: Any) -> bool:
    """Whether a UFL form is, provably, affine in the function ``u``.

    ``form`` has its derivatives applied (``ufl.algorithms.expand_derivatives``).
    ``False`` also when the form has an operation this function does not know.
    """
    from ufl.algebra import Conj, Division, Product, Real, Sum
    from ufl.coefficient import Coefficient
    from ufl.conditional import Conditional
    from ufl.corealg.traversal import unique_post_traversal
    from ufl.differentiation import Grad, ReferenceGrad
    from ufl.form import Form
    from ufl.indexed import Indexed
    from ufl.indexsum import IndexSum
    from ufl.referencevalue import ReferenceValue
    from ufl.restriction import Restricted
    from ufl.tensors import ComponentTensor, ListTensor
    from ufl.variable import Variable

    linear = (
        Sum, Grad, ReferenceGrad, Indexed, IndexSum, ComponentTensor, ListTensor,
        ReferenceValue, Restricted, Variable, Conj, Real,
    )  # fmt: skip
    if not isinstance(form, Form):
        return False
    degree: dict[Any, int] = {}  # of each expression, as a polynomial in u: 0 or 1
    for integral in form.integrals():
        for expression in unique_post_traversal(integral.integrand()):
            if expression in degree:
                continue
            operands = [degree[o] for o in expression.ufl_operands]
            if not operands:
                degree[expression] = int(isinstance(expression, Coefficient) and expression == u)
            elif not any(operands):
                degree[expression] = 0
            elif (
                isinstance(expression, linear)
                or (isinstance(expression, Product) and sum(operands) == 1)
                or (isinstance(expression, Division) and not operands[1])
                or (isinstance(expression, Conditional) and not operands[0])
            ):
                degree[expression] = 1
            else:
                return False
    return True


class _Values:
    """Values of functions, constants and Dirichlet data, compared with a copy kept of them."""

    def __init__(self, sources: Sequence[Any], comm: Any) -> None:
        """Start with no copy: nothing is current."""
        self._sources = list(sources)
        self._comm = comm
        self._kept: list[Any] | None = None

    def _now(self) -> list[Any]:
        import numpy as np

        return [np.asarray(s.x.array if hasattr(s, "x") else s.value) for s in self._sources]

    def current(self) -> bool:
        """Whether every value is that of the copy; the same answer on every process."""
        import numpy as np
        from mpi4py import MPI

        same = self._kept is not None and all(
            np.array_equal(now, kept) for now, kept in zip(self._now(), self._kept, strict=True)
        )
        return bool(self._comm.allreduce(same, op=MPI.LAND))

    def forget(self) -> None:
        """Drop the copy."""
        self._kept = None

    def keep(self) -> None:
        """Copy the current values."""
        self._kept = [values.copy() for values in self._now()]


class AffineResidual:
    """The callbacks of an affine member's SNES, with the matrix and load they keep.

    Built by :func:`keep_affine`. It holds no reference to the solver, whose
    PETSc objects must be freed at the same point on every process (see
    :class:`~omphys.infrastructure.fenicsx.nonlinear._PseudoTransient`).

    Parameters
    ----------
    u : Any
        The unknown.
    residual, jacobian : callable
        The assemblies the SNES had, called as PETSc does.
    matrix, load : Any
        The solver's matrix, and a vector for ``R(0)``.
    in_matrix, in_residual : sequence
        The functions, constants and Dirichlet data whose values they depend on.
    comm : Any
        MPI communicator of the solver.
    """

    def __init__(
        self,
        u: Any,
        residual: Any,
        jacobian: Any,
        matrix: Any,
        load: Any,
        in_matrix: Sequence[Any],
        in_residual: Sequence[Any],
        comm: Any,
    ) -> None:
        """Start with nothing kept."""
        self._u = u
        self._residual = residual
        self._jacobian = jacobian
        self._matrix = matrix
        self._load = load
        self._matrix_values = _Values(in_matrix, comm)
        self._load_values = _Values(in_residual, comm)
        self.residuals = 0
        """Residual evaluations asked for."""
        self.residual_assemblies = 0
        """Residuals assembled from the form."""
        self.jacobians = 0
        """Jacobian evaluations asked for."""
        self.jacobian_assemblies = 0
        """Jacobians assembled (each is factorised once, when first used)."""

    def __del__(self) -> None:
        """Free the load with the solver, as dolfinx does with what its problems hold.

        Left to Python, under MPI it would stay in PETSc's list of garbage for good, and keep an
        MPI communicator, of which MPICH has 2048.
        """
        self._load.destroy()

    def residual(self, snes: Any, x: Any, f: Any) -> None:
        """Residual at ``x`` into ``f``: ``J x + r`` if ``J`` is current, else assembled."""
        from dolfinx.fem.petsc import assign
        from petsc4py import PETSc

        self.residuals += 1
        if not self._matrix_values.current():
            self.residual_assemblies += 1
            self._residual(snes, x, f)
            return
        if not self._load_values.current():
            self._load_values.forget()  # not usable if the assembly fails
            zero = x.duplicate()
            try:
                zero.set(0.0)
                self.residual_assemblies += 1
                self._residual(snes, zero, self._load)
            finally:
                zero.destroy()
            self._load_values.keep()
        x.ghostUpdate(addv=PETSc.InsertMode.INSERT, mode=PETSc.ScatterMode.FORWARD)
        assign(x, self._u)  # as the assembly does
        self._matrix.multAdd(x, self._load, f)
        f.ghostUpdate(addv=PETSc.InsertMode.INSERT, mode=PETSc.ScatterMode.FORWARD)

    def jacobian(self, snes: Any, x: Any, matrix: Any, preconditioner: Any) -> None:
        """Assemble the Jacobian unless the matrix is current (PETSc then keeps its factors)."""
        self.jacobians += 1
        if self._matrix_values.current():
            return
        self._matrix_values.forget()  # not usable if the assembly fails
        self._load_values.forget()
        self.jacobian_assemblies += 1
        self._jacobian(snes, x, matrix, preconditioner)
        self._matrix_values.keep()

    def report(self) -> dict[str, int]:
        """Return the counts, for the manifest."""
        return {
            "residual_evaluations": self.residuals,
            "residual_assemblies": self.residual_assemblies,
            "jacobian_evaluations": self.jacobians,
            "jacobian_assemblies": self.jacobian_assemblies,
        }


def keep_affine(newton: NewtonSolver) -> AffineResidual | None:
    """Make ``newton`` keep its matrix and load if its residual is affine; else leave it, ``None``.

    For the solver of one field with a UFL residual: not a block one, nor one with
    non-local terms or a periodic constraint, nor one whose preconditioner is set up
    around each solve (a field split). A near-null space is no obstacle: it is
    attached to the solver's matrix once, stays with it when it is assembled again,
    and changes only the multigrid built from it, which is kept as the matrix is.
    """
    import ufl
    from ufl.algorithms import expand_derivatives

    if (
        newton.blocked
        or newton.jacobians
        or newton.update is not None
        or newton.pointwise is not None
        or newton.constraint is not None
        or not (newton.preconditioner is None or isinstance(newton.preconditioner, NearNullspace))
    ):
        return None
    u = newton.u
    residual = expand_derivatives(newton.residual)
    if not affine_in(residual, u):
        return None
    jacobian = expand_derivatives(ufl.derivative(newton.residual, u))
    in_matrix = [*jacobian.coefficients(), *jacobian.constants()]
    in_residual = [c for c in residual.coefficients() if c != u]
    in_residual += [*residual.constants(), *(bc.g for bc in newton.bcs)]
    if u in jacobian.coefficients() or not all(
        hasattr(s, "x") or hasattr(s, "value") for s in (*in_matrix, *in_residual)
    ):
        return None
    problem = newton.problem
    snes = problem.solver
    vector, (assemble, args, kargs) = snes.getFunction()
    _, _, (assemble_jacobian, jargs, jkargs) = snes.getJacobian()

    def full_residual(solver: Any, x: Any, f: Any) -> None:
        assemble(solver, x, f, *(args or ()), **(kargs or {}))

    def full_jacobian(solver: Any, x: Any, matrix: Any, preconditioner: Any) -> None:
        assemble_jacobian(solver, x, matrix, preconditioner, *(jargs or ()), **(jkargs or {}))

    kept = AffineResidual(
        u,
        full_residual,
        full_jacobian,
        problem.A,
        vector.duplicate(),
        in_matrix,
        in_residual,
        newton.mesh.comm,
    )
    snes.setFunction(kept.residual, vector)
    snes.setJacobian(kept.jacobian, problem.A, problem.P_mat)
    return kept
