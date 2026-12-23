"""PETSc's options database, which every solver of the process shares."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def options_restored() -> Iterator[None]:
    """Leave PETSc's options database as it was found, whatever is solved inside.

    dolfinx 0.11 leaves the options of its ``LinearProblem`` and ``NonlinearProblem`` there: it
    deletes them by the name without the solver's prefix. The next run of the same process with
    the same study and physics names would take those it does not set itself. A stationary solid
    after a thermal expansion solved with ``linear_solver: iterative`` was solved to another
    norm, with half as many iterations more (2026-12-23). Options the user gave to PETSc stay.
    """
    try:
        from petsc4py import PETSc
    except ImportError:  # the solve says what is missing
        yield
        return
    before = PETSc.Options().getAll()
    try:
        yield
    finally:
        database = PETSc.Options()
        for name, value in database.getAll().items():
            if name not in before:
                database.delValue(name)
            elif value != before[name]:
                database.setValue(name, before[name])
