"""Fixtures for the chemistry simulations; they also run under ``mpirun -n 2``.

Only the hydrogen case of ``test_closed_box.py`` needs Cantera. The other mechanisms are written
with the domain's classes, or come from files that ``test_closed_box_reference.py`` checks.
"""

from __future__ import annotations

import csv
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

import pytest
import yaml

from omphys.interfaces.api import run
from omphys_chemistry.domain import Mechanism, Variables
from omphys_chemistry.infrastructure.cantera_reader import MechanismFile
from omphys_chemistry.infrastructure.fragment import model_fragment

pytest.importorskip("dolfinx")


class Solved(NamedTuple):
    """What a run gave."""

    result: Any
    folder: Path
    probes: dict[str, list[float]]
    """Values of each field at the last instant, in the order of the probes."""


@pytest.fixture
def shared_dir(tmp_path: Path) -> Path:
    """A folder seen by every MPI process (rank 0's ``tmp_path``)."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    return Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))


def _last(path: Path) -> list[float]:
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    times = [float(row.get("time [s]") or 0.0) for row in rows]
    column = next(reversed(rows[0]))
    return [float(r[column]) for r, t in zip(rows, times, strict=True) if t == max(times)]


@pytest.fixture
def solve(shared_dir: Path) -> Callable[[dict[str, Any]], Solved]:
    """Run a model given as a mapping and read its probes, the same on every process."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD

    def solved(model: dict[str, Any]) -> Solved:
        path = shared_dir / f"{model['name']}.yaml"
        if comm.rank == 0:
            path.write_text(yaml.safe_dump(model, sort_keys=False), encoding="utf-8")
        comm.barrier()
        folder = shared_dir / model["name"]
        report = run(path, folder)
        assert report.ok, [str(p) for p in report.problems]
        probes = None
        if comm.rank == 0:
            probes = {}
            for label, physics in model["physics"].items():
                for file in folder.glob(f"*_{label}_probes.csv"):
                    probes[physics.get("field", "temperature")] = _last(file)
        return Solved(report.result, folder, comm.bcast(probes, root=0))

    return solved


@pytest.fixture
def physics_of() -> Callable[..., dict[str, Any]]:
    """The ``physics`` block that the command writes for a mechanism."""

    def physics(
        mechanism: Mechanism, variables: Variables, *, heat: bool = False
    ) -> dict[str, Any]:
        source = MechanismFile(mechanism, "test.yaml", "gas", "0" * 64, "no program")
        block: dict[str, Any] = yaml.safe_load(model_fragment(source, variables, heat=heat))
        return block["physics"]

    return physics
