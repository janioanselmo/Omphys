r"""The factorisation of a symmetric matrix that may be indefinite, without its stored zeros.

A direct solver factorises :math:`A = L D L^T` with half the entries of :math:`A = L U`. MUMPS
does it with pivots of one and two rows, so :math:`A` need not be positive definite. It reads one
triangle only: the caller must check the solution against the whole matrix
(:class:`~omphys.infrastructure.fenicsx.regular.LinearCheck`), or a matrix that is not symmetric
would give the solution of another one.

The pattern that dolfinx reserves holds every pair of unknowns of a cell. Where a coefficient is
zero (the losses of one material, in the blocks of
:mod:`~omphys.infrastructure.fenicsx.complex_forms`) the entries are stored zeros, and the
factors would fill in from them too. The solver gets a copy without them; the assembled matrix
keeps its pattern, to be assembled again.
"""

from __future__ import annotations

from typing import Any

from omphys.application.ports.simulation import SimulationError

__all__ = ["SymmetricFactor", "without_zeros"]


def without_zeros(matrix: Any) -> Any:
    """Return a copy of a matrix without the entries that are exactly zero (collective).

    The entries of the diagonal stay, zero or not, and so do the null spaces attached to it.
    """
    import numpy as np
    from petsc4py import PETSc

    starts, columns, values = matrix.getValuesCSR()
    low, high = matrix.getOwnershipRange()
    rows = np.repeat(np.arange(low, high), np.diff(starts))
    kept = (values != 0.0) | (rows == columns)
    counts = np.concatenate([[0], np.cumsum(kept)])
    copy = PETSc.Mat().createAIJ(
        matrix.getSizes(),
        csr=(counts[starts].astype(PETSc.IntType), columns[kept], values[kept]),
        comm=matrix.comm,
    )
    copy.assemble()
    # PETSc's solver takes these from its matrix, and shifts the solution by them
    if kernel := matrix.getNullSpace():
        copy.setNullSpace(kernel)
    if kernel := matrix.getTransposeNullSpace():
        copy.setTransposeNullSpace(kernel)
    return copy


class SymmetricFactor:
    """Makes a direct solver factorise a symmetric matrix as such (module docstring).

    Parameters
    ----------
    solver : petsc4py.PETSc.KSP
        A solver set to a direct factorisation with MUMPS.

    Raises
    ------
    SimulationError
        If the solver is not a direct one.
    """

    def __init__(self, solver: Any) -> None:
        self._pc = solver.getPC()
        self._solver = solver
        self._matrix: Any = None
        if self._pc.getType() != "lu" or self._pc.getFactorSolverType() != "mumps":
            msg = "this physics needs the direct linear solver: set linear_solver: direct"
            raise SimulationError(msg)
        self._pc.setType("cholesky")
        self._pc.setFactorSolverType("mumps")

    def update(self, matrix: Any) -> None:
        """Take the matrix just assembled (collective). Its zeros may be others than before."""
        copy = without_zeros(matrix)
        self._pc.reset()  # the analysis of the old pattern goes too
        self._solver.setOperators(copy)
        self.release()
        self._matrix = copy

    def release(self) -> None:
        """Free this object's hold on the copy (collective)."""
        if self._matrix is not None:
            self._matrix.destroy()
        self._matrix = None
