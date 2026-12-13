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
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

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
