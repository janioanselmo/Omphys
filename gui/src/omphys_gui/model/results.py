"""Read the results folder of a finished run (ADR 0036 §7): what there is to show, not the arrays.

:func:`open_results` reads ``manifest.json`` and the VTK collections (``.pvd``, ``.pvtu``) the
engine wrote and returns a :class:`RunResults`: one :class:`ResultField` per study step, physics
and field, with its unit and range from the manifest and its instants (or eigenmodes) as
:class:`Frame` objects. Only the small XML headers are read; ``omphys_gui.view3d.results``
loads the arrays of one frame when it is shown.

The fields come from the VTK files and not from XDMF, although XDMF is the engine's default:
the ``vtk`` wheels of PyPI carry no Xdmf3 reader, and their Xdmf2 reader fails on the files
dolfinx writes. :func:`request_vtk` adds ``vtk`` to a model's ``output.formats`` before a run.

No toolkit and no VTK here. The manifest's other tables (probes, boundary quantities, modes)
are read by :mod:`omphys_gui.model.plots`.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from omphys_gui.model.document import KeyPath, ModelDocument
from omphys_gui.model.language import later, tr
from omphys_gui.model.messages import field_words
from omphys_gui.model.outline import entry_label
from omphys_gui.model.titles import in_words
from omphys_gui.model.units import unit_sign

MANIFEST_FILE = "manifest.json"
SWEEP_FILE = "sweep.json"

_STEP = re.compile(r"^(?P<study>.+)_step(?P<step>\d+)$")
_RATES = {"velocity": "/s", "acceleration": "/s^2"}
"""Fields a dynamic step writes without a manifest entry: the solved field's unit, over time."""


TypeTitles = Callable[[Any, KeyPath], str]
"""Gives the title of the type of the entry at a key path of a model's data."""


class ResultsError(ValueError):
    """Results that cannot be read, with the reason for the user."""


AXES = ("x", "y", "z")
"""The names of the coordinates."""

_TURNED = "2d_axisymmetric"
_TURNED_AXES = ("r", "z", "\N{GREEK SMALL LETTER THETA}")
"""Of half a section, which has the radius along x of its files and the axis along y."""

_BOXES = ("interval", "rectangle", "box")
_BOX_SIDES = tuple(f"{axis}{end}" for axis in AXES for end in ("min", "max"))


@dataclass(frozen=True, slots=True)
class Frame:
    """One instant (or eigenmode) of a field.

    Parameters
    ----------
    value : float
        The time in s; the mode's number for an eigenvalue step.
    file : Path
        The ``.pvtu`` (or ``.vtu``) file.
    label : str
        What to call it (``t = 60 s``, ``mode 1: 40.8 Hz``, ``steady``).
    """

    value: float
    file: Path
    label: str


@dataclass(frozen=True, slots=True)
class ResultField:
    """A field of one physics in one study step.

    Parameters
    ----------
    stem : str
        Name of its files without suffix (``steady_heat``); unique in a run.
    study : str
        The study's name.
    step : int
        The step in the study, from 1.
    physics : str
        The physics' label.
    name : str
        The field's name, also the name of the array in the files.
    unit : str
        SI unit (``""`` for none, or for an unknown one).
    components : int
        1 for a scalar; the components in the file for a vector (VTK pads 2D vectors to 3).
    frames : tuple of Frame
        The instants or modes, in order.
    modes : bool, optional
        Whether the frames are mode shapes, whose size has no meaning.
    minimum, maximum : float or None, optional
        The manifest's range over all components, at the step's last instant.
    axes : tuple of str, optional
        The names of the coordinates and the components: ``r`` and ``z`` of half a section.
    """

    stem: str
    study: str
    step: int
    physics: str
    name: str
    unit: str
    components: int
    frames: tuple[Frame, ...]
    modes: bool = False
    minimum: float | None = None
    maximum: float | None = None
    axes: tuple[str, ...] = AXES

    @property
    def vector(self) -> bool:
        """Whether the field has components."""
        return self.components > 1

    @property
    def warps(self) -> bool:
        """Whether the field can deform the geometry: a displacement in m, or its mode."""
        return self.vector and (self.unit == "m" or (self.modes and self.name == "displacement"))

    def quantity(self, component: int | None = None) -> str:
        """Return the field's name in words, with the component of a vector.

        The name alone is its magnitude; that of a velocity is its speed.
        """
        if self.vector and component is None and self.name == "velocity":
            return tr("speed")
        text = field_words(self.name)
        return f"{text} {self.axes[component]}" if self.vector and component is not None else text

    def title(self, component: int | None = None, unit: str = "") -> str:
        """Return the title of the colour bar: the field, the component and the unit.

        ``unit`` is the one the values are shown in, where it is not that of the field.
        """
        text = self.quantity(component)
        if self.modes:
            return tr("{0} (mode shape, any scale)").format(text)
        unit = unit_sign(unit or self.unit)
        return f"{text} ({unit})" if unit else text


@dataclass(frozen=True, slots=True)
class RunResults:
    """What a run wrote.

    Parameters
    ----------
    folder : Path
        The results folder.
    manifest : dict
        ``manifest.json``.
    fields : tuple of ResultField
        The fields that can be shown, in the order the run wrote them.
    notes : tuple of str
        What could not be read, and why there is nothing to show.
    """

    folder: Path
    manifest: dict[str, Any]
    fields: tuple[ResultField, ...]
    notes: tuple[str, ...] = ()

    @property
    def model(self) -> str:
        """The model's name."""
        return str(_mapping(self.manifest.get("model")).get("name") or self.folder.name)

    @property
    def axisymmetric(self) -> bool:
        """Whether the geometry is half a section of a body that turns about an axis."""
        return self.space == _TURNED

    @property
    def space(self) -> str:
        """The kind of geometry, as a model writes it (``3d``); empty if the run does not say.

        A run of before the manifest had it says it by the model that it keeps, or by its regions.
        """
        model = _mapping(self.manifest.get("model"))
        kept = _mapping(_mapping(model.get("content")).get("geometry"))
        if known := model.get("space") or kept.get("space"):
            return str(known)
        regions = _mapping(_mapping(self.manifest.get("geometry")).get("regions"))
        turned = any("revolved_volume_m3" in _mapping(region) for region in regions.values())
        return _TURNED if turned else ""

    @property
    def axes(self) -> tuple[str, ...]:
        """The names of the coordinates: ``r`` and ``z`` of half a section."""
        return _TURNED_AXES if self.axisymmetric else AXES

    def file(self, name: object) -> Path:
        """Return where a file the manifest names is now: in the results folder."""
        return self.folder / _stem(name)

    def physics_label(self, physics: str, titles: TypeTitles | None = None) -> str:
        """Return what to call a physics of the run.

        One that has no name of its own is called by the title of its type, which ``titles``
        gives (:meth:`~omphys_gui.model.schema.SchemaIndex.type_title`); the name that the user
        gave is kept.
        """
        known = _mapping(self.manifest.get("physics"))
        entry = known.get(physics)
        title = titles({"physics": known}, ("physics", physics)) if titles and entry else ""
        return entry_label(physics, entry, title)

    def label(self, field: ResultField, titles: TypeTitles | None = None) -> str:
        """Return a field's name for a list, with only what tells it from the others."""
        words = field_words(field.name)
        told = words != field.name.replace("_", " ")
        name = words[:1].upper() + words[1:] if told else in_words(field.name)
        text = f"{self.physics_label(field.physics, titles)}: {name}"
        studies = {f.study for f in self.fields}
        steps = {f.step for f in self.fields if f.study == field.study}
        where = [field.study] if len(studies) > 1 else []
        if len(steps) > 1:
            where.append(tr("step {0}").format(field.step))
        return f"{text} ({', '.join(where)})" if where else text

    def plain_sides(self, field: ResultField) -> dict[str, tuple[str, ...]]:
        """Return the boundaries that are whole sides of the box around a field, by their names.

        The files of the fields do not say where its boundaries are; a run of after Omphys 1.6
        says it in a file apart (:mod:`omphys_gui.view3d.named`). The model that the manifest keeps
        does for an interval, a rectangle or a box, whose sides (``xmin``) are where the geometry
        ends; for any other geometry, and for a physics of a part of it, there are none.
        """
        kept = _mapping(_mapping(self.manifest.get("model")).get("content"))
        source = _mapping(_mapping(kept.get("geometry")).get("source"))
        physics = _mapping(_mapping(kept.get("physics")).get(field.physics))
        if source.get("primitive") not in _BOXES or not physics or physics.get("regions"):
            return {}
        found = {}
        for name, value in _mapping(source.get("sides")).items():
            sides = (value,) if isinstance(value, str) else tuple(value or ())
            if sides and all(side in _BOX_SIDES for side in sides):
                found[str(name)] = sides
        return found

    def displacement_for(self, field: ResultField) -> ResultField | None:
        """Return the displacement that can deform the geometry a field is shown on.

        The field itself when it is one, else the first of the same study step with the same
        instants; ``None`` when there is none.
        """
        if field.warps:
            return field
        values = [f.value for f in field.frames]
        for other in self.fields:
            if (
                other.warps
                and (other.study, other.step) == (field.study, field.step)
                and [f.value for f in other.frames] == values
            ):
                return other
        return None


def open_results(path: str | Path) -> RunResults:
    """Read what a run wrote.

    Parameters
    ----------
    path : str or Path
        The run's ``manifest.json`` or its results folder. The files are looked up in that
        folder, so results moved or copied from another machine open too.

    Raises
    ------
    ResultsError
        If there is no readable manifest there.
    """
    file = Path(path)
    if file.is_dir():
        file = file / MANIFEST_FILE
        if not file.is_file() and (file.parent / SWEEP_FILE).is_file():
            file = file.parent / SWEEP_FILE
    if file.name == SWEEP_FILE:
        raise ResultsError(
            tr("{0} is a sweep's summary: open the {1} of one of its points").format(
                file, MANIFEST_FILE
            )
        )
    try:
        manifest = json.loads(file.read_text(encoding="utf-8"))
    except OSError as error:
        raise ResultsError(
            tr("no run manifest at {0}: {1}").format(file, error.strerror or error)
        ) from error
    except ValueError as error:
        raise ResultsError(tr("{0} is not valid JSON: {1}").format(file, error)) from error
    if not isinstance(manifest, dict):
        raise ResultsError(tr("{0} does not hold a run manifest").format(file))
    fields, notes = _fields(file.parent, manifest)
    if not fields and not notes:
        in_sweep = _POINT_FOLDER.fullmatch(file.parent.name) is not None
        notes.append(tr(_NOTHING_IN_POINT) if in_sweep else _nothing(manifest))
    results = RunResults(file.parent, manifest, tuple(fields), tuple(notes))
    if not results.axisymmetric:
        return results
    return replace(results, fields=tuple(replace(f, axes=results.axes) for f in fields))


def request_vtk(document: ModelDocument) -> bool:
    """Add ``vtk`` to the model's ``output.formats`` if a run would not write it.

    The formats already there stay (XDMF, the default, when the model names none). An empty
    list is left alone: it says that no field files are wanted.

    Returns
    -------
    bool
        Whether the document changed.

    Raises
    ------
    DocumentError
        If ``output`` is not a section.
    """
    output = document.value(("output",))
    formats = document.value(("output", "formats"))
    if formats is None:
        wanted = _flow(["xdmf", "vtk"])
        if output is None:  # no section, or an empty one
            section = CommentedMap({"formats": wanted})
            section.fa.set_flow_style()
            document.set_value(("output",), section)
        else:
            document.set_value(("output", "formats"), wanted)
        return True
    if isinstance(formats, str):
        if formats == "vtk":
            return False
        document.set_value(("output", "formats"), _flow([formats, "vtk"]))
        return True
    if not isinstance(formats, Sequence) or not formats or "vtk" in formats:
        return False
    document.set_value(("output", "formats", len(formats)), "vtk")
    return True


def _flow(items: list[str]) -> CommentedSeq:
    sequence = CommentedSeq(items)
    sequence.fa.set_flow_style()
    return sequence


_POINT_FOLDER = re.compile(r"point_\d+")
"""The folders the engine makes for the points of a sweep."""

_NOTHING_IN_POINT = later(
    "This sweep point has no VTK field files; its tables and probe plots work. A sweep run here "
    "does not add vtk by itself (every point would write its fields): to see them, write "
    "formats: [xdmf, vtk] in the model's output section and run the sweep again."
)


def _nothing(manifest: Mapping[str, Any]) -> str:
    if any(_stem(name).suffix == ".xdmf" for name in manifest.get("files") or ()):
        return tr(
            "The run wrote its fields as XDMF only, which the GUI does not "
            "read: add vtk to output.formats and run again (Run, Write VTK "
            "files for the results view, does it), or open them in "
            "ParaView."
        )
    return tr("The run wrote no field files.")


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _stem(name: Any) -> Path:
    """Return the file name of a path the engine wrote, whatever system it ran on."""
    return Path(str(name).replace("\\", "/").rsplit("/", 1)[-1])


def _fields(folder: Path, manifest: Mapping[str, Any]) -> tuple[list[ResultField], list[str]]:
    names = [_stem(n).name for n in manifest.get("files") or () if _stem(n).suffix == ".pvd"]
    entries = [_mapping(e) for e in manifest.get("fields") or ()]
    modes: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for mode in manifest.get("modes") or ():
        modes[_stem(_mapping(mode).get("file", "")).stem].append(_mapping(mode))
    places = _places(entries, modes)
    known = {(str(e.get("physics")), str(e.get("name"))) for e in entries}
    known |= {(str(m.get("physics")), str(m.get("field"))) for ms in modes.values() for m in ms}
    labels = [str(label) for label in _mapping(manifest.get("physics"))]

    found: list[ResultField] = []
    notes: list[str] = []
    for name in dict.fromkeys(names):
        pvd = folder / name
        try:
            frames = _frames(pvd, modes.get(pvd.stem, []))
            if not frames:
                raise ResultsError(tr("{0} lists no instant").format(name))
            array, components = _array(frames[0].file)
        except ResultsError as error:
            notes.append(str(error))
            continue
        solved = pvd.stem.removesuffix(f"_{array}") if array in _RATES else pvd.stem
        if solved in places:
            study, step, physics = places[solved]
        else:  # an older manifest: the file's name says it
            where, physics = _place(pvd.stem, array, labels, known)
            match = _STEP.match(where)
            study = match["study"] if match else where
            step = int(match["step"]) if match else 1
        found.append(
            ResultField(
                stem=pvd.stem,
                study=study,
                step=step,
                physics=physics,
                name=array,
                unit="",
                components=components,
                frames=frames,
                modes=pvd.stem in modes,
            )
        )
    return _with_manifest(found, entries), notes


def _places(
    entries: Sequence[Mapping[str, Any]], modes: Mapping[str, Sequence[Mapping[str, Any]]]
) -> dict[str, tuple[str, int, str]]:
    """Return the study, the step and the physics of each collection the manifest places."""
    places = {
        _stem(name).stem: (str(entry["study"]), int(entry["step"]), str(entry.get("physics")))
        for entry in entries
        if _says_its_place(entry)
        for name in entry["files"]
        if _stem(name).suffix == ".pvd"
    }
    for stem, found in modes.items():
        if stem and "study" in found[0] and "step" in found[0]:
            first = found[0]
            places[stem] = str(first["study"]), int(first["step"]), str(first.get("physics"))
    return places


def _says_its_place(entry: Mapping[str, Any]) -> bool:
    """Whether an entry of ``fields`` has its study, step and files (added after 1.0.1)."""
    return (
        "study" in entry
        and isinstance(entry.get("step"), int)
        and isinstance(entry.get("files"), list)
    )


def _with_manifest(
    fields: list[ResultField], entries: Sequence[Mapping[str, Any]]
) -> list[ResultField]:
    """Give the fields their units and ranges.

    Each entry names its files. In a manifest written before they did (Omphys 1.0.1), it names
    the physics and the field but not the step; both lists follow the order of the steps, so the
    n-th entry of a field is its n-th collection.
    """
    if entries and all(map(_says_its_place, entries)):
        of_file = {_stem(name).name: entry for entry in entries for name in entry["files"]}
        placed = [
            _ranged(field, of_file[name]) if (name := f"{field.stem}.pvd") in of_file else field
            for field in fields
        ]
        return [_rate_unit(field, placed) for field in placed]
    by_field: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for entry in entries:
        by_field[str(entry.get("physics")), str(entry.get("name"))].append(entry)
    count: dict[tuple[str, str], int] = defaultdict(int)
    for field in fields:
        if not field.modes:
            count[field.physics, field.name] += 1
    seen: dict[tuple[str, str], int] = defaultdict(int)
    done: list[ResultField] = []
    for field in fields:
        key = field.physics, field.name
        own = by_field.get(key, [])
        if field.modes or not own:
            done.append(field)
            continue
        unit = str(own[0].get("unit") or "")
        if len(own) != count[key]:  # some step's files are missing: no telling which
            done.append(replace(field, unit=unit))
            continue
        entry = own[seen[key]]
        seen[key] += 1
        done.append(_ranged(field, entry))
    return [_rate_unit(field, done) for field in done]


def _ranged(field: ResultField, entry: Mapping[str, Any]) -> ResultField:
    return replace(
        field,
        unit=str(entry.get("unit") or ""),
        minimum=_float(entry.get("min")),
        maximum=_float(entry.get("max")),
    )


def _rate_unit(field: ResultField, fields: Sequence[ResultField]) -> ResultField:
    if field.unit or field.modes or field.name not in _RATES:
        return field
    stem = field.stem.removesuffix(f"_{field.name}")
    solved = next((f for f in fields if f.stem == stem and f.unit), None)
    return replace(field, unit=solved.unit + _RATES[field.name]) if solved else field


def _float(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def _place(
    stem: str, array: str, labels: Sequence[str], known: set[tuple[str, str]]
) -> tuple[str, str]:
    """Split a stem ``<study>[_step<n>]_<physics>[_<field>]`` into its start and the physics."""
    options = [
        (stem.removesuffix(end), label)
        for label in labels
        for end in (f"_{label}_{array}", f"_{label}")
        if stem.endswith(end) and stem != end
    ]
    if not options:
        return stem, ""
    # A label may end like another one: take one the manifest knows with this field, the
    # longest label first.
    return max(options, key=lambda o: ((o[1], array) in known, len(o[1])))


def _parse(path: Path) -> ET.Element:
    try:
        return ET.parse(path).getroot()
    except FileNotFoundError as error:
        raise ResultsError(tr("{0} is missing from {1}").format(path.name, path.parent)) from error
    except (OSError, ET.ParseError) as error:
        raise ResultsError(tr("cannot read {0}: {1}").format(path.name, error)) from error


def _frames(pvd: Path, modes: Sequence[Mapping[str, Any]]) -> tuple[Frame, ...]:
    root = _parse(pvd)
    if root.get("type") != "Collection":
        raise ResultsError(tr("{0} is not a VTK collection").format(pvd.name))
    items = sorted(
        (float(item.get("timestep") or 0.0), str(item.get("file")))
        for item in root.iter("DataSet")
        if item.get("file")
    )
    by_number = {m.get("mode"): m for m in modes}
    frames = []
    for value, name in items:
        if modes:
            label = _mode_label(int(value), by_number.get(int(value), {}))
        elif len(items) == 1 and value == 0.0:
            label = tr("steady")
        else:
            label = f"t = {value:.6g} s"
        frames.append(Frame(value, pvd.parent / name, label))
    return tuple(frames)


def _mode_label(number: int, mode: Mapping[str, Any]) -> str:
    text = tr("mode {0}").format(number)
    for key, unit in (("frequency", " Hz"), ("load_factor", ""), ("decay_rate", " 1/s")):
        value = _float(mode.get(key))
        if value is not None:
            shown = f"{value:.4g}{unit}"
            loads = key == "load_factor"
            text += ": " + (tr("load factor {0}").format(shown) if loads else shown)
            break
    return f"{text} ({field_words(str(mode['flag']))})" if mode.get("flag") else text


def missing_files(frame: Frame) -> tuple[Path, ...]:
    """Return the files of a frame that are not there: its own, or the pieces it lists."""
    if not frame.file.is_file():
        return (frame.file,)
    if frame.file.suffix != ".pvtu":
        return ()
    pieces = (frame.file.parent / str(p.get("Source")) for p in _parse(frame.file).iter("Piece"))
    return tuple(piece for piece in pieces if not piece.is_file())


def bytes_of(field: ResultField) -> int:
    """Return about how many bytes the files of all the instants of a field have.

    By those of the last one, so as not to look at thousands of files.
    """
    frame = field.frames[-1]
    try:
        files = [frame.file]
        if frame.file.suffix == ".pvtu":
            files = [
                frame.file.parent / str(p.get("Source")) for p in _parse(frame.file).iter("Piece")
            ]
        return len(field.frames) * sum(file.stat().st_size for file in files)
    except (OSError, ResultsError):
        return 0  # reading it says what is wrong


def _array(file: Path) -> tuple[str, int]:
    """Return the name and the components of the field in a ``.pvtu`` or ``.vtu`` file."""
    root = _parse(file)
    for tag in ("PPointData", "PointData", "PCellData", "CellData"):
        for data in root.iter(tag):
            for array in (*data.iter("PDataArray"), *data.iter("DataArray")):
                name = array.get("Name", "")
                if name and not name.startswith("vtk"):
                    return name, int(array.get("NumberOfComponents") or 1)
    raise ResultsError(tr("{0} holds no field").format(file.name))
