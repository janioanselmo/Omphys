"""Values that are not a number (NaN) or are infinite in a system of equations, said as such.

An expression of the model may leave the range where it is defined: the square root of a negative
temperature, a division by zero, the exponential of a large number. PETSc only says that a norm is
not a number (``SNES_DIVERGED_FNORM_NAN``), or that a factorisation failed: MUMPS answers a NaN
with any of its errors, one of those for want of memory among them, and PETSc passes some on as a
raw error 76. None of it tells what to look for. These functions find such values in what was
assembled and give the words for the message.

petsc4py is imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import pairwise
from typing import Any

__all__ = [
    "LIBRARY_ERROR",
    "NOT_A_NUMBER",
    "WHAT_TO_CHECK",
    "finite_matrix",
    "library_failure",
    "rows_not_finite",
    "said_of",
]

NOT_A_NUMBER = -4
"""``SNES_DIVERGED_FNORM_NAN``."""

LIBRARY_ERROR = 76
"""``PETSC_ERR_LIB``: PETSc's error for a failure inside MUMPS or LAPACK."""

WHAT_TO_CHECK = (
    "an expression or a table of the model leaves the range where it, or its derivative, is "
    "defined (a square root or logarithm at or below zero, a division by zero, the exponential "
    "of a large number): keep its argument in range, as in sqrt(max(temperature, 1[K])/1[K]), or "
    "give initial values inside it"
)
"""Where a value that is not finite comes from, and what to do."""


def library_failure(error: BaseException | None) -> bool:
    """Say whether a PETSc error comes from MUMPS or LAPACK: itself, or what caused it.

    One raised while PETSc calls back, as to repeat a factorisation (:mod:`~.direct`), comes out
    as the error of the callback, with the first one as its cause.
    """
    while error is not None:
        if getattr(error, "ierr", None) == LIBRARY_ERROR:
            return True
        error = error.__cause__ or error.__context__
    return False


def finite_matrix(matrix: Any) -> bool:
    """Say whether every entry of an assembled matrix is finite (collective)."""
    import numpy as np
    from mpi4py import MPI

    own = bool(np.isfinite(matrix.getValuesCSR()[2]).all())
    return bool(matrix.comm.tompi4py().allreduce(own, op=MPI.LAND))


def rows_not_finite(spaces: Sequence[Any], matrix: Any, vector: Any) -> list[int]:
    """Return the blocks with a row that is not finite in a matrix or a vector (collective).

    Parameters
    ----------
    spaces : sequence
        The space of each block; each process holds its rows block after block.
    matrix : petsc4py.PETSc.Mat
        The assembled matrix.
    vector : petsc4py.PETSc.Vec
        The residual or the load.
    """
    import numpy as np
    from mpi4py import MPI

    starts, _, values = matrix.getValuesCSR()
    bad = ~np.isfinite(vector.getArray(readonly=True))
    bad |= np.diff(np.concatenate([[0], np.cumsum(~np.isfinite(values))])[starts]) > 0
    sizes = [s.dofmap.index_map.size_local * s.dofmap.index_map_bs for s in spaces]
    ends = np.cumsum([0, *sizes])
    found = np.array([bad[a:b].any() for a, b in pairwise(ends)], dtype="i")
    matrix.comm.tompi4py().Allreduce(MPI.IN_PLACE, found, op=MPI.MAX)
    return [int(i) for i in np.flatnonzero(found)]


def said_of(names: Sequence[str]) -> str:
    """Name the equations of some fields.

    >>> said_of(["velocity"]), said_of(["velocity", "temperature"])
    ('the equation of velocity', 'the equations of velocity and temperature')
    """
    if len(names) == 1:
        return f"the equation of {names[0]}"
    return f"the equations of {', '.join(names[:-1])} and {names[-1]}"
