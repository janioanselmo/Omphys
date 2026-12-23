"""The boundary series without dolfinx: when values are taken, kept, replaced and written."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from omphys.domain.shared import Quantity
from omphys.domain.study import TimeSpan, Transient
from omphys.infrastructure.fenicsx.boundary_series import (
    BoundaryEntry,
    BoundarySeries,
    output_instants,
)


def _evaluate(residual: Any, flow_at: float | None, at: float | None) -> list[BoundaryEntry]:
    return [
        ("flow", "left", "W", float(residual), flow_at, None),
        ("flow", "joint", "W", -float(residual), flow_at, ("a", "b")),
        ("force", "left", "N", 7.0, at, None),
    ]


def test_only_accepted_output_instants_are_written(tmp_path: Path) -> None:
    calls = []

    def evaluate(*given: Any) -> list[BoundaryEntry]:
        calls.append(given)
        return _evaluate(*given)

    with BoundarySeries(tmp_path, "main_heat", {0.0, 2.0, 4.0}, evaluate, root=True) as series:
        series.record(0.0)  # no step ends there
        series.measure(1.0, 10, 0.5, 1.0)  # not an output instant
        series.measure(2.0, 20, 1.5, 1.0)
        series.measure(2.0, 21, 1.5, 1.0)  # its window was solved again
        series.record(2.0)
        series.record(2.0)  # already written
        series.measure(4.0, 40, 3.5, 1.0)  # never accepted
    assert len(calls) == 3
    with (tmp_path / "main_heat_boundaries.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    assert rows == [
        ["time [s]", "output [s]", "interval [s]", "quantity", "boundary", "from", "to",
         "unit", "value"],
        ["1.5", "2.0", "1.0", "flow", "left", "", "", "W", "21.0"],
        ["1.5", "2.0", "1.0", "flow", "joint", "a", "b", "W", "-21.0"],
        ["2.0", "2.0", "", "force", "left", "", "", "N", "7.0"],
    ]  # fmt: skip
    flow, joint, force = series.histories
    assert (flow.times, flow.outputs, flow.intervals, flow.values) == ([1.5], [2.0], [1.0], [21.0])
    assert joint.sides == ("a", "b")
    assert (force.times, force.intervals) == ([2.0], [None])


def test_other_processes_write_nothing(tmp_path: Path) -> None:
    with BoundarySeries(tmp_path, "main_heat", {1.0}, _evaluate, root=False) as series:
        series.measure(1.0, 5, 1.0, 1.0)
        series.record(1.0)
    assert list(tmp_path.iterdir()) == []
    assert series.histories[0].values == [5.0]


def test_output_instants_follow_output_every() -> None:
    span = TimeSpan(end=Quantity(5, "s"), step=Quantity(1, "s"))
    assert output_instants(Transient(span, output_every=2)) == {0.0, 2.0, 4.0, 5.0}
