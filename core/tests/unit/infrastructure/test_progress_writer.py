"""The JSON-lines progress writer and the solver's progress context (ADR 0036 §5)."""

from __future__ import annotations

import io
import json
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from omphys.application.ports.progress import PROGRESS_VERSION, ScopedProgress
from omphys.infrastructure.fenicsx import progress as events
from omphys.infrastructure.io.progress import JsonLinesProgress, event_line


class Recorder:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def emit(self, event: str, data: Mapping[str, Any]) -> None:
        self.events.append((event, dict(data)))


class FlushCounter(io.StringIO):
    flushes = 0

    def flush(self) -> None:
        self.flushes += 1
        super().flush()


def test_each_event_is_one_flushed_json_line() -> None:
    stream = FlushCounter()
    ticks = iter([10.0, 10.5, 12.25])
    writer = JsonLinesProgress(stream, clock=lambda: next(ticks))
    writer.emit("start", {"file": Path("a") / "b.yaml"})
    writer.emit("time_step", {"index": 1, "count": None, "t": 0.5, "dt": 0.5, "t_end": 1.0})
    lines = stream.getvalue().splitlines()
    assert len(lines) == 2
    assert stream.flushes == 2
    first, second = (json.loads(line) for line in lines)
    assert first == {
        "progress": PROGRESS_VERSION,
        "event": "start",
        "elapsed_s": 0.5,
        "file": str(Path("a") / "b.yaml"),
    }
    assert second["event"] == "time_step"
    assert second["count"] is None
    assert second["elapsed_s"] == 2.25


def test_values_json_cannot_hold_are_written_as_it_can() -> None:
    line = event_line(
        "newton_iteration",
        {"iteration": 3, "residual": math.nan, "physics": ("a", "b"), "other": {1: math.inf}},
        0.0,
    )
    data = json.loads(line)
    assert data["residual"] is None
    assert data["physics"] == ["a", "b"]
    assert data["other"] == {"1": None}
    assert "\n" not in line


def test_the_envelope_cannot_be_overwritten_by_fields() -> None:
    data = json.loads(event_line("done", {"event": "x", "progress": 9, "ok": True}, 1.0))
    assert data["event"] == "done"
    assert data["progress"] == PROGRESS_VERSION


def test_a_disabled_writer_is_silent() -> None:  # MPI processes other than rank 0
    stream = io.StringIO()
    JsonLinesProgress(stream, enabled=False).emit("start", {"file": "m.yaml"})
    assert stream.getvalue() == ""


def test_a_closed_stream_does_not_stop_the_run() -> None:
    stream = io.StringIO()
    writer = JsonLinesProgress(stream)
    stream.close()
    writer.emit("start", {"file": "m.yaml"})  # no exception
    writer.emit("done", {"ok": True, "output_dir": None})


def test_scoped_progress_adds_its_fields() -> None:
    recorder = Recorder()
    ScopedProgress(recorder, {"point": 2}).emit("done", {"ok": True})
    assert recorder.events == [("done", {"ok": True, "point": 2})]


def test_solver_events_carry_the_fields_of_their_scope() -> None:
    recorder = Recorder()
    events.emit("time_step", index=1)  # no reporter: nothing
    assert not events.active()
    with events.reporting(recorder):
        assert events.active()
        events.update(study="main", step=2, physics=None)
        events.emit("step_start", steps=2, kind="transient", physics=["heat"])
        with events.scope(physics=["heat"]):
            events.time_step(1, 4, 0.25, 0.25, 1.0)
        events.emit("step_end", files=[])
    assert not events.active()
    assert recorder.events == [
        ("step_start", {"study": "main", "step": 2, "steps": 2, "kind": "transient",
                        "physics": ["heat"]}),
        ("time_step", {"study": "main", "step": 2, "physics": ["heat"], "index": 1, "count": 4,
                       "t": 0.25, "dt": 0.25, "t_end": 1.0}),
        ("step_end", {"study": "main", "step": 2, "files": []}),
    ]  # fmt: skip


class FakeSnes:
    def __init__(self) -> None:
        self.monitors: list[Any] = []

    def setMonitor(self, monitor: Any) -> None:  # noqa: N802 (petsc4py's name)
        self.monitors.append(monitor)


class FakeProblem:
    def __init__(self) -> None:
        self.solver = FakeSnes()


def test_newton_iterations_are_monitored_once_per_problem() -> None:
    recorder = Recorder()
    problem = FakeProblem()
    events.monitor_newton(problem)  # no reporter: no monitor
    assert problem.solver.monitors == []
    with events.reporting(recorder):
        events.update(study="s", step=1)
        events.monitor_newton(problem)
        events.monitor_newton(problem)
        [monitor] = problem.solver.monitors
        monitor(problem.solver, 0, 2.0)
        monitor(problem.solver, 1, 1e-9)
    monitor(problem.solver, 2, 0.0)  # solved later without a reporter: nothing
    assert recorder.events == [
        ("newton_iteration", {"study": "s", "step": 1, "iteration": 0, "residual": 2.0}),
        ("newton_iteration", {"study": "s", "step": 1, "iteration": 1, "residual": 1e-9}),
    ]
