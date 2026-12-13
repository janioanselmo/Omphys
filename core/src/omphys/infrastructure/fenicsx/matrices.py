"""Small matrices a formulation reports for the run: a CSV file and a manifest entry.

A formulation may compute a lumped matrix of its model while building its
forms, for example the Maxwell capacitance matrix of the terminals of an
electrostatics model (ADR 0049, addendum of 12/12/2026). It appends a
:class:`MatrixReport` to :attr:`FenicsxContext.matrices
<omphys.infrastructure.fenicsx.FenicsxContext.matrices>`; the backend writes
each one to ``<study>[_step<n>]_<physics>_<name>.csv`` (process 0) and lists it
in the manifest under ``engine.matrices`` with the study, step and physics.
The core knows nothing of what the matrix means. Nothing here imports dolfinx.
"""

from __future__ import annotations

import csv
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True, init=False)
class MatrixReport:
    """A labelled matrix with one unit, for the run's CSV files and manifest.

    Parameters
    ----------
    name : str
        Name of the matrix (e.g. ``capacitance_matrix``); part of the file name.
    unit : str
        Unit of every entry (e.g. ``F``, ``F/m``).
    rows, columns : sequence of str
        Labels of the rows and of the columns.
    values : sequence of sequence of float
        The entries, one sequence per row, in SI units.
    extra : mapping of str to Any, optional
        JSON-ready values added to the manifest entry (e.g. a symmetry error).

    Raises
    ------
    ValueError
        If the shape of ``values`` does not match the labels.
    """

    name: str
    unit: str
    rows: tuple[str, ...]
    columns: tuple[str, ...]
    values: tuple[tuple[float, ...], ...]
    extra: Mapping[str, Any]

    def __init__(
        self,
        name: str,
        unit: str,
        rows: Sequence[str],
        columns: Sequence[str],
        values: Sequence[Sequence[float]],
        extra: Mapping[str, Any] | None = None,
    ) -> None:
        """Store the matrix as tuples of floats and check its shape."""
        table = tuple(tuple(float(x) for x in row) for row in values)
        if len(table) != len(rows) or any(len(row) != len(columns) for row in table):
            msg = (
                f"matrix {name}: {len(table)} rows of values for {len(rows)} labels, or a row "
                f"without {len(columns)} entries"
            )
            raise ValueError(msg)
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "unit", unit)
        object.__setattr__(self, "rows", tuple(rows))
        object.__setattr__(self, "columns", tuple(columns))
        object.__setattr__(self, "values", table)
        object.__setattr__(self, "extra", dict(extra or {}))


def write_matrix(report: MatrixReport, output_dir: Path, stem: str, rank: int = 0) -> Path:
    """Write ``<stem>_<name>.csv`` (on process 0 only) and return its path.

    The first column holds the row labels; the header names each column with
    the unit, ``<column> [<unit>]``. Values are written with ``repr`` (round
    trip exact).
    """
    path = output_dir / f"{stem}_{report.name}.csv"
    if rank == 0:
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["row", *(f"{c} [{report.unit}]" for c in report.columns)])
            for label, row in zip(report.rows, report.values, strict=True):
                writer.writerow([label, *(repr(x) for x in row)])
    return path


def matrix_entry(
    report: MatrixReport, study: str, step: int, physics: str, file: Path
) -> dict[str, Any]:
    """Return the manifest entry of a matrix (``engine.matrices``)."""
    return {
        "study": study,
        "step": step,
        "physics": physics,
        "name": report.name,
        "unit": report.unit,
        "rows": list(report.rows),
        "columns": list(report.columns),
        "values": [list(row) for row in report.values],
        **report.extra,
        "file": str(file),
    }


__all__ = ["MatrixReport", "matrix_entry", "write_matrix"]
