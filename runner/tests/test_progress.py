"""Reading the ``--progress jsonl`` events: typed, checked, tolerant of what is not an event."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from omphys_runner.progress import (
    EVENT_TYPES,
    PROGRESS_VERSION,
    Done,
    InvalidEvent,
    MeshEnd,
    NewtonIteration,
    PointEnd,
    ProgressEvent,
    RunError,
    StepStart,
    TimeStep,
    UnknownEvent,
    event_fields,
    parse_event,
    parse_line,
)

DATA = Path(__file__).parent / "data"
RECORDINGS = ("ramped_wall.jsonl", "wall_sweep.jsonl")


def _lines(name: str) -> list[str]:
    return (DATA / name).read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize("name", RECORDINGS)
def test_every_line_of_a_recorded_run_is_a_known_event(name: str) -> None:
    events = [parse_line(line) for line in _lines(name)]
    assert all(e is not None for e in events)
    assert not [e for e in events if isinstance(e, InvalidEvent | UnknownEvent)]
    assert isinstance(events[-1], Done)
    assert events[-1].ok


def test_a_transient_run_reads_as_typed_events() -> None:
    events = [parse_line(line) for line in _lines("ramped_wall.jsonl")]
    mesh = next(e for e in events if isinstance(e, MeshEnd))
    assert (mesh.cells, mesh.vertices) == (40, 41)
    step = next(e for e in events if isinstance(e, StepStart))
    assert (step.kind, step.t_end, step.time_steps) == ("transient", 600.0, 120)
    last = [e for e in events if isinstance(e, TimeStep)][-1]
    assert (last.index, last.count, last.fraction) == (120, 120, 1.0)
    done = events[-1]
    assert isinstance(done, Done)
    assert (done.manifest, done.output_dir, done.point) == (
        "r_ramped/manifest.json",
        "r_ramped",
        None,
    )


def test_the_events_of_a_sweep_carry_their_point() -> None:
    events = [parse_line(line) for line in _lines("wall_sweep.jsonl")]
    ends = [e for e in events if isinstance(e, PointEnd)]
    assert [e.point for e in ends] == [0, 1]
    assert ends[0].parameters["L"] == {"value": 0.05, "unit": "m"}
    inner = [e for e in events if isinstance(e, Done) and e.point is not None]
    assert [e.manifest for e in inner] == [
        "r_sweep/point_000/manifest.json",
        "r_sweep/point_001/manifest.json",
    ]
    last = events[-1]
    assert isinstance(last, Done)
    assert (last.point, last.summary, last.manifest) == (None, "r_sweep/sweep.json", None)


@pytest.mark.parametrize(
    "line",
    [
        "",
        "   \n",
        "ERR studies.steady: something the engine says to people\n",
        "Traceback (most recent call last):",
        '{"progress":1,"event":"time_step","elapsed_s":3.3,"study":"he',  # cut by a crash
        "[0] PETSC ERROR: ------------------------------------------------",
        "[1, 2, 3]",
        '{"level": "info", "msg": "another program writes JSON too"}',
        "{not json}",
    ],
)
def test_lines_that_are_not_events_are_none(line: str) -> None:
    assert parse_line(line) is None


def test_an_unknown_event_of_this_version_is_kept_not_rejected() -> None:
    event = parse_line('{"progress":1,"event":"remesh","elapsed_s":2,"cells":9,"point":3}\n')
    assert isinstance(event, UnknownEvent)
    assert (event.event, event.elapsed_s, event.point, event.raw["cells"]) == ("remesh", 2.0, 3, 9)


def test_unknown_fields_of_a_known_event_are_kept_in_raw() -> None:
    event = parse_line('{"progress":1,"event":"mesh_start","elapsed_s":1,"algorithm":"delaunay"}')
    assert type(event).__name__ == "MeshStart"
    assert event is not None and event.raw["algorithm"] == "delaunay"


@pytest.mark.parametrize(
    ("data", "problem"),
    [
        ({"progress": 2, "event": "done", "elapsed_s": 1}, "progress version 2"),
        ({"progress": True, "event": "done", "elapsed_s": 1}, "progress version True"),
        ({"progress": 1, "event": 7, "elapsed_s": 1}, "'event' must be a string"),
        ({"progress": 1, "event": "mesh_start"}, "'elapsed_s' must be a number"),
        ({"progress": 1, "event": "mesh_start", "elapsed_s": "1"}, "'elapsed_s' must be"),
        ({"progress": 1, "event": "mesh_start", "elapsed_s": 1, "point": 1.5}, "'point'"),
        ({"progress": 1, "event": "mesh_end", "elapsed_s": 1, "cells": 4}, "'vertices'"),
        (
            {"progress": 1, "event": "mesh_end", "elapsed_s": 1, "cells": True, "vertices": 2},
            "field 'cells' must be integer",
        ),
        (
            {"progress": 1, "event": "done", "elapsed_s": 1, "ok": "yes", "output_dir": None},
            "field 'ok' must be boolean",
        ),
        (
            {"progress": 1, "event": "error", "elapsed_s": 1, "message": "m", "line": "3"},
            "field 'line'",
        ),
        (
            {
                "progress": 1,
                "event": "point_end",
                "elapsed_s": 1,
                "points": 2,
                "folder": "f",
                "parameters": {},
                "status": "done",
            },
            "missing field 'point'",
        ),
    ],
)
def test_lines_that_break_the_schema_are_invalid_with_the_reason(
    data: dict[str, Any], problem: str
) -> None:
    event = parse_line(json.dumps(data))
    assert isinstance(event, InvalidEvent)
    assert problem in event.problem
    assert event.raw == data


def test_a_non_finite_number_is_not_a_number() -> None:
    # json.loads accepts NaN; the engine never writes it (it writes null for a blown residual).
    line = '{"progress":1,"event":"newton_iteration","elapsed_s":1,"iteration":2,"residual":NaN}'
    assert isinstance(parse_line(line), InvalidEvent)
    line = line.replace("NaN", "null")
    event = parse_line(line)
    assert isinstance(event, NewtonIteration)
    assert event.residual is None


def test_integers_are_read_as_numbers_where_the_schema_says_number() -> None:
    event = parse_event(
        {
            "progress": 1,
            "event": "time_step",
            "elapsed_s": 2,
            "study": "s",
            "step": 1,
            "index": 1,
            "count": None,
            "t": 1,
            "dt": 1,
            "t_end": 0,
        }
    )
    assert isinstance(event, TimeStep)
    assert isinstance(event.t, float) and isinstance(event.elapsed_s, float)
    assert event.fraction is None  # a zero-length span


def test_unicode_survives() -> None:
    line = json.dumps(
        {
            "progress": 1,
            "event": "error",
            "elapsed_s": 0.5,
            "message": "região 'aço' não existe ✗",
        },
        ensure_ascii=False,
    )
    event = parse_line(line)
    assert isinstance(event, RunError)
    assert event.message == "região 'aço' não existe ✗"


# ------------------------------------------------------------------ the core's format, version 1
core_progress = pytest.importorskip("omphys.application.ports.progress")


def _core_types(kind: str) -> set[str]:
    return set(kind.split("|"))


def test_the_reader_knows_the_same_events_and_fields_as_the_core() -> None:
    """The runner cannot import the core; this test keeps the two in step (ADR 0036 §5)."""
    assert PROGRESS_VERSION == core_progress.PROGRESS_VERSION
    assert set(EVENT_TYPES) == set(core_progress.EVENT_NAMES)
    point_name = core_progress.POINT_FIELD[0]
    for spec in core_progress.EVENTS:
        cls = EVENT_TYPES[spec.name]
        ours = {f.name: f for f in event_fields(cls)}
        required = {name for name in spec.required if name != point_name}
        optional = {name for name in spec.optional if name != point_name}
        assert {n for n, f in ours.items() if f.required} == required, spec.name
        assert {n for n, f in ours.items() if not f.required} == optional, spec.name
        assert cls.needs_point == (point_name in spec.required), spec.name
        for name, (kind, _) in spec.required.items():
            if name != point_name:
                assert set(ours[name].types) == _core_types(kind), (spec.name, name)
        for name, (kind, _) in spec.optional.items():
            # Optional fields may also be null here: absent and null mean the same to a reader.
            assert _core_types(kind) <= set(ours[name].types), (spec.name, name)


def test_the_reader_accepts_what_the_core_writes(tmp_path: Path) -> None:
    writer = pytest.importorskip("omphys.infrastructure.io.progress")
    path = tmp_path / "progress.jsonl"
    with path.open("w", encoding="utf-8") as stream:
        reporter = writer.JsonLinesProgress(stream, clock=lambda: 0.0)
        reporter.emit("start", {"file": tmp_path / "modelo_ção.yaml"})
        reporter.emit("newton_iteration", {"iteration": 0, "residual": float("inf")})
        reporter.emit("warning", {"message": "aviso", "location": ("a", 1), "line": 4})
        reporter.emit("done", {"ok": False, "output_dir": None, "manifest": None})
    events = [parse_line(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [type(e).__name__ for e in events] == ["Start", "NewtonIteration", "RunWarning", "Done"]
    assert events[0] is not None and events[0].raw["file"].endswith("modelo_ção.yaml")


def test_the_reader_and_the_published_json_schema_agree() -> None:
    """Every recorded line passes the core's JSON Schema; lines the reader rejects fail it."""
    jsonschema = pytest.importorskip("jsonschema")
    validator = jsonschema.Draft202012Validator(core_progress.progress_schema())
    lines = [json.loads(line) for name in RECORDINGS for line in _lines(name)]
    for data in lines:
        validator.validate(data)
        event = parse_event(data)
        assert isinstance(event, ProgressEvent) and not isinstance(event, InvalidEvent)
        cls = EVENT_TYPES[data["event"]]
        for spec in event_fields(cls):
            if spec.required:
                broken = {k: v for k, v in data.items() if k != spec.name}
                assert not validator.is_valid(broken)
                assert isinstance(parse_event(broken), InvalidEvent)
