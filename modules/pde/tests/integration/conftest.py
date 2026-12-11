"""Fixtures for the PDE integration tests; they also run under ``mpirun -n 2``."""

from __future__ import annotations

import csv
from collections.abc import Callable
from pathlib import Path

import pytest

pytest.importorskip("dolfinx")


@pytest.fixture
def shared_dir(tmp_path: Path) -> Path:
    """A folder seen by every MPI process (rank 0's ``tmp_path``)."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    return Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))


@pytest.fixture
def write_model(shared_dir: Path) -> Callable[[str, str], Path]:
    """Write a model file once (rank 0) and return its path on every process."""
    from mpi4py import MPI

    def write(name: str, text: str) -> Path:
        path = shared_dir / f"{name}.yaml"
        if MPI.COMM_WORLD.rank == 0:
            path.write_text(text, encoding="utf-8")
        MPI.COMM_WORLD.barrier()
        return path

    return write


@pytest.fixture
def probe_rows() -> Callable[[Path], list[dict[str, str]]]:
    """Read the probe CSV file of a results folder on rank 0 and give its rows to every process."""
    from mpi4py import MPI

    def read(folder: Path) -> list[dict[str, str]]:
        comm = MPI.COMM_WORLD
        rows = None
        if comm.rank == 0:
            # The solved field's file; derived fields add <stem>_<name>_probes.csv (ADR 0040).
            path = min(folder.glob("*_probes.csv"), key=lambda p: len(p.name))
            with path.open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
        result: list[dict[str, str]] = comm.bcast(rows, root=0)
        return result

    return read
