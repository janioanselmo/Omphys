"""Read the progress events of ``omphys run --progress jsonl`` (ADR 0036 §5).

The engine writes one JSON object per line to standard error, each with the
format version (``"progress": 1``), the event name and its fields; the same
stream may carry other lines (human ``ERR`` lines, messages of Python, PETSc or
MPI). :func:`parse_line` turns one line into a typed event, or ``None`` for a
line that is not an event.

The events and their fields are those of version :data:`PROGRESS_VERSION`, as
the core defines them (``omphys.application.ports.progress``, published as
``omphys schema --progress``). The runner cannot import the core (it runs in
FreeCAD's Python too), so the classes below are written again here; a test
compares them with the core's table, so the two cannot drift apart unnoticed.
Each class's fields, their types and which are optional *are* the check
(:func:`parse_line` validates a line against them).

Compatibility, as the version rule says: a new event in version 1 becomes an
:class:`UnknownEvent` (shown, never an error); extra fields are kept in
:attr:`ProgressEvent.raw`; a line of another version, or a known event whose
fields break the schema, becomes an :class:`InvalidEvent` with the reason.
"""

from __future__ import annotations

import json
import math
import types
import typing
from collections.abc import Mapping
from dataclasses import MISSING, dataclass, field, fields
from typing import Any, ClassVar, Final

PROGRESS_VERSION: Final = 1
"""The version of the event format this reader understands."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ProgressEvent:
    """Fields every event has.

    Parameters
    ----------
    elapsed_s : float
        Seconds since the stream started (the engine's monotonic clock).
    point : int or None
        Index of the sweep point the event belongs to; ``None`` outside a sweep's points.
    raw : mapping
        The whole decoded line, unknown fields included.
    """

    name: ClassVar[str] = ""
    """Value of ``event`` in the line."""
    needs_point: ClassVar[bool] = False
    """Whether ``point`` is required (the events of a sweep's points)."""

    elapsed_s: float
    point: int | None = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)


@dataclass(frozen=True, slots=True, kw_only=True)
class Start(ProgressEvent):
    """First event of a run or a sweep, before the model is read."""

    name: ClassVar[str] = "start"
    file: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Validated(ProgressEvent):
    """The model is valid: what will be solved."""

    name: ClassVar[str] = "validated"
    model: str
    physics: list[Any]
    studies: list[Any]
    output_dir: str


@dataclass(frozen=True, slots=True, kw_only=True)
class MeshStart(ProgressEvent):
    """Building and meshing the geometry starts."""

    name: ClassVar[str] = "mesh_start"


@dataclass(frozen=True, slots=True, kw_only=True)
class MeshEnd(ProgressEvent):
    """The mesh is ready (counts over all processes)."""

    name: ClassVar[str] = "mesh_end"
    cells: int
    vertices: int


@dataclass(frozen=True, slots=True, kw_only=True)
class StepStart(ProgressEvent):
    """A step of a study starts; ``t_start``, ``t_end`` (s) and ``time_steps`` if transient."""

    name: ClassVar[str] = "step_start"
    study: str
    step: int
    steps: int
    kind: str
    physics: list[Any]
    t_start: float | None = None
    t_end: float | None = None
    time_steps: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class TimeStep(ProgressEvent):
    """A time step was accepted: time ``t`` and step ``dt`` in s (``count`` null if adaptive)."""

    name: ClassVar[str] = "time_step"
    study: str
    step: int
    index: int
    count: int | None
    t: float
    dt: float
    t_end: float
    physics: list[Any] | None = None

    @property
    def fraction(self) -> float | None:
        """How far the step has gone, from 0 to 1, by time; ``None`` for a zero-length step."""
        return None if self.t_end <= 0 else min(1.0, max(0.0, self.t / self.t_end))


@dataclass(frozen=True, slots=True, kw_only=True)
class NewtonIteration(ProgressEvent):
    """An iteration of Newton's method (iteration 0: the starting residual)."""

    name: ClassVar[str] = "newton_iteration"
    iteration: int
    residual: float | None
    study: str | None = None
    step: int | None = None
    physics: list[Any] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class CouplingIteration(ProgressEvent):
    """A sweep of the segregated loop of coupled physics (ADR 0018)."""

    name: ClassVar[str] = "coupling_iteration"
    iteration: int
    residual: float | None
    change: float | None
    study: str | None = None
    step: int | None = None
    physics: list[Any] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class StepEnd(ProgressEvent):
    """A step of a study is solved and its files written."""

    name: ClassVar[str] = "step_end"
    study: str
    step: int
    files: list[Any]


@dataclass(frozen=True, slots=True, kw_only=True)
class RunWarning(ProgressEvent):
    """Something legal but suspicious; the run goes on (``location``: key path in the model)."""

    name: ClassVar[str] = "warning"
    message: str
    location: list[Any] | None = None
    line: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RunError(ProgressEvent):
    """A problem that stops the run (validation, meshing or solving)."""

    name: ClassVar[str] = "error"
    message: str
    location: list[Any] | None = None
    line: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Done(ProgressEvent):
    """Last event of a run (``manifest``) or a sweep (``summary``: ``sweep.json``)."""

    name: ClassVar[str] = "done"
    ok: bool
    output_dir: str | None
    manifest: str | None = None
    summary: str | None = None
    elapsed: float | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class SweepStart(ProgressEvent):
    """The sweep and every point validated; points are about to be solved."""

    name: ClassVar[str] = "sweep_start"
    points: int
    pending: int
    output_dir: str


@dataclass(frozen=True, slots=True, kw_only=True)
class PointStart(ProgressEvent):
    """A point of a sweep starts (``parameters``: SI ``value`` and ``unit`` by name)."""

    name: ClassVar[str] = "point_start"
    needs_point: ClassVar[bool] = True
    points: int
    folder: str
    parameters: dict[str, Any]


@dataclass(frozen=True, slots=True, kw_only=True)
class PointEnd(ProgressEvent):
    """A point of a sweep ended: ``status`` ``done``, ``skipped`` or ``failed``."""

    name: ClassVar[str] = "point_end"
    needs_point: ClassVar[bool] = True
    points: int
    folder: str
    parameters: dict[str, Any]
    status: str
    problems: list[Any] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class UnknownEvent(ProgressEvent):
    """An event of this version the reader does not know (a newer engine): shown, not an error."""

    event: str


@dataclass(frozen=True, slots=True, kw_only=True)
class InvalidEvent(ProgressEvent):
    """A line that claims to be an event but cannot be trusted: another version, bad fields."""

    event: str
    problem: str


EVENT_TYPES: Final[Mapping[str, type[ProgressEvent]]] = {
    cls.name: cls
    for cls in (
        Start,
        Validated,
        MeshStart,
        MeshEnd,
        StepStart,
        TimeStep,
        NewtonIteration,
        CouplingIteration,
        StepEnd,
        RunWarning,
        RunError,
        Done,
        SweepStart,
        PointStart,
        PointEnd,
    )
}
"""The event classes of version :data:`PROGRESS_VERSION`, by event name."""

_COMMON = frozenset(("progress", "event", "elapsed_s", "point", "raw"))
"""Names handled for every event (``raw`` is not a field of the line)."""


@dataclass(frozen=True, slots=True)
class FieldSpec:
    """A field of an event, as the reader checks it.

    Parameters
    ----------
    name : str
        Its name in the line.
    types : tuple of str
        JSON types allowed (``string``, ``integer``, ``number``, ``boolean``,
        ``array``, ``object``, ``null``).
    required : bool
        Whether every line of the event has it.
    """

    name: str
    types: tuple[str, ...]
    required: bool


_JSON_TYPES: Final[Mapping[Any, str]] = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
    list: "array",
    dict: "object",
    type(None): "null",
}


def _json_types(hint: Any) -> tuple[str, ...]:
    origin = typing.get_origin(hint)
    if origin in (typing.Union, types.UnionType):
        return tuple(name for arg in typing.get_args(hint) for name in _json_types(arg))
    return (_JSON_TYPES[origin if origin is not None else hint],)


def event_fields(cls: type[ProgressEvent]) -> tuple[FieldSpec, ...]:
    """Return the fields of an event class, without the common ones, as the reader checks them.

    A field with a default is optional; its type is read from the annotation.
    """
    hints = typing.get_type_hints(cls)
    return tuple(
        FieldSpec(
            item.name,
            _json_types(hints[item.name]),
            item.default is MISSING and item.default_factory is MISSING,
        )
        for item in fields(cls)
        if item.name not in _COMMON
    )


_FIELDS: Final[Mapping[str, tuple[FieldSpec, ...]]] = {
    name: event_fields(cls) for name, cls in EVENT_TYPES.items()
}


def _has_type(value: Any, names: tuple[str, ...]) -> bool:
    for name in names:
        if name == "null" and value is None:
            return True
        if name == "boolean" and isinstance(value, bool):
            return True
        if isinstance(value, bool):
            continue  # JSON true is not a number
        if name == "integer" and isinstance(value, int):
            return True
        if name == "number" and isinstance(value, int | float) and math.isfinite(value):
            return True
        if name == "string" and isinstance(value, str):
            return True
        if name == "array" and isinstance(value, list):
            return True
        if name == "object" and isinstance(value, dict):
            return True
    return False


def _invalid(data: Mapping[str, Any], event: str, problem: str) -> InvalidEvent:
    elapsed: Any = data.get("elapsed_s")
    ok = isinstance(elapsed, int | float) and not isinstance(elapsed, bool)
    return InvalidEvent(
        elapsed_s=float(elapsed) if ok else 0.0, raw=dict(data), event=event, problem=problem
    )


def parse_event(data: Mapping[str, Any]) -> ProgressEvent:
    """Check a decoded line and return its event.

    Parameters
    ----------
    data : mapping
        A decoded line with a ``progress`` field.

    Returns
    -------
    ProgressEvent
        The typed event; :class:`UnknownEvent` for an event this reader does
        not know; :class:`InvalidEvent` when the version differs or a field is
        missing or of the wrong type.
    """
    event = data.get("event")
    name = event if isinstance(event, str) else repr(event)
    version = data.get("progress")
    if version != PROGRESS_VERSION or isinstance(version, bool):
        return _invalid(
            data, name, f"progress version {version!r}; this reader knows {PROGRESS_VERSION}"
        )
    if not isinstance(event, str):
        return _invalid(data, name, "'event' must be a string")
    elapsed: Any = data.get("elapsed_s")
    if not _has_type(elapsed, ("number",)):
        return _invalid(data, name, f"'elapsed_s' must be a number, got {elapsed!r}")
    point = data.get("point")
    if not _has_type(point, ("integer", "null")):
        return _invalid(data, name, f"'point' must be an integer, got {point!r}")
    common: dict[str, Any] = {"elapsed_s": float(elapsed), "point": point, "raw": dict(data)}
    cls = EVENT_TYPES.get(event)
    if cls is None:
        return UnknownEvent(event=event, **common)
    if cls.needs_point and point is None:
        return _invalid(data, event, "missing field 'point'")
    values: dict[str, Any] = {}
    for spec in _FIELDS[event]:
        if spec.name not in data:
            if spec.required:
                return _invalid(data, event, f"missing field {spec.name!r}")
            continue
        value = data[spec.name]
        if not _has_type(value, spec.types):
            wanted = " or ".join(spec.types)
            return _invalid(data, event, f"field {spec.name!r} must be {wanted}, got {value!r}")
        number = spec.types[0] == "number" and value is not None
        values[spec.name] = float(value) if number else value
    return cls(**common, **values)


def parse_line(line: str) -> ProgressEvent | None:
    """Return the event of one line of standard error, or ``None`` if it is not an event.

    Parameters
    ----------
    line : str
        A line, with or without its line end.

    Returns
    -------
    ProgressEvent or None
        ``None`` for anything that is not a JSON object with a ``progress``
        field (the engine's human messages, a line cut by a crash, a JSON
        line of another program); otherwise :func:`parse_event`.
    """
    text = line.strip()
    if not text.startswith("{"):
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict) or "progress" not in data:
        return None
    return parse_event(data)
