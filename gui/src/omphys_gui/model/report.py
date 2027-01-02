"""The report of a run, in one click (ADR 0047): what it says, and the process that writes it.

:func:`write_report` runs :mod:`omphys_gui.view3d.report_job` in a Python process of its own, as
the video does: the pictures of a large run take time, and the window must go on. This module has
what needs neither a toolkit nor VTK: what to report (:class:`ReportJob`), which views
(:func:`views_to_show`) and the texts made from the run's manifest.

The report describes the model *as it was run*, which the manifest keeps (``model.content``), and
says so at the top when the model open in the window is not that one any more. It may go to
someone else, so it holds only what is asked for: no folder, no name of a user or of a machine
(:class:`~omphys.interfaces.private.Private`).
"""

from __future__ import annotations

import json
import re
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, fields, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from omphys.interfaces.private import Private, without_library
from omphys_gui.model import views
from omphys_gui.model.document import DocumentError, ModelDocument
from omphys_gui.model.graphics import PROBE_TIMEOUT_S, start_graphics_check
from omphys_gui.model.language import ENGLISH, current, tr
from omphys_gui.model.library import property_title
from omphys_gui.model.messages import field_words, in_language
from omphys_gui.model.plots import Table
from omphys_gui.model.report_words import as_written, number_words, unit_words
from omphys_gui.model.results import ResultField, RunResults, TypeTitles
from omphys_gui.model.safe_write import write_whole
from omphys_gui.model.shown_units import SI, Scale, ShownUnits
from omphys_gui.model.unit_table import System
from omphys_gui.model.video import Ended, python_job, remove_folder, run_job
from omphys_runner.process import Cancellation

MOST_FIELDS = 6
"""Fields drawn at most when the model has no saved view."""

MOST_ROWS = 40
"""Rows of a table in the report at most."""


@dataclass(frozen=True, slots=True)
class ReportJob:
    """What to report and where to write it, as plain values (it goes to the process as JSON).

    Parameters
    ----------
    results : str
        The run's results folder.
    target : str
        The file to write, ``.html``.
    text : str
        The model open in the window (YAML), whose saved views are shown.
    folder : str
        The model's folder, where its geometry files and materials are.
    shown : mapping or None, optional
        What the window shows now, as a view: used when the model has no saved view.
    no_pictures : str, optional
        Why this machine cannot draw; empty when it can.
    units : tuple of (str, str, str), optional
        The units chosen in the window, as :attr:`.ShownUnits.chosen` gives them.
    system : str, optional
        The :class:`.System` of the units that nobody chose.
    """

    results: str
    target: str
    text: str
    folder: str
    shown: Mapping[str, Any] | None = None
    no_pictures: str = ""
    units: tuple[tuple[str, str, str], ...] = ()
    system: str = System.EVERYDAY.value

    def to_json(self) -> str:
        """Return the job as JSON."""
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, text: str) -> ReportJob:
        """Read a job written by :meth:`to_json`."""
        data = json.loads(text)
        data["units"] = tuple(map(tuple, data["units"]))
        return cls(**{item.name: data[item.name] for item in fields(cls)})


@dataclass(frozen=True, slots=True)
class ReportOutcome:
    """How it ended.

    Parameters
    ----------
    target : Path
        The report.
    problem : str, optional
        Why nothing was written; empty when it was, or when it was cancelled.
    cancelled : bool, optional
        Whether it was cancelled.
    notes : tuple of str, optional
        What the user should know, and the report does not say.
    log : tuple of str, optional
        What went wrong while drawing or writing, as the program said it: for the log of the
        window, never for the report.
    """

    target: Path
    problem: str = ""
    cancelled: bool = False
    notes: tuple[str, ...] = ()
    log: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        """Whether the report is there."""
        return not self.problem and not self.cancelled


def proposed_name(results: RunResults) -> str:
    """Return the name of the file proposed for the report of a run."""
    name = re.sub(r"[^\w.-]+", "_", results.model).strip("._") or "model"
    return f"{name}_{tr('report')}.html"


def write_report(
    job: ReportJob,
    on_progress: Callable[[str, int, int], None] = lambda *_: None,
    cancellation: Cancellation | None = None,
) -> ReportOutcome:
    """Write a report in a process of its own; blocks until it ends.

    The file is written in the temporary folder and put in its place when it is complete, so a
    report that is cancelled or fails leaves the one that was there before.

    A machine that cannot draw gets the report without the pictures of the fields: the OpenGL
    check is asked first, and if the process fails with pictures all the same, it runs once more
    without them. Why it could not draw is in the outcome's ``log``.

    Parameters
    ----------
    job : ReportJob
        What to write. An existing file is replaced.
    on_progress : callable, optional
        Called with the phase (``model``, ``geometry``, ``views`` or ``writing``), how many are
        done and how many there are.
    cancellation : Cancellation, optional
        Stops it when cancelled.

    Returns
    -------
    ReportOutcome
        Never raises for what goes wrong on the way: ``problem`` says it.
    """
    target = Path(job.target)
    work = Path(tempfile.mkdtemp(prefix="omphys-report-"))
    log: list[str] = []
    try:
        job_file, output = work / "job.json", work / "report.html"
        command = python_job("omphys_gui.view3d.report_job", job_file, output)
        if not job.no_pictures and (why := _cannot_draw(cancellation)):
            log.append(not_drawn(why))
            job = replace(job, no_pictures=no_drawing())
        job_file.write_text(job.to_json(), encoding="utf-8")
        ended = run_job(command, on_progress, cancellation)
        if ended.problem and not ended.cancelled and not job.no_pictures:
            log.append(not_drawn(ended.problem))
            job = replace(job, no_pictures=no_drawing())
            job_file.write_text(job.to_json(), encoding="utf-8")
            output.unlink(missing_ok=True)
            ended = run_job(command, on_progress, cancellation)
        if ended.cancelled:
            return ReportOutcome(target, cancelled=True)
        if ended.problem or not output.is_file():
            if ended.problem:
                log.append(tr("not written: {0}").format(ended.problem))
            return ReportOutcome(target, problem=_reason(ended), log=tuple(log))
        write_whole(target, output.read_bytes())
        notes = tuple(ended.said.get("notes", ()))
        if job.no_pictures:
            notes = (
                tr("This computer could not draw the pictures of the fields: it has no pictures."),
                *notes,
            )
        return ReportOutcome(target, notes=notes, log=tuple(log))
    except OSError as error:
        why = error.strerror or str(error)
        problem = tr("cannot write {0}: {1}").format(target.name, why)
        return ReportOutcome(target, problem=problem, log=tuple(log))
    finally:
        remove_folder(work)


def no_drawing() -> str:
    """Return what the report says in place of a picture that this machine cannot draw."""
    return tr("The computer that wrote this report cannot draw pictures of the fields.")


def not_drawn(why: str) -> str:
    """Return what the log says of a report that got no pictures."""
    return tr("the pictures could not be drawn: {0}").format(why)


def _cannot_draw(cancellation: Cancellation | None) -> str:
    """Ask the OpenGL check of this process, waiting unless the user cancels; empty if it can."""
    answer = start_graphics_check()
    give_up = time.monotonic() + PROBE_TIMEOUT_S
    while time.monotonic() < give_up:
        if cancellation is not None and cancellation.cancelled:
            return ""  # nothing is drawn: the job stops at once
        try:
            check = answer.result(timeout=0.1)
        except TimeoutError:
            continue
        return "" if check.ok else check.reason or tr("OpenGL not reported")
    return tr("the OpenGL test did not answer")


def _reason(ended: Ended) -> str:
    """Return why there is no report: what the job said, never the noise of a library."""
    if "problem" in ended.said:
        return str(ended.said["problem"])
    if not ended.problem:
        return tr("nothing was written")
    return tr("the program that writes the report stopped before the end")


# ---------------------------------------------------------------------- the model of the run
@dataclass(frozen=True, slots=True)
class RunModel:
    """The model that gave some results, and how it stands to the one open in the window.

    Parameters
    ----------
    data : mapping or None
        The model as it was run, with its parameters resolved; ``None`` where the run did not
        keep it (Omphys 1.5.0 and older) and the one open is another by now.
    told : mapping or None
        The same, to be read: with the units and the names that the user wrote, where known.
    changed : bool
        Whether the model of this name was changed after the run.
    other : bool
        Whether the model open is another one, by its name.
    """

    data: Mapping[str, Any] | None
    told: Mapping[str, Any] | None = None
    changed: bool = False
    other: bool = False


def _open(text: str) -> ModelDocument | None:
    try:
        return ModelDocument(text) if text.strip() else None
    except DocumentError:
        return None


def model_of_run(manifest: Mapping[str, Any], text: str, folder: Path) -> RunModel:
    """Find the model that a run solved: what the run kept of it, or the one open if it is it."""
    from omphys.interfaces.api import validate_text
    from omphys.interfaces.report import made_by

    run = _map(manifest.get("model"))
    kept = run.get("content")
    document = _open(text)
    name = _map(document.data).get("name") if document is not None else None
    if document is not None and views.names(document.data):
        document.remove((views.VIEWS,))  # one written wrong does not make another model
    report = validate_text(document.text, folder) if document is not None else None
    same = report is not None and made_by(manifest, report)
    other = not same and name != run.get("name")
    # With other values for its parameters, only the run's own copy tells what it solved.
    exactly = report is not None and made_by(manifest, report, exactly=True)
    opened = _map(report.data) if report is not None and exactly else None
    data = kept if isinstance(kept, Mapping) else opened
    told = data
    if data is not None and same and report is not None:
        told = as_written(data, report.source)
    return RunModel(data, told, changed=not same and not other, other=other)


# ---------------------------------------------------------------------- which views
@dataclass(frozen=True, slots=True)
class Shown:
    """A view to put in the report.

    Parameters
    ----------
    name : str
        Its heading.
    view : object
        What it shows, as the model file writes it.
    automatic : bool, optional
        Whether nobody chose it: a mode shape then gets a scale of its own.
    """

    name: str
    view: Any
    automatic: bool = False


def saved_views(text: str) -> tuple[Shown, ...]:
    """Return the saved views of a model, in their order."""
    document = _open(text)
    block = _map(document.data).get(views.VIEWS) if document is not None else None
    if not isinstance(block, Mapping):
        return ()
    return tuple(Shown(str(name), views.plain(view)) for name, view in block.items())


def views_to_show(
    text: str, results: RunResults, shown: Mapping[str, Any] | None
) -> tuple[Shown, ...]:
    """Return the views of the report: the saved ones, else what the window shows and each field.

    Without saved views, each field of the run is drawn once, at its last instant and in its last
    step, up to :data:`MOST_FIELDS` of them; the one on the screen comes first, as it is there.
    """
    saved = saved_views(text)
    if saved:
        return saved
    found = [Shown(views.suggested_name(shown), dict(shown))] if shown is not None else []
    done = set()
    if shown is not None and shown.get("type") == views.PICTURE:
        done.add((shown.get("physics"), shown.get("field")))
    last: dict[tuple[str, str], ResultField] = {(f.physics, f.name): f for f in results.fields}
    names = [name for _, name in last]
    for (physics, name), field in last.items():
        if (physics, name) in done:
            continue
        view = {"type": views.PICTURE, **views.reference(results, field)}
        title = views.suggested_name(view)
        if names.count(name) > 1:
            title += f" ({physics})"
        found.append(Shown(title, view, automatic=True))
    return tuple(found[:MOST_FIELDS])


# ---------------------------------------------------------------------- texts
MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]


def day_and_time(moment: datetime, *, zone: bool = False) -> str:
    """Write a date and an hour as the language of the interface does."""
    if current() == ENGLISH:
        day = f"{moment.day} {MONTHS[moment.month - 1]} {moment.year}"
    else:
        day = f"{moment:%d/%m/%Y}"
    return f"{day}, {moment:%H:%M}" + (f" (UTC{moment:%z})" if zone else "")


def run_time(manifest: Mapping[str, Any]) -> str:
    """Return when a run ended, in the time of this machine; empty if it does not say."""
    try:
        moment = datetime.fromisoformat(str(manifest.get("finished")))
    except ValueError:
        return ""
    return day_and_time(moment.astimezone())


def physics_title(results: RunResults, name: str, titles: TypeTitles) -> str:
    """Return what a physics of a run is (``Laminar flow``), with its name if two are the same."""
    known = _map(results.manifest.get("physics"))
    title = titles({"physics": known}, ("physics", name)) or name
    kind = _map(known.get(name)).get("type")
    alike = sum(_map(entry).get("type") == kind for entry in known.values())
    return f"{title} ({name})" if alike > 1 else title


def printed(table: Table, results: RunResults, titles: TypeTitles) -> Table:
    """Return a table of a run as it is read: words for names, six digits, no idle column.

    The columns that tell the study, the step and the physics are left out where every row has
    the same.
    """
    kept = [
        place
        for place, name in enumerate(table.header)
        if name not in ("study", "step", "physics") or len({row[place] for row in table.rows}) > 1
    ]
    labels = table.labels or table.header
    ends = [table.header.index(n) for n in ("minimum", "maximum") if n in table.header]
    lines = [list(row) for row in table.rows]
    for line in lines if len(ends) == 2 else ():
        line[ends[0]], line[ends[1]] = _range(line[ends[0]], line[ends[1]])

    def cell(place: int, value: Any) -> str:
        name = table.header[place]
        if value is None or value != value:
            return ""
        if isinstance(value, bool):
            return tr("Yes") if value else tr("No")
        if isinstance(value, int | float):
            return number_words(value)
        text = str(value)
        if name == "physics":
            return physics_title(results, text, titles)
        if name.endswith("unit"):
            return unit_words(text)
        if name in table.names:
            return _capital(table.names[name].get(text, text).replace("_", " "))
        return table.words.get(text, text)

    return Table(
        table.title,
        tuple(_capital(_printed_label(labels[place])) for place in kept),
        tuple(tuple(cell(place, line[place]) for place in kept) for line in lines),
        key=table.key,
    )


def _capital(text: str) -> str:
    """Return a text with a capital at its start, unless it starts with a symbol (``x``)."""
    return text if len(text) < 2 or text[1] == " " else text[:1].upper() + text[1:]


def _printed_label(label: str) -> str:
    """Return the name of a column with its unit, ``x [m^2]``, as it is printed."""
    return re.sub(r"\[([^\]]+)\]", lambda unit: f"({unit_words(unit[1])})", label)


def shortened(rows: Sequence[Any], most: int = MOST_ROWS) -> tuple[tuple[Any, ...], str]:
    """Return at most ``most`` rows, evenly chosen with both ends, and a line that says so."""
    if len(rows) <= most:
        return tuple(rows), ""
    last = len(rows) - 1
    chosen = tuple(rows[round(place * last / (most - 1))] for place in range(most))
    return chosen, tr("{0} of the {1} rows, evenly chosen.").format(most, len(rows))


def ranges_table(
    results: RunResults, titles: TypeTitles, units: ShownUnits | None = None
) -> Table | None:
    """Return the least and the greatest value of each field, at the last instant of its step.

    In the units that ``units`` gives the fields, else in SI.
    """
    entries = [e for e in results.manifest.get("fields") or () if isinstance(e, Mapping)]
    if not entries:
        return None
    several = len({e.get("physics") for e in entries}) > 1
    steps = {(e.get("study"), e.get("step")) for e in entries}
    rows = []
    for entry in entries:
        name = field_words(str(entry.get("name")))
        components = any(f.vector for f in results.fields if f.name == entry.get("name"))
        row = [tr("{0}, components").format(_capital(name)) if components else _capital(name)]
        if several:
            row.append(physics_title(results, str(entry.get("physics")), titles))
        if len(steps) > 1:
            row.append(f"{entry.get('study')}, {entry.get('step')}")
        unit = str(entry.get("unit") or "")
        place = str(entry.get("physics")), str(entry.get("name"))
        shown = units.of(*place, unit) if units is not None else SI
        for value in _range(entry.get("min"), entry.get("max")):
            known = isinstance(value, int | float)
            row.append(number_words(shown.value(value)) if known else "")
        rows.append((*row, unit_words(shown.label(unit))))
    header = [tr("Field")]
    header += [tr("Physics")] if several else []
    header += [tr("Study, step")] if len(steps) > 1 else []
    header += [tr("Minimum"), tr("Maximum"), tr("Unit")]
    return Table(tr("Range of each field, at the last instant"), tuple(header), tuple(rows))


def _range(low: Any, high: Any) -> tuple[Any, Any]:
    """Return two ends, with 0 for one that is only round-off beside the other."""
    if not all(isinstance(end, int | float) for end in (low, high)):
        return low, high
    size = max(abs(low), abs(high))
    return tuple(0.0 if abs(end) <= 1e-12 * size else end for end in (low, high))  # type: ignore[return-value]


def field_warnings(
    manifest: Mapping[str, Any], field: ResultField | None, units: ShownUnits | None = None
) -> tuple[str, ...]:
    """Say where a field left the range in which the data of a material is known.

    Parameters
    ----------
    manifest : mapping
        The run's.
    field : ResultField or None
        The field; ``None`` for all of them.
    units : ShownUnits, optional
        The units to say it in; SI when omitted.
    """
    found = []
    for entry in manifest.get("warnings") or ():
        if not isinstance(entry, Mapping):
            continue
        ours = field is None or all(
            entry.get(key) in (None, own)
            for key, own in (
                ("physics", field.physics),
                ("field", field.name),
                ("study", field.study),
                ("step", field.step),
            )
        )
        if not ours:
            continue
        if entry.get("kind") in ("below_minimum", "above_maximum"):
            found.append(_property_words(entry))
            continue
        unit = str(entry.get("unit") or "")
        place = str(entry.get("physics")), str(entry.get("field"))
        shown = units.of(*place, unit) if units is not None else SI
        unit = unit_words(shown.label(unit))
        reached = _ends(entry.get("range_of_field"), shown)
        known = _ends(entry.get("range_of_table") or entry.get("valid_for"), shown)
        one = tr("{0} goes from {1} to {2} {3} in {4}, but {5} of {6} is known only at {7} {3}.")
        many = tr(
            "{0} goes from {1} to {2} {3} in {4}, outside the range where {5} of {6} is known "
            "({7} to {8} {3})."
        )
        text = (one if known[0] == known[1] else many).format(
            _capital(field_words(str(entry.get("field")))),
            *reached,
            unit,
            ", ".join(map(str, entry.get("regions") or ())) or "-",
            _inside(property_title(str(entry.get("property")))),
            without_library(str(entry.get("material") or entry.get("coupling") or "-")),
            *known,
        )
        if entry.get("kind") == "extrapolated":
            text += " " + tr("Beyond it the last value of the table was used.")
        found.append(text)
    return tuple(dict.fromkeys(found))


def _property_words(entry: Mapping[str, Any]) -> str:
    """Say that a property given by an expression left the values that it may have."""
    unit = unit_words(str(entry.get("unit") or ""))
    name, _, part = str(entry.get("property")).partition("[")
    title = _inside(property_title(name))
    if part:  # one of the principal values
        title += f" ({part.rstrip(']')})"
    high = entry.get("kind") == "above_maximum"
    keys = ("highest", "greatest_allowed") if high else ("lowest", "least_allowed")
    given = (entry.get(key) for key in keys)
    reached, bound = (
        f"{number_words(value) if isinstance(value, int | float) else '?'} {unit}".rstrip()
        for value in given
    )
    fell = tr(
        "The {0} falls to {1} in {2}, and it may not be less than {3}: with such a value the "
        "equations may have another solution, and this one may be wrong."
    )
    rose = tr(
        "The {0} rises to {1} in {2}, and it may not be more than {3}: with such a value the "
        "equations may have another solution, and this one may be wrong."
    )
    places = entry.get("regions") or entry.get("boundaries") or ()
    text = (rose if high else fell).format(
        title, reached, ", ".join(map(str, places)) or "-", bound
    )
    if isinstance(time := entry.get("time_s"), int | float):
        at = tr("The highest value is at {0} s.") if high else tr("The lowest value is at {0} s.")
        text += " " + at.format(number_words(time))
    return text


def _inside(title: str) -> str:
    """Return a title as it is written inside a sentence; the name of a person stays."""
    return title if "'" in title.split(" ")[0] else title[:1].lower() + title[1:]


def _ends(value: Any, shown: Scale) -> tuple[str, str]:
    if isinstance(value, Sequence) and len(value) == 2 and None not in value:
        return number_words(shown.value(value[0])), number_words(shown.value(value[1]))
    return "?", "?"


def mesh_words(manifest: Mapping[str, Any], level: str = "") -> str:
    """Say the size of the mesh, the degree of its elements and the level it was asked with."""
    mesh = _map(manifest.get("mesh"))
    physics = _map(manifest.get("physics")).values()
    given = (_map(_map(entry).get("discretization")).get("degree") for entry in physics)
    degrees = sorted({degree for degree in given if isinstance(degree, int)})
    text = tr("{0} cells and {1} vertices.").format(mesh.get("cells"), mesh.get("vertices"))
    if degrees:
        text += " " + tr("Elements of degree {0}.").format(", ".join(map(str, degrees)))
    if level:
        text += " " + tr("Level: {0}.").format(level)
    return text


def checks(
    manifest: Mapping[str, Any], private: Private, units: ShownUnits | None = None
) -> tuple[tuple[str, ...], list[str]]:
    """Return what the run checked and found right, and what the reader should be warned of."""
    engine = _map(manifest.get("engine"))
    good = [tr("The model was checked before the run and had no error.")]
    bad = []
    quality = _map(_map(manifest.get("mesh")).get("quality"))
    if isinstance(sicn := quality.get("sicn"), Mapping) and "min" in sicn:
        least, below = number_words(round(sicn["min"], 2)), int(quality.get("below_threshold", 0))
        if below:
            bad.append(
                tr(
                    "{0} of the {1} cells of the mesh are badly shaped (quality under {2}, where "
                    "1 is ideal): the results near them may be inaccurate."
                ).format(below, quality.get("elements"), quality.get("threshold"))
            )
        else:
            good.append(
                tr(
                    "The worst cell of the mesh has a quality of {0} (1 is ideal, under {1} is "
                    "poor)."
                ).format(least, quality.get("threshold"))
            )
    if engine.get("newton_iterations"):
        good.append(
            tr("The nonlinear equations converged, in {0} iterations in all.").format(
                engine["newton_iterations"]
            )
        )
    if engine.get("time_steps"):
        good.append(tr("{0} time steps were solved.").format(engine["time_steps"]))
    outside = field_warnings(manifest, None, units)
    if outside:
        bad += outside
    else:
        good.append(tr("The run warned of no field outside the range of the material data."))
    if warning := _map(engine.get("adaptive")).get("warning"):
        told = private(in_language(str(warning)))
        bad.append(
            tr("The mesh was not refined as far as it was asked.")
            if private.doubtful(told)
            else told
        )
    return tuple(good), bad


def solver_notes(manifest: Mapping[str, Any], private: Private) -> tuple[str, ...]:
    """Return the notes that the engine left, in the language of the interface where it can.

    One that still seems to name a folder after the clean-up is left out, and the last line says
    how many were.
    """
    notes = _map(manifest.get("engine")).get("notes") or ()
    told = dict.fromkeys(private(in_language(str(note))) for note in notes)
    kept = [note for note in told if not private.doubtful(note)]
    if left := len(told) - len(kept):
        kept.append(
            tr("Notes left out, because they seem to name folders of a computer: {0}.").format(
                left
            )
        )
    return tuple(kept)


def about(manifest: Mapping[str, Any], version: str, now: datetime) -> tuple[str, ...]:
    """Say with what, when and from which model the results and the report were made."""
    engine = _map(manifest.get("engine"))
    solver = [f"DOLFINx {engine['dolfinx']}"] if "dolfinx" in engine else []
    solver += [f"PETSc {engine['petsc']}"] if "petsc" in engine else []
    lines = [
        tr("Calculated with Omphys {0} on {1}.").format(
            ", ".join([str(manifest.get("omphys_version", "?")), *solver]), run_time(manifest)
        )
    ]
    modules = _map(manifest.get("provenance")).get("modules") or ()
    names = [
        f"{m.get('distribution')} {m.get('version')}" for m in modules if isinstance(m, Mapping)
    ]
    if names:
        lines.append(tr("Modules: {0}.").format(", ".join(names)))
    lines.append(tr("Report written with Omphys {0} on {1}.").format(version, day_and_time(now)))
    if mark := _map(manifest.get("model")).get("sha256"):
        text = tr("Fingerprint of the model: {0} (the same model always gives the same one).")
        lines.append(text.format(str(mark)[:16]))
    return tuple(lines)


def _map(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}
