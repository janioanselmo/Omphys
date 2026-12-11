"""Port of the progress of a run or a sweep (ADR 0036 §5, ``--progress jsonl``).

The use cases and the solver backend report what they are doing as events: a
name and a few fields that a JSON encoder can write as they are (``str``,
``int``, ``float``, ``bool``, ``None``, lists and mappings of them; paths are
written as text). A :class:`ProgressReporter` adapter turns them into lines a
graphical interface or the FreeCAD add-on can read while the run goes on.

The events, their fields and the version of that format are fixed here, so the
writer, the documentation (``docs/reference/progress.md``) and the published
JSON Schema (:func:`progress_schema`) stay one thing. A change that removes or
renames a field, or changes its meaning, raises :data:`PROGRESS_VERSION`; a new
event or a new optional field does not (readers ignore what they do not know).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Protocol

PROGRESS_VERSION: Final = 1
"""Version of the event format, written in every line as ``"progress": 1``."""


@dataclass(frozen=True, slots=True)
class EventSpec:
    """An event of the progress stream: its name, meaning and fields.

    Parameters
    ----------
    name : str
        Value of ``event`` in the line.
    summary : str
        When it is sent.
    required : mapping of str to (str, str)
        Fields always present: JSON type (``"number|null"`` for two) and description.
    optional : mapping of str to (str, str)
        Fields present only in some cases, in the same form.
    """

    name: str
    summary: str
    required: Mapping[str, tuple[str, str]] = field(default_factory=dict)
    optional: Mapping[str, tuple[str, str]] = field(default_factory=dict)


_NUMBER = "number"
_INTEGER = "integer"
_STRING = "string"
_NULLABLE_NUMBER = "number|null"
_NULLABLE_INTEGER = "integer|null"
_NULLABLE_STRING = "string|null"

EVENTS: Final[tuple[EventSpec, ...]] = (
    EventSpec(
        "start",
        "First event of a run or a sweep, before the model is read.",
        {"file": (_STRING, "The model file.")},
    ),
    EventSpec(
        "validated",
        "The model is valid: what will be solved.",
        {
            "model": (_STRING, "Model name."),
            "physics": ("array", "Labels of the physics setups."),
            "studies": ("array", "One object per study: name and number of steps."),
            "output_dir": (_STRING, "Folder of the results."),
        },
    ),
    EventSpec("mesh_start", "Building and meshing the geometry starts."),
    EventSpec(
        "mesh_end",
        "The mesh is ready.",
        {
            "cells": (_INTEGER, "Number of cells (all processes)."),
            "vertices": (_INTEGER, "Number of vertices (all processes)."),
        },
    ),
    EventSpec(
        "step_start",
        "A step of a study starts.",
        {
            "study": (_STRING, "Study name."),
            "step": (_INTEGER, "Step number in the study, from 1."),
            "steps": (_INTEGER, "Number of steps of the study."),
            "kind": (_STRING, "``stationary``, ``transient`` or ``eigen``."),
            "physics": ("array", "Labels of the physics solved in the step."),
        },
        {
            "t_start": (_NUMBER, "Transient: first instant, in s."),
            "t_end": (_NUMBER, "Transient: last instant, in s."),
            "time_steps": (
                _NULLABLE_INTEGER,
                "Transient: number of time steps; ``null`` with adaptive steps.",
            ),
        },
    ),
    EventSpec(
        "time_step",
        "A time step was accepted (one per step of the span with a fixed step).",
        {
            "study": (_STRING, "Study name."),
            "step": (_INTEGER, "Step number in the study, from 1."),
            "index": (_INTEGER, "Number of the time step in the step, from 1."),
            "count": (
                _NULLABLE_INTEGER,
                "Number of time steps of the step; ``null`` with adaptive steps.",
            ),
            "t": (_NUMBER, "Time reached, in s."),
            "dt": (_NUMBER, "Size of the time step, in s."),
            "t_end": (_NUMBER, "Last instant of the step, in s."),
        },
        {"physics": ("array", "Labels of the physics solved together.")},
    ),
    EventSpec(
        "newton_iteration",
        "An iteration of Newton's method (iteration 0: the starting residual).",
        {
            "iteration": (_INTEGER, "Iteration number, from 0."),
            "residual": (_NULLABLE_NUMBER, "Norm of the residual (l2, absolute)."),
        },
        {
            "study": (_STRING, "Study name."),
            "step": (_INTEGER, "Step number in the study, from 1."),
            "physics": ("array", "Labels of the physics solved together."),
        },
    ),
    EventSpec(
        "coupling_iteration",
        "A sweep of the segregated loop of coupled physics (ADR 0018).",
        {
            "iteration": (_INTEGER, "Sweep number, from 1."),
            "residual": (_NULLABLE_NUMBER, "Largest relative residual of the members."),
            "change": (_NULLABLE_NUMBER, "Largest relative change of the members' fields."),
        },
        {
            "study": (_STRING, "Study name."),
            "step": (_INTEGER, "Step number in the study, from 1."),
            "physics": ("array", "Labels of the physics solved together."),
        },
    ),
    EventSpec(
        "step_end",
        "A step of a study is solved and its files written.",
        {
            "study": (_STRING, "Study name."),
            "step": (_INTEGER, "Step number in the study, from 1."),
            "files": ("array", "Files written by the step."),
        },
    ),
    EventSpec(
        "warning",
        "Something legal but suspicious; the run goes on.",
        {"message": (_STRING, "What happened.")},
        {
            "location": ("array", "Key path in the model file."),
            "line": (_NULLABLE_INTEGER, "1-based line in the model file."),
        },
    ),
    EventSpec(
        "error",
        "A problem that stops the run (validation, meshing or solving).",
        {"message": (_STRING, "What is wrong.")},
        {
            "location": ("array", "Key path in the model file."),
            "line": (_NULLABLE_INTEGER, "1-based line in the model file."),
        },
    ),
    EventSpec(
        "done",
        "Last event of a run or a sweep.",
        {
            "ok": ("boolean", "Whether it finished without problems."),
            "output_dir": (_NULLABLE_STRING, "Folder of the results."),
        },
        {
            "manifest": (_NULLABLE_STRING, "Run: the manifest written; ``null`` on failure."),
            "summary": (_NULLABLE_STRING, "Sweep: ``sweep.json``; ``null`` on failure."),
            "elapsed": (_NUMBER, "Run: seconds from start to done."),
        },
    ),
    EventSpec(
        "sweep_start",
        "The sweep and every point validated; points are about to be solved.",
        {
            "points": (_INTEGER, "Number of points of the sweep."),
            "pending": (_INTEGER, "Points to solve (the others finished earlier)."),
            "output_dir": (_STRING, "Folder of the sweep."),
        },
    ),
    EventSpec(
        "point_start",
        "A point of a sweep starts (points solved in this process only).",
        {
            "point": (_INTEGER, "Index of the point, from 0."),
            "points": (_INTEGER, "Number of points of the sweep."),
            "folder": (_STRING, "Folder of the point's results."),
            "parameters": ("object", "Swept values: SI ``value`` and ``unit`` by name."),
        },
    ),
    EventSpec(
        "point_end",
        "A point of a sweep ended.",
        {
            "point": (_INTEGER, "Index of the point, from 0."),
            "points": (_INTEGER, "Number of points of the sweep."),
            "folder": (_STRING, "Folder of the point's results."),
            "parameters": ("object", "Swept values: SI ``value`` and ``unit`` by name."),
            "status": (_STRING, "``done``, ``skipped`` (finished earlier) or ``failed``."),
        },
        {"problems": ("array", "Why the point failed.")},
    ),
)
"""Every event of version :data:`PROGRESS_VERSION`, in the order they usually come."""

EVENT_NAMES: Final = frozenset(spec.name for spec in EVENTS)

COMMON_FIELDS: Final[Mapping[str, tuple[str, str]]] = {
    "progress": (_INTEGER, f"Version of the format: {PROGRESS_VERSION}."),
    "event": (_STRING, "Name of the event."),
    "elapsed_s": (_NUMBER, "Seconds since the stream started (monotonic clock)."),
}
"""Fields of every line."""

POINT_FIELD: Final = ("point", (_INTEGER, "Index of the sweep point the event belongs to."))
"""Field added to the events of a run inside a sweep."""


class ProgressReporter(Protocol):
    """Receives the progress events of a run or a sweep."""

    def emit(self, event: str, data: Mapping[str, Any]) -> None:
        """Report ``event`` (one of :data:`EVENT_NAMES`) with its fields.

        Must not raise for a field it cannot encode, and must be cheap: the
        solver calls it at every time step and Newton iteration.
        """
        ...


class NullProgress:
    """A reporter that drops every event (the default)."""

    def emit(self, event: str, data: Mapping[str, Any]) -> None:
        """Do nothing."""


@dataclass(frozen=True, slots=True)
class ScopedProgress:
    """A reporter that adds fixed fields to every event before passing it on.

    For example the ``point`` of a sweep to the events of its run.
    """

    inner: ProgressReporter
    fields: Mapping[str, Any]

    def emit(self, event: str, data: Mapping[str, Any]) -> None:
        """Pass ``event`` on with :attr:`fields` added."""
        self.inner.emit(event, {**data, **self.fields})


def _schema_type(kind: str) -> dict[str, Any]:
    names = kind.split("|")
    return {"type": names[0] if len(names) == 1 else names}


def progress_schema() -> dict[str, Any]:
    """JSON Schema (2020-12) of a line of the progress stream, version :data:`PROGRESS_VERSION`.

    One ``oneOf`` branch per event, chosen by ``event``; unknown extra fields are
    allowed (new optional fields do not change the version).
    """
    branches = []
    for spec in EVENTS:
        properties: dict[str, Any] = {
            name: {**_schema_type(kind), "description": text}
            for name, (kind, text) in {**COMMON_FIELDS, **spec.required, **spec.optional}.items()
        }
        properties["event"] = {"const": spec.name, "description": spec.summary}
        properties["progress"] = {"const": PROGRESS_VERSION}
        point_name, (point_kind, point_text) = POINT_FIELD
        properties.setdefault(point_name, {**_schema_type(point_kind), "description": point_text})
        branches.append(
            {
                "title": spec.name,
                "type": "object",
                "required": [*COMMON_FIELDS, *spec.required],
                "properties": properties,
            }
        )
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Omphys progress event",
        "description": (
            "One line of `omphys run --progress jsonl` or `omphys sweep --progress jsonl` "
            "(ADR 0036): a JSON object written to standard error."
        ),
        "type": "object",
        "required": list(COMMON_FIELDS),
        "oneOf": branches,
    }
