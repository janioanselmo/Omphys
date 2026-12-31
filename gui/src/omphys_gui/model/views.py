"""Views of the results with a name, kept in the model file (ADR 0076): no toolkit and no VTK.

A view is an entry of the model's ``views`` block, as the file writes it: a picture, a plot over
a line, a plot of the probes or a table. This module finds in a run's results what a view names
(:func:`find_field`, :func:`find_frame`), says so when it is not there
(:class:`ViewGoneError`), and makes the edits of the document. What the controls show is read and
set by :mod:`omphys_gui.view3d.results_views`.

Only what is not a default is written, so a view that follows the last instant of the only study
still does after a run with another duration.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.geometry import flow
from omphys_gui.model.language import later, tr
from omphys_gui.model.messages import field_words
from omphys_gui.model.plots import ProbeSeries, parse_point
from omphys_gui.model.results import ResultField, RunResults
from omphys_gui.model.units import convert, split_quantity

VIEWS = "views"
"""The block of the model file."""

View = Mapping[str, Any]
Point = tuple[float, float, float]

PICTURE, LINE, PROBES, TABLE = "picture", "line", "probes", "table"
AXES = "xyz"

LINE_POINTS = 201
"""Points along a line, unless the view says how many."""

SPEED = 10
"""Pictures per second of an animation, at most, unless the view says how many (ADR 0082)."""

TABLE_TITLES: Mapping[str, str] = {
    "boundary_quantities": later("Boundary quantities"),
    "region_quantities": later("Region quantities"),
    "modes": later("Modes"),
    "modal_masses": later("Effective modal mass"),
    "probes": later("Probes, last instant"),
}
"""The tables of a run by their names in the model file."""

_DEFAULTS: Mapping[str, Any] = {
    "arrows": False,
    "streamlines": False,
    "same_colours": False,
    "as_table": False,
    "points": LINE_POINTS,
    "pictures_per_second": SPEED,
}
_CLOSE = 5e-3
"""Two points of view that differ by less than this, in diagonals of the geometry, are one."""


class ViewGoneError(Exception):
    """The results do not have what a view shows; the message says what."""


@dataclass(frozen=True, slots=True)
class Instant:
    """Where a view is in the steps of a field.

    Parameters
    ----------
    index : int
        The place of the frame.
    note : str, optional
        What the user should know: the run has no such instant, and the closest one is shown.
    """

    index: int
    note: str = ""


# ---------------------------------------------------------------------- the results
def reference(results: RunResults, field: ResultField) -> dict[str, Any]:
    """Name a field as a view does: the study and the step only where they tell it from others."""
    alike = [f for f in results.fields if (f.physics, f.name) == (field.physics, field.name)]
    named: dict[str, Any] = {"field": field.name}
    if field.physics:
        named["physics"] = field.physics
    if len({f.study for f in alike}) > 1:
        named["study"] = field.study
    if len([f for f in alike if f.study == field.study]) > 1:
        named["step"] = field.step
    return named


def matches(view: View, physics: object, name: object, study: object, step: object) -> bool:
    """Whether a view names this field; what the view leaves out may be anything."""
    found = {"physics": physics, "field": name, "study": study, "step": step}
    return all(view.get(key) is None or view[key] == value for key, value in found.items())


def find_field(view: View, results: RunResults) -> int:
    """Return the place in ``results.fields`` of the field that a view shows.

    Raises
    ------
    ViewGoneError
        If the results do not have it.
    """
    for index, field in enumerate(results.fields):
        if matches(view, field.physics, field.name, field.study, field.step):
            return index
    raise ViewGoneError(missing_field(view))


def missing_field(view: View) -> str:
    """Say that the results do not have the field of a view."""
    where = [str(view[k]) for k in ("physics", "study") if view.get(k) is not None]
    if view.get("step") is not None:
        where.append(tr("step {0}").format(view["step"]))
    name = field_words(str(view.get("field")))
    if where:
        return tr("These results do not have {0} ({1}).").format(name, ", ".join(where))
    return tr("These results do not have {0}.").format(name)


def component_of(view: View) -> int | None:
    """Return the place of the component that a view shows; ``None`` for the magnitude."""
    axis = view.get("component")
    return AXES.index(axis) if isinstance(axis, str) and axis in tuple(AXES) else None


def find_frame(view: View, field: ResultField) -> Instant:
    """Return the instant or the mode of a field that a view shows.

    Raises
    ------
    ViewGoneError
        If the run has no such mode, or the time cannot be read.
    """
    if field.modes:
        wanted = view.get("mode")
        if wanted is None:
            return Instant(0)
        for index, frame in enumerate(field.frames):
            if frame.value == wanted:
                return Instant(index)
        raise ViewGoneError(tr("These results do not have mode {0}.").format(wanted))
    return find_time(view, [frame.value for frame in field.frames])


def find_time(view: View, times: Sequence[float]) -> Instant:
    """Return the instant of a run nearest to the time of a view: the last one without a time.

    Raises
    ------
    ViewGoneError
        If the time cannot be read.
    """
    last = len(times) - 1
    written = view.get("time")
    if written is None:
        return Instant(last)
    split = split_quantity(written)
    value = None if split is None else convert(split.number, split.unit or "s", "s")
    if value is None:
        raise ViewGoneError(tr("{0} is not a time: write it as 60 s").format(written))
    wanted = float(value)
    index = min(range(len(times)), key=lambda i: abs(times[i] - wanted))
    size = max(abs(t) for t in times)
    if abs(times[index] - wanted) <= 1e-6 * size:
        return Instant(index)
    note = tr("The run has no result at {0}: this is the closest, {1:.6g} s.")
    return Instant(index, note.format(written, times[index]))


def instant_of(field: ResultField, index: int) -> dict[str, Any]:
    """Write an instant or a mode as a view does: nothing for the last instant or mode 1."""
    frame = field.frames[index]
    if field.modes:
        return {} if index == 0 else {"mode": int(frame.value)}
    return time_of([f.value for f in field.frames], index)


def time_of(times: Sequence[float], index: int) -> dict[str, Any]:
    """Write one of several instants as a view does: nothing for the last."""
    return {} if index == len(times) - 1 else {"time": f"{times[index]:.12g} s"}


def line_ends(view: View, bounds: Sequence[float]) -> tuple[Point, Point]:
    """Return the ends of the line of a view, in m.

    Parameters
    ----------
    view : mapping
        A plot over a line: ``along`` an axis, or ``from`` a point ``to`` another.
    bounds : sequence of float
        The box of the geometry: least and greatest x, y and z, in m.

    Raises
    ------
    ResultsError
        If an end cannot be read.
    """
    if view.get("along"):
        ends = axis_ends(bounds, AXES.index(view["along"]))
        if ends is None:
            raise ViewGoneError(tr("The geometry has no length along {0}.").format(view["along"]))
        return ends
    start, end = (parse_point(", ".join(map(str, view[key]))) for key in ("from", "to"))
    return start, end


def axis_ends(bounds: Sequence[float], axis: int) -> tuple[Point, Point] | None:
    """Return the line along an axis through the middle of a box; ``None`` if it is flat there."""
    box = [round(float(b), 12) + 0.0 for b in bounds]
    if box[2 * axis] >= box[2 * axis + 1]:
        return None
    middle = [(box[2 * a] + box[2 * a + 1]) / 2 for a in range(3)]
    start, end = list(middle), list(middle)
    start[axis], end[axis] = box[2 * axis], box[2 * axis + 1]
    return (start[0], start[1], start[2]), (end[0], end[1], end[2])


def find_probes(view: View, series: Sequence[ProbeSeries]) -> int:
    """Return the place of the probes that a view plots.

    Raises
    ------
    ViewGoneError
        If the run does not have them.
    """
    place = component_of(view) or 0
    for index, one in enumerate(series):
        entry = one.entries[0]
        if (
            one.component == place
            and matches(view, *map(entry.get, ("physics", "field", "study", "step")))
            and view.get("probe") == (entry.get("probe") if one.line else None)
        ):
            return index
    if (probe := view.get("probe")) is not None:
        text = tr("These results do not have {0} along the probe {1}.")
        raise ViewGoneError(text.format(field_words(str(view.get("field"))), probe))
    raise ViewGoneError(tr("These results have no point probes of this field."))


# ---------------------------------------------------------------------- what a view says
def tidy(view: View) -> dict[str, Any]:
    """Return a view without what is a default, to write it or to compare it."""
    return {
        key: value
        for key, value in view.items()
        if value is not None and _DEFAULTS.get(key) != value
    }


def same(one: View, other: View, results: RunResults | None = None) -> bool:
    """Whether two views show the same; the points of view may differ by the rounding.

    With the results of a run, also where they say it otherwise: ``2 min`` and ``120 s``, or a
    field with and without its physics.
    """
    a, b = _spelled_out(one, results), _spelled_out(other, results)
    if a.get("type") == PROBES:
        for key in ("physics", "study", "step"):  # one that leaves it out takes the first
            if key not in a or key not in b:
                a.pop(key, None)
                b.pop(key, None)
    looks = a.pop("camera", None), b.pop("camera", None)
    if a.keys() != b.keys() or not all(_alike(a[key], b[key]) for key in a):
        return False
    if None in looks:
        return looks == (None, None)
    return all(
        math.dist(looks[0][key], looks[1][key]) <= _CLOSE for key in ("position", "target", "up")
    )


def _spelled_out(view: View, results: RunResults | None) -> dict[str, Any]:
    """Return a view with its defaults, numbers for its lengths and times, and its field named."""
    whole = tidy(view)
    if isinstance(cut := whole.get("cut"), Mapping):
        whole["cut"] = {"normal": "x", "position": 0.5, **cut}
    for key in ("from", "to"):
        if isinstance(whole.get(key), Sequence):
            place = [_number(value, "m") for value in whole[key]]
            whole[key] = place + [0.0] * (3 - len(place))
    if results is not None and whole.get("type") in (PICTURE, LINE):
        try:
            field = results.fields[find_field(whole, results)]
            instant = instant_of(field, find_frame(whole, field).index)
        except ViewGoneError:
            return whole
        for key in ("study", "step", "time", "mode"):
            whole.pop(key, None)
        whole |= reference(results, field) | instant
    if "time" in whole:
        whole["time"] = _number(whole["time"], "s")
    return whole


def _number(value: Any, unit: str) -> Any:
    split = split_quantity(value)
    number = None if split is None else convert(split.number, split.unit or unit, unit)
    return value if number is None else float(number)


def _alike(one: Any, other: Any) -> bool:
    if isinstance(one, Mapping) and isinstance(other, Mapping):
        return one.keys() == other.keys() and all(_alike(one[key], other[key]) for key in one)
    if isinstance(one, list) and isinstance(other, list):
        return len(one) == len(other) and all(map(_alike, one, other))
    if isinstance(one, bool) or isinstance(other, bool):
        return bool(one == other)
    if isinstance(one, int | float) and isinstance(other, int | float):
        return math.isclose(one, other, rel_tol=1e-9, abs_tol=1e-12)
    return bool(one == other)


def suggested_name(view: View) -> str:
    """Return a name for a view, made of what it shows."""
    kind = view.get("type")
    if kind == TABLE:
        return tr(TABLE_TITLES.get(str(view.get("table")), ""))
    words = field_words(str(view.get("field")))
    name = words[:1].upper() + words[1:]
    if view.get("component"):
        name += f" {view['component']}"
    if kind == LINE:
        name += ", " + (
            tr("along {0}").format(view["along"]) if view.get("along") else tr("over a line")
        )
    elif kind == PROBES:
        name += ", " + (str(view["probe"]) if view.get("probe") else tr("point probes"))
    elif isinstance(cut := view.get("cut"), Mapping):
        name += ", " + cut_words(cut)
    if view.get("streamlines"):
        name += ", " + tr("streamlines")
    if view.get("equal_values"):
        name += ", " + tr("equal values")
    if view.get("mode"):
        name += ", " + tr("mode {0}").format(view["mode"])
    if view.get("time"):
        name += f", {view['time']}"
    return name


def cut_words(cut: View) -> str:
    """Say how a cut is: ``clip in x``."""
    text = tr("clip in {0}") if cut.get("type") == "clip" else tr("slice in {0}")
    return text.format(cut.get("normal", "x"))


def described(view: View) -> tuple[str, ...]:
    """Say what a view shows, a line for each thing."""
    kind = view.get("type")
    if kind == TABLE:
        return (tr("Table: {0}").format(tr(TABLE_TITLES.get(str(view.get("table")), ""))),)
    title = {
        PICTURE: tr("Picture: {0}"),
        LINE: tr("Plot over a line: {0}"),
        PROBES: tr("Plot of the probes: {0}"),
    }.get(str(kind), "{0}")
    name = field_words(str(view.get("field")))
    lines = [title.format(f"{name} {view['component']}" if view.get("component") else name)]
    if view.get("mode"):
        lines.append(tr("Mode {0}").format(view["mode"]))
    elif view.get("time"):
        lines.append(tr("At {0}").format(view["time"]))
    if kind == LINE:
        if view.get("along"):
            lines.append(tr("Along {0}, through the middle").format(view["along"]))
        else:
            ends = (", ".join(map(str, view.get(key) or ())) for key in ("from", "to"))
            lines.append(tr("From {0} to {1}").format(*ends))
    if kind == PROBES:
        lines.append(str(view["probe"]) if view.get("probe") else tr("At the point probes"))
    if isinstance(cut := view.get("cut"), Mapping):
        words = cut_words(cut)
        share = round(100 * float(cut.get("position", 0.5)))
        lines.append(f"{words[:1].upper()}{words[1:]}, {share} %")
    if view.get("deformed") is not None:
        lines.append(tr("Deformed, {0:g} times").format(view["deformed"]))
    if view.get("arrows"):
        lines.append(tr("With arrows"))
    if view.get("streamlines"):
        lines.append(tr("With streamlines"))
    if view.get("equal_values"):
        lines.append(tr("With {0} equal values").format(view["equal_values"]))
    if view.get("same_colours"):
        lines.append(tr("Same colours at all steps"))
    if view.get("pictures_per_second"):
        lines.append(tr("Animation: {0} per second").format(view["pictures_per_second"]))
    return tuple(lines)


# ---------------------------------------------------------------------- the document
def is_view(path: KeyPath | None) -> bool:
    """Whether a key path is that of a view."""
    return path is not None and len(path) == 2 and path[0] == VIEWS


def names(data: Any) -> tuple[str, ...]:
    """Return the names of the views of a model, in their order."""
    block = data.get(VIEWS) if isinstance(data, Mapping) else None
    return tuple(map(str, block)) if isinstance(block, Mapping) else ()


def free_name(taken: Iterable[str], base: str) -> str:
    """Return a name that no view has: ``base``, or ``base (2)``, ``base (3)``..."""
    used, name, number = set(taken), base, 1
    while name in used:
        number += 1
        name = f"{base} ({number})"
    return name


def add(document: ModelDocument, name: str, view: View) -> KeyPath:
    """Write a new view after the others; return its place.

    Raises
    ------
    DocumentError
        If the name is empty or taken.
    """
    path = VIEWS, _checked(document, name)
    document.set_value(path, written(view))
    return path


def replace(document: ModelDocument, path: KeyPath, view: View) -> KeyPath:
    """Write another content in a view, which keeps its name and its place."""
    document.set_value(path, written(view))
    return path


def duplicate(document: ModelDocument, path: KeyPath) -> KeyPath:
    """Write a copy of a view right after it; return its place."""
    taken = names(document.data)
    name = free_name(taken, str(path[-1]))
    copied = add(document, name, plain(document.value(path)))
    last = len(taken)
    document.move(copied, taken.index(str(path[-1])) + 1 - last)
    return copied


def rename(document: ModelDocument, path: KeyPath, name: str) -> KeyPath:
    """Give a view another name, which may have any letters and spaces.

    Raises
    ------
    DocumentError
        If the name is empty or taken.
    """
    if name.strip() == path[-1]:
        return path
    key = _checked(document, name)
    document.rename(path, key)
    return VIEWS, key


def follow(document: ModelDocument, key: str, old: str, new: str) -> None:
    """Make the views that name a study or a probe name it as it is called now."""
    for name in names(document.data):
        if document.value((VIEWS, name, key)) == old:
            document.set_value((VIEWS, name, key), new)


def written(view: View) -> CommentedMap:
    """Return a view as the file has it: a key on each line, each of its parts on one."""
    return CommentedMap((key, flow(copy.deepcopy(value))) for key, value in tidy(view).items())


def _checked(document: ModelDocument, name: str) -> str:
    text = " ".join(name.split())
    if not text:
        raise DocumentError(tr("a view needs a name"))
    if text in names(document.data):
        raise DocumentError(tr("there is a view called {0} already").format(text))
    # Quoted unless it is plainly a text: YAML reads yes, 12 or 1:30 as other values.
    letters = text.replace(" ", "").replace(",", "")
    return text if letters.isalpha() and len(letters) > 5 else DoubleQuotedScalarString(text)


def plain(value: Any) -> Any:
    """Return a copy of a value of the document as maps and lists of its own."""
    if isinstance(value, Mapping):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, str):
        return [plain(item) for item in value]
    return value
