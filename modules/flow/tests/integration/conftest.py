"""Fixtures for the laminar flow integration tests; they also run under ``mpirun -n 2``."""

from __future__ import annotations

import csv
from collections.abc import Callable
from pathlib import Path
from typing import Any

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
    """Read a probe CSV file on rank 0 and give its rows to every process."""
    from mpi4py import MPI

    def read(path: Path) -> list[dict[str, str]]:
        comm = MPI.COMM_WORLD
        rows = None
        if comm.rank == 0:
            with path.open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
        result: list[dict[str, str]] = comm.bcast(rows, root=0)
        return result

    return read


@pytest.fixture
def solve(
    write_model: Callable[[str, str], Path], shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[[str, str], tuple[Any, dict[str, Any]]]:
    """Run a model through ``omphys run``; return the report and the solved functions by name."""
    from omphys.infrastructure.fenicsx import backend
    from omphys.infrastructure.fenicsx.fields_member import FieldsMember
    from omphys.interfaces.api import RunReport, run

    solutions: dict[str, Any] = {}
    solve_cluster, build = backend.solve_cluster, FieldsMember.build

    def keeping(*args: Any, **named: Any) -> Any:
        result = solve_cluster(*args, **named)
        for member in result.members:
            solutions[str(member.setup.interface.variables[0].name)] = member.solution
        return result

    def building(member: FieldsMember) -> None:
        build(member)
        solutions.update(member.solved)

    monkeypatch.setattr(backend, "solve_cluster", keeping)
    monkeypatch.setattr(FieldsMember, "build", building)

    def solved(name: str, text: str) -> tuple[RunReport, dict[str, Any]]:
        solutions.clear()
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok and report.result is not None, [str(p) for p in report.problems]
        return report, dict(solutions)

    return solved
