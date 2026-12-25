"""Run a model of a cell and read what it wrote; also under ``mpirun -n 2``."""

from __future__ import annotations

import csv
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("dolfinx")


@dataclass
class Outcome:
    """A run: its report and the table of the cell, by column."""

    report: Any
    folder: Path
    table: dict[str, list[float]] = field(default_factory=dict)

    @property
    def cell(self) -> dict[str, Any]:
        """The ``co_simulation`` entry of the manifest."""
        entry: dict[str, Any] = self.report.manifest["engine"]["co_simulation"]
        return entry


@pytest.fixture
def shared_dir(tmp_path: Path) -> Path:
    """A folder seen by every MPI process (rank 0's ``tmp_path``)."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    return Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))


@pytest.fixture
def run_cell(shared_dir: Path) -> Callable[..., Outcome]:
    """Run a model file given as text."""
    from mpi4py import MPI

    from omphys.interfaces.api import run

    comm = MPI.COMM_WORLD

    def call(text: str, name: str = "model", ok: bool = True) -> Outcome:
        path = shared_dir / f"{name}.yaml"
        if comm.rank == 0:
            path.write_text(text, encoding="utf-8")
        comm.barrier()
        folder = shared_dir / f"out_{name}"
        report = run(path, folder)
        assert report.ok is ok, report.problems
        rows: list[dict[str, str]] = []
        table = folder / "discharge_cell.csv"
        if comm.rank == 0 and table.is_file():
            with table.open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
        rows = comm.bcast(rows, root=0)
        columns = {key: [float(row[key]) for row in rows] for key in (rows[0] if rows else {})}
        return Outcome(report, folder, columns)

    return call
