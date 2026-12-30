"""Write the report of a run, in a process of its own.

``python -m omphys_gui.view3d.report_job job.json output language``: reads a
:class:`~omphys_gui.model.report.ReportJob`, tells the model in words, draws the geometry and
the views, and writes ``output``. Standard output gets one JSON object per line:
``phase``, ``done`` and ``of`` while it goes on, then ``notes``, or ``problem``.

The document and the page are those of ``omphys report`` (``omphys.interfaces.report``).
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from omphys.interfaces.private import Private
from omphys_gui.model import messages
from omphys_gui.model.geometry import Preview, run_preview
from omphys_gui.model.language import current, tr, use
from omphys_gui.model.library import LibraryMaterial, library_materials
from omphys_gui.model.plots import quantity_tables
from omphys_gui.model.report import (
    ReportJob,
    RunModel,
    about,
    checks,
    mesh_words,
    model_of_run,
    physics_title,
    ranges_table,
    run_time,
    saved_views,
    solver_notes,
    views_to_show,
)
from omphys_gui.model.report_words import ModelWords, quantity_words
from omphys_gui.model.results import ResultsError, RunResults, open_results
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.shown_units import ShownUnits
from omphys_gui.model.titles import in_words
from omphys_gui.model.unit_table import System
from omphys_gui.model.units import use_system
from omphys_gui.view3d.report_views import (
    ViewDrawing,
    colours_of,
    geometry_png,
    mesh_png,
    report_table,
)
from omphys_gui.view3d.results import load_frame
from omphys_gui.view3d.video_job import say

if TYPE_CHECKING:
    from omphys.interfaces.report import Picture, ReportDocument, Section, Table

SAME_SIZE = 0.03
"""How much the preview may differ from the mesh that was solved, in diagonals: a round side has
fewer points in the preview."""


class Report:
    """The report of a job, made part by part.

    Parameters
    ----------
    job : ReportJob
        What to report.
    """

    def __init__(self, job: ReportJob) -> None:
        from omphys.interfaces.api import model_schema

        say(phase="model", done=0, of=1)
        messages.prepare()
        self.job = job
        self.folder = Path(job.folder)
        self.results: RunResults = open_results(job.results)
        manifest = self.results.manifest
        file = str(_map(manifest.get("model")).get("file") or "")
        there = file.replace("\\", "/").rpartition("/")[0]
        self.private = Private((job.folder, job.results, there, Path.home()))
        language = current().replace("en", "")
        schema: Any = model_schema(modules=True, language=language or None)
        self.index = SchemaIndex(schema)
        self.run: RunModel = model_of_run(manifest, job.text, self.folder)
        self.words = ModelWords(self.run.told, self.index) if self.run.told else None
        use_system(System(job.system))
        self.units = ShownUnits(manifest, job.units)
        self.notes: list[str] = []
        self._mesh: Any = None

    # ------------------------------------------------------------------ the whole
    def document(self) -> ReportDocument:
        """Make the document."""
        from omphys.interfaces.report import ReportDocument, Section

        model = self._model()
        text = "" if self.run.other else self.job.text  # its views are of other results
        shown = views_to_show(text, self.results, self.job.shown)
        if not saved_views(text):
            self.notes.append(
                tr("To choose the pictures of the report, save views with Save view...")
            )
        if self.run.other:
            self.notes.append(
                tr("The report is of {0}, whose results are shown, not of the model open.").format(
                    self.results.model
                )
            )
        drawing = ViewDrawing(
            self.results, self.index.type_title, self.private, self.job.no_pictures, self.units
        )
        parts = []
        for count, one in enumerate(shown):
            say(phase="views", done=count, of=len(shown))
            parts.append(drawing.section(one))
        say(phase="writing", done=0, of=1)
        said = () if parts else (tr("The run wrote no field files that can be drawn."),)
        origin = tr("Computer simulation with Omphys {0}, run on {1}.").format(
            self.results.manifest.get("omphys_version", "?"), run_time(self.results.manifest)
        )
        sections = (
            *model,
            Section(tr("Results"), text=said, parts=tuple(parts)),
            *self._numbers({str(_map(o.view).get("table")) for o in shown}),
            self._checks(),
            self._about(),
        )
        name = self.words.title if self.words else in_words(self.results.model)
        document = ReportDocument(
            tr("{0}: simulation report").format(name),
            sections,
            origin,
            self._warnings(),
            current().replace("_", "-"),
        )
        # Again over the whole, so that no part can forget; the names of the views were typed
        # by the user to be read.
        cleaned: ReportDocument = self.private.everywhere(
            document, frozenset(one.name for one in shown if not one.automatic)
        )
        return cleaned

    def _warnings(self) -> tuple[str, ...]:
        """Say what must be known before reading: how the model is to the one of the run."""
        when = run_time(self.results.manifest)
        found = []
        if self.run.changed:
            text = tr(
                "The model was changed after this run. The results, and all that is said here, "
                "are of the model as it was run on {0}."
            )
            found.append(text.format(when))
        if self.run.data is None:
            found.append(
                tr(
                    "These results do not keep the model that gave them, so the materials and "
                    "the conditions are not told here. Run the model again to have them."
                )
            )
        return tuple(found)

    # ------------------------------------------------------------------ the model
    def _model(self) -> list[Section]:
        from omphys.interfaces.report import Section

        words = self.words
        say(phase="geometry", done=0, of=1)
        geometry = self._geometry()
        if words is None:
            physics = _map(self.results.manifest.get("physics"))
            names = tuple(physics_title(self.results, p, self.index.type_title) for p in physics)
            return [
                geometry,
                Section(tr("Physics"), names),
                Section(tr("Mesh"), text=(mesh_words(self.results.manifest),)),
            ]
        text = (words.description,) if words.description else ()
        sections = [Section(tr("What was modelled"), text=text, parts=(geometry,))]
        materials, sources = words.materials(*self._library())
        parts = []
        for one in materials:
            header = (tr("Property"), tr("Value"), tr("Source"))
            rows = tuple(
                (name, value, source or tr("not given")) for name, value, source in one.properties
            )
            where = (tr("In: {0}").format(one.regions),) if one.regions else ()
            warnings = (one.note,) if one.note else ()
            tables = (_table(header, rows),) if rows else ()
            parts.append(Section(one.title, text=where, tables=tables, warnings=warnings))
        if sources:
            parts.append(Section(tr("Sources"), text=sources))
        if parts:
            sections.append(Section(tr("Materials"), parts=tuple(parts)))
        parts = []
        for one_physics in words.physics():
            header = (tr("Condition"), tr("Where"), tr("Values"))
            rows = tuple((c.title, c.where, c.values) for c in one_physics.conditions)
            tables = (_table(header, rows),) if rows else ()
            parts.append(Section(one_physics.title, one_physics.lines, tables))
        if followed := words.state_variables():
            parts.append(Section(tr("State variables"), followed))
        if studies := words.studies():
            parts.append(Section(tr("Study"), studies))
        sections.append(Section(tr("Physics and conditions"), parts=tuple(parts)))
        if parameters := self._parameters():
            told = (tr("Values with a name, that the model uses in its sizes and conditions."),)
            sections.append(Section(tr("Parameters"), text=told, tables=parameters))
        text = (mesh_words(self.results.manifest, words.mesh_level),)
        sections.append(Section(tr("Mesh"), text=text))
        return sections

    def _library(self) -> tuple[dict[str, LibraryMaterial], list[str]]:
        """Return the materials of the library, and those whose file changed after the run."""
        from omphys.interfaces.report import library_fingerprint

        known = {one.id: one for one in library_materials(self.folder)}
        stale = []
        for entry in _map(self.results.manifest.get("library_materials")).values():
            name = str(_map(entry).get("library"))
            if library_fingerprint(name, self.folder) != _map(entry).get("sha256"):
                stale.append(name)
        return known, stale

    def _parameters(self) -> tuple[Table, ...]:
        """Return the parameters with the values that the run used."""
        used = _map(self.words.data.get("parameters")) if self.words is not None else {}
        rows = tuple((str(name), quantity_words(str(v)) or str(v)) for name, v in used.items())
        return (_table((tr("Parameter"), tr("Value")), rows),) if rows else ()

    def _geometry(self) -> Section:
        from omphys.interfaces.report import Section

        words = self.words
        preview = self._preview()
        said = []
        if words is not None:
            said = [tr("Kind: {0}. Made from: {1}.").format(words.space, words.source or "-")]
        bounds = self._bounds()
        if bounds is not None:
            said.append(tr("Overall size: {0}.").format(size_words(bounds)))
        if preview is None:
            alone: tuple[Picture, ...] = ()
            if not self.job.no_pictures and self._first_mesh() is not None:
                alone = (_picture("geometry", tr("The geometry"), mesh_png(self._first_mesh())),)
            return Section(tr("Geometry"), text=(" ".join(said),), pictures=alone)
        pictures: list[Picture] = []
        tables: list[Table] = []
        for by, title, what in (
            ("regions", tr("The regions of the geometry"), tr("Region")),
            ("boundaries", tr("The boundaries that have a name"), tr("Boundary")),
        ):
            keys = colours_of(preview, by)
            if not keys:
                continue
            solid = preview.dimension == 3 and by == "boundaries"
            if not self.job.no_pictures and (by == "boundaries" or len(keys) > 1):
                png = geometry_png(preview, by)
                pictures.append(_picture(by, title, png, title + ".", half=True))
            if not self.job.no_pictures and solid:
                title = tr("The same boundaries, from behind and below")
                png = geometry_png(preview, by, behind=True)
                pictures.append(_picture("behind", title, png, title + ".", half=True))
            tables.append(self._key(by, what, keys))
        return Section(
            tr("Geometry"),
            text=(" ".join(said),),
            pictures=tuple(pictures),
            tables=tuple(tables),
        )

    def _key(self, by: str, what: str, colours: Mapping[str, str]) -> Table:
        """Return the names of a picture with their colours, and what each one has."""
        words = self.words
        assert words is not None
        has: dict[str, list[str]] = {name: [] for name in colours}
        if by == "regions":
            other = tr("Material")
            materials, _ = words.materials({})
            labels = _map(words.data.get("materials"))
            for label, one in zip(labels, materials, strict=True):
                for name in one.regions.split(", "):
                    has.get(name, []).append(one.title if one.title else str(label))
        else:
            other = tr("Conditions")
            for physics in words.physics():
                for condition in physics.conditions:
                    for name in condition.where.split(", "):
                        has.get(name, []).append(condition.title)
        rows = tuple((name, ", ".join(dict.fromkeys(has[name])) or "-") for name in colours)
        shades = () if self.job.no_pictures else tuple(colours.values())
        return _table((what, other), rows, colours=shades)

    def _preview(self) -> Preview | None:
        """Return the geometry with its names, if it is still that of the run.

        It is built from the model of the run, but its files (a STEP part) may have changed: a
        file newer than the run, or another size, and the geometry of the results is drawn.
        """
        data = self.run.data
        if data is None or self._newer_files(data):
            return None
        try:
            text = json.dumps(data, default=str)
            preview = run_preview(text, None, self.folder, saved=False).preview
        except (OSError, ValueError):
            return None
        if preview is None or not preview.cells:
            return None
        bounds = self._bounds()
        if bounds is None:
            return preview
        low, high = bounds
        size = sum((b - a) ** 2 for a, b in zip(low, high, strict=True)) ** 0.5
        ends = [(min(axis), max(axis)) for axis in zip(*preview.points, strict=True)]
        inside = all(
            a <= least + SAME_SIZE * size and b >= most - SAME_SIZE * size
            for (a, b), least, most in zip(ends, low, high, strict=True)
        )
        return preview if inside else None

    def _newer_files(self, data: Mapping[str, Any]) -> bool:
        try:
            run = datetime.fromisoformat(str(self.results.manifest.get("started"))).timestamp()
        except ValueError:
            return True
        for text in _texts(_map(data.get("geometry")).get("source")):
            if not re.search(r"\.\w{2,6}$", text):
                continue
            try:
                if (self.folder / text).stat().st_mtime > run:
                    return True
            except OSError:
                continue
        return False

    def _first_mesh(self) -> Any:
        """Return the mesh of the first field that can be read."""
        if self._mesh is None:
            for field in self.results.fields:
                try:
                    self._mesh = load_frame(field, field.frames[0])
                    break
                except ResultsError:
                    continue
        return self._mesh

    def _bounds(self) -> tuple[tuple[float, ...], tuple[float, ...]] | None:
        mesh = self._first_mesh()
        if mesh is None:
            return None
        ends = [float(value) for value in mesh.bounds]
        return tuple(ends[0::2]), tuple(ends[1::2])

    # ------------------------------------------------------------------ numbers and checks
    def _numbers(self, shown: set[str]) -> list[Section]:
        """Return the tables of the run that no view shows."""
        from omphys.interfaces.report import Section

        tables, text = [], []
        ranges = ranges_table(self.results, self.index.type_title, self.units)
        found = [ranges] if ranges is not None else []
        found += [
            t for t in quantity_tables(self.results.manifest, self.units) if t.key not in shown
        ]
        for table in found:
            told, note = report_table(table, self.results, self.index.type_title)
            tables.append(told)
            if note:
                text.append(f"{told.title}: {note}")
        if not tables:
            return []
        return [Section(tr("Values"), text=tuple(text), tables=tuple(tables))]

    def _checks(self) -> Section:
        from omphys.interfaces.report import Section

        good, bad = checks(self.results.manifest, self.private, self.units)
        text = tr(
            "These checks are of the calculation. How well the model stands for the real object "
            "depends on its geometry, materials and conditions, told above."
        )
        return Section(tr("Checks"), good, text=(text,), warnings=tuple(bad))

    def _about(self) -> Section:
        from omphys import __version__
        from omphys.interfaces.report import Section

        lines = about(self.results.manifest, __version__, datetime.now().astimezone())
        notes = solver_notes(self.results.manifest, self.private)
        text = tr("For who checks the calculation, as the program wrote them.")
        parts = (Section(tr("Technical notes of the solver"), notes, text=(text,)),)
        return Section(tr("About this report"), lines, parts=parts if notes else ())


def size_words(bounds: tuple[Sequence[float], Sequence[float]]) -> str:
    """Return the size of a box, in the unit that suits its longest side.

    Examples
    --------
    >>> size_words(((0.0, 0.0, 0.0), (0.1, 0.02, 0.0)))
    '100 mm \u00d7 20 mm'
    >>> size_words(((0.0, 0.0, 0.0), (2.0, 0.1, 0.1)))
    '2 m \u00d7 0.1 m \u00d7 0.1 m'
    """
    sides = [b - a for a, b in zip(*bounds, strict=True) if b > a]
    longest = max(sides, default=1.0)
    unit, factor = next(
        ((u, f) for u, f, least in (("m", 1.0, 1.0), ("mm", 1e3, 1e-3)) if longest >= least),
        ("\u00b5m", 1e6),
    )
    return " \u00d7 ".join(f"{side * factor:.4g} {unit}" for side in sides)


def _table(
    header: tuple[str, ...],
    rows: tuple[tuple[str, ...], ...],
    title: str = "",
    colours: tuple[str, ...] = (),
) -> Table:
    from omphys.interfaces.report import Table

    return Table(header, rows, title, colours)


def _picture(name: str, title: str, png: bytes, caption: str = "", half: bool = False) -> Picture:
    from omphys.interfaces.report import Picture

    return Picture(name, title, png, caption, half)


def _texts(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, Mapping):
        return [text for one in value.values() for text in _texts(one)]
    if isinstance(value, Sequence):
        return [text for one in value for text in _texts(one)]
    return []


def _map(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def main(arguments: list[str] | None = None) -> int:
    """Write the report named on the command line; return the exit code."""
    given = sys.argv[1:] if arguments is None else arguments
    job_file, output = map(Path, given[:2])
    if given[2:]:
        use(given[2])
    try:
        report = Report(ReportJob.from_json(job_file.read_text(encoding="utf-8")))
        document = report.document()
        from omphys.interfaces.report import write_report

        write_report(document, output)
    except ResultsError as error:
        say(problem=str(error))
        return 1
    except MemoryError:
        say(problem=tr("not enough memory for the pictures of these results"))
        return 1
    except Exception as error:  # noqa: BLE001 (the GUI shows it; there is no one else to catch it)
        say(problem=f"{type(error).__name__}: {error}")
        return 1
    say(notes=report.notes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
