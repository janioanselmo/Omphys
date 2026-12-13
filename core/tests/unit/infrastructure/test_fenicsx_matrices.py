"""Matrices a formulation reports (ADR 0049 addendum): CSV file and manifest entry."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from omphys.infrastructure.fenicsx.matrices import MatrixReport, matrix_entry, write_matrix


def _report() -> MatrixReport:
    return MatrixReport(
        "capacitance_matrix",
        "F/m",
        ["a", "b"],
        ["a", "b"],
        [[2e-11, -1e-11], [-1e-11, 3e-11]],
        {"symmetry_error": 0.0},
    )


def test_matrix_is_stored_as_tuples_of_floats() -> None:
    report = _report()
    assert report.values == ((2e-11, -1e-11), (-1e-11, 3e-11))
    assert report.rows == ("a", "b")
    with pytest.raises(ValueError, match="rows of values"):
        MatrixReport("m", "F", ["a"], ["a", "b"], [[1.0]])
    with pytest.raises(ValueError, match="rows of values"):
        MatrixReport("m", "F", ["a", "b"], ["a"], [[1.0]])


def test_csv_round_trips_and_entry_lists_everything(tmp_path: Path) -> None:
    report = _report()
    path = write_matrix(report, tmp_path, "main_es")
    assert path == tmp_path / "main_es_capacitance_matrix.csv"
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    assert rows[0] == ["row", "a [F/m]", "b [F/m]"]
    assert [float(x) for x in rows[2][1:]] == [-1e-11, 3e-11]
    entry = matrix_entry(report, "main", 1, "es", path)
    assert entry["values"] == [[2e-11, -1e-11], [-1e-11, 3e-11]]
    assert entry["symmetry_error"] == 0.0
    assert (entry["study"], entry["step"], entry["physics"], entry["unit"]) == (
        "main",
        1,
        "es",
        "F/m",
    )
    assert entry["file"] == str(path)


def test_only_process_zero_writes(tmp_path: Path) -> None:
    path = write_matrix(_report(), tmp_path, "main_es", rank=1)
    assert not path.exists()
