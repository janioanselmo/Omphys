"""Helpers shared by the adapters that need the FEM engine (conda: dolfinx, Gmsh, MPI, PETSc)."""

from __future__ import annotations

import os
import tempfile
from contextlib import AbstractContextManager, chdir, nullcontext
from functools import cache

from omphys.application.ports.simulation import SimulationError

THREAD_VARIABLES = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
"""Variables by which a user chooses how many threads the solver libraries use."""


def single_threaded() -> AbstractContextManager[object]:
    """Limit BLAS and OpenMP to one thread while solving, unless the user chose otherwise.

    Omphys runs in parallel with MPI (``mpirun -n 4 omphys run ...``). Threads
    in MUMPS and BLAS then compete with each other and with the MPI processes:
    on a small problem each LU factorisation became about 50 times slower
    (measured on 2026-12-08, WSL2, 8 cores), which matters most for Newton's
    method, which factorises at every iteration. BLAS is loaded with numpy,
    long before a solve, so the limit is applied at run time with
    ``threadpoolctl`` (in ``environment.yml``); without it, or when one of
    :data:`THREAD_VARIABLES` is set, nothing changes.

    Returns
    -------
    AbstractContextManager
        Context in which to solve.
    """
    if any(name in os.environ for name in THREAD_VARIABLES):
        return nullcontext()
    try:
        from threadpoolctl import threadpool_limits
    except ImportError:
        return nullcontext()
    limits: AbstractContextManager[object] = threadpool_limits(limits=1)
    return limits


@cache
def start_engine() -> None:
    """Load the engine with the options of the user, never those of the folder of the run.

    PETSc, dolfinx and FFCx read files of options from the folder they start in, once each. That
    is often the folder of a model, which may come from somebody else, and those options reach
    the C compiler. So they start in an empty folder; the files in the home of the user and the
    variables such as ``PETSC_OPTIONS`` count as before.

    To be called before the first import of dolfinx or PETSc; later calls do nothing.

    Raises
    ------
    ImportError
        If the engine is not installed.
    """
    with tempfile.TemporaryDirectory(prefix="omphys-") as empty, chdir(empty):
        import dolfinx.jit
        import ffcx.options
        from petsc4py import PETSc

        dolfinx.jit.get_options()
        ffcx.options.get_options()
        PETSc.Options()


def engine_missing(error: ImportError | OSError) -> SimulationError:
    """Turn a failed import of the FEM engine into a message for the user.

    Parameters
    ----------
    error : ImportError or OSError
        The error raised by the late import; an ``OSError`` when a wheel is installed but
        cannot load a system library (Gmsh's wheel without ``libGLU`` on Linux).

    Returns
    -------
    SimulationError
        Names the missing package and how to get the engine.
    """
    name = (error.name if isinstance(error, ImportError) else None) or str(error)
    return SimulationError(
        f"the FEM engine is not available ({name} is not installed); "
        "install it with conda (environment.yml) or use the Docker image, "
        "e.g. on Windows run inside WSL2 (scripts/setup-wsl.sh)"
    )
