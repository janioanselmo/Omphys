"""Repository-wide pytest set-up: one temporary-directory tree per MPI process.

Under ``mpirun -n 2 python -m pytest ...`` every process is a separate pytest session. By
default all of them share ``<tmp>/pytest-of-<user>/`` and each one prunes the numbered
``pytest-N`` folders it considers old, so a process could remove folders another one was still
using (pytest warned with ``rm_rf`` on 11/12/2026). Here each process gets its own temporary
root, ``<tmp>/pytest-mpi-rank<rank>/``, through pytest's ``PYTEST_DEBUG_TEMPROOT``: inside it
pytest keeps its usual numbered folders, locks and cleanup, and the processes no longer touch
each other's folders. Tests that need one folder seen by every process broadcast rank 0's path
(the ``shared_dir`` fixtures of the integration conftests).

Nothing changes outside MPI, nor when ``--basetemp`` is given (that option wins in pytest).

Every ``integration`` test also checks that it leaves no PETSc object to Python's cyclic
garbage collector (:func:`collected_petsc_objects`). PETSc objects are freed collectively and
the collector runs at a different moment on each process, so one left in a reference cycle can
hang a later solve under MPI. The count is the same on every run, unlike the hang, and shows
in serial too.
"""

from __future__ import annotations

import functools
import gc
import importlib
import importlib.util
import os
import sys
import tempfile
import weakref
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

# Rank variables set by the launchers: MPICH/Hydra, Open MPI, PMIx.
_RANK_VARIABLES = ("PMI_RANK", "OMPI_COMM_WORLD_RANK", "PMIX_RANK")


def mpi_rank_from_environment(environ: dict[str, str] | os._Environ[str]) -> int | None:
    """Return the MPI rank given by the launcher, or ``None`` outside ``mpirun``."""
    for name in _RANK_VARIABLES:
        value = environ.get(name, "").strip()
        if value.isdigit():
            return int(value)
    return None


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    """Point each MPI process at its own temporary root (lazy: read at the first ``tmp_path``)."""
    rank = mpi_rank_from_environment(os.environ)
    if rank is None or config.option.basetemp:
        return
    parent = Path(os.environ.get("PYTEST_DEBUG_TEMPROOT") or tempfile.gettempdir())
    root = parent / f"pytest-mpi-rank{rank}"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.environ["PYTEST_DEBUG_TEMPROOT"] = str(root)


def collected_petsc_objects() -> dict[str, int]:
    """Run a full collection and count, by type, the live PETSc objects that it freed.

    Freed or destroyed: dolfinx destroys the PETSc objects it holds in ``__del__``.
    """
    from petsc4py import PETSc

    alive: list[tuple[str, weakref.ref[Any]]] = [
        (type(item).__name__, weakref.ref(item))
        for item in gc.get_objects()
        if isinstance(item, PETSc.Object) and item.handle
    ]
    gc.collect()
    return dict(Counter(name for name, ref in alive if (o := ref()) is None or not o.handle))


def _leave_in_a_cycle(compile_objects: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap a compiler of FFCx so that it always leaves its UFL objects in a cycle.

    A real compilation does, and with them every ``Function`` of the form; reading the
    result from the cache does not. Without this the count would depend on the cache.
    """

    @functools.wraps(compile_objects)
    def wrapper(ufl_objects: Any, *args: Any, **kwargs: Any) -> Any:
        cycle: list[Any] = [list(ufl_objects)]
        cycle.append(cycle)
        return compile_objects(ufl_objects, *args, **kwargs)

    return wrapper


@pytest.fixture(autouse=True)
def _no_petsc_object_left_to_the_cyclic_collector(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Fail an integration test that leaves a PETSc object in a reference cycle."""
    if request.node.get_closest_marker("integration") is None:
        yield
        return
    if importlib.util.find_spec("ffcx") is not None:
        jit = importlib.import_module("ffcx.codegeneration.jit")
        for name in ("compile_forms", "compile_expressions"):
            monkeypatch.setattr(jit, name, _leave_in_a_cycle(getattr(jit, name)))
    gc.collect()
    gc.disable()
    try:
        yield
        left = collected_petsc_objects() if "petsc4py" in sys.modules else {}
    finally:
        gc.enable()
    if left:
        pytest.fail(
            f"PETSc objects left to the cyclic garbage collector: {left}; destroy them, or "
            "break the cycle, at a point that every MPI process reaches"
        )
