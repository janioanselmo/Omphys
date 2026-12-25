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
    """A run: its report and the tables of its cells, by cell and column."""

    report: Any
    folder: Path
    tables: dict[str, dict[str, list[float]]] = field(default_factory=dict)

    @property
    def table(self) -> dict[str, list[float]]:
        """The table of the cell named ``cell``; empty without one."""
        return self.tables.get("cell", {})

    @property
    def cell(self) -> dict[str, Any]:
        """The entry of the cell named ``cell`` in the manifest."""
        entry: dict[str, Any] = self.exchange["cells"]["cell"]
        return entry

    @property
    def exchange(self) -> dict[str, Any]:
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
        found: dict[str, dict[str, list[float]]] = {}
        for table in sorted(folder.glob("discharge_*.csv")) if comm.rank == 0 else []:
            with table.open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            if rows and "voltage [V]" in rows[0]:
                columns = {key: [float(row[key]) for row in rows] for key in rows[0]}
                found[table.stem.removeprefix("discharge_")] = columns
        return Outcome(report, folder, comm.bcast(found, root=0))

    return call


SHAPES = """\
  source:
    shapes:
      low: {{primitive: rectangle, size: [10 mm, 70 mm]}}
      high: {{primitive: rectangle, size: [10 mm, 30 mm], origin: [0 mm, {at} mm]}}
    regions: {{jelly_roll: low, other: high}}
"""
SECOND = (
    ("regions: jelly_roll", "regions: other"),
    ("q_cell", "q_other"),
    ("model: SPMe", "model: SPM"),
    ("Chen2020", "Marquis2019"),
    ("5 A", "1 A"),
)


@pytest.fixture
def pair_model(cell_model: Callable[..., str]) -> Callable[..., str]:
    """Text of a model with two regions, the second from ``at`` mm (they touch at 70).

    ``cells`` says which have a cell: ``a`` the first, named ``cell``; ``b`` the other, named
    ``second``, of another kind.
    """

    def build(at: float, cells: str, *changes: tuple[str, str]) -> str:
        rule = "regions: {}, power_density: {{expression: {}}}"
        first, second = rule.format("jelly_roll", "q_cell"), rule.format("other", "q_other")
        source = "      - {{type: heat_source, {}}}\n"
        wanted = [source.format(r) for r, c in ((first, "a"), (second, "b")) if c in cells]
        text = cell_model(
            ("regions: [jelly_roll]\n  boundaries: [side]", "regions: [jelly_roll, other]"),
            (
                "  source: {primitive: rectangle, size: [10 mm, 70 mm], sides: {side: xmax}}\n",
                SHAPES.format(at=at),
            ),
            ("    regions: jelly_roll\n    prop", "    regions: [jelly_roll, other]\n    prop"),
            (source.format(first), "".join(wanted)),
            *changes,
        )
        head, cell = text.split("    cell:\n")
        other = cell
        for old, new in SECOND:
            assert old in other, old
            other = other.replace(old, new)
        blocks = {"a": "    cell:\n" + cell, "b": "    second:\n" + other}
        return head + "".join(blocks[c] for c in cells)

    return build
