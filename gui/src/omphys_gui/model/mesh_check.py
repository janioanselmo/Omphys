"""Does the mesh change the result? The same model on another mesh, and what changed (ADR 0078).

:func:`other_mesh` takes the model as it was run, which the manifest keeps, and gives it a finer
mesh; :func:`compare` puts the numbers of the two runs side by side. Nothing here ever says that a
result is right: two meshes that agree say only that the mesh is probably not what is wrong.

No toolkit, and no engine: :mod:`omphys_gui.qt.mesh_check` runs it.
"""

from __future__ import annotations

import copy
import json
import math
import re
import shutil
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from omphys_gui.model.geometry import source_kind
from omphys_gui.model.language import later, tr
from omphys_gui.model.meshing import LEVELS
from omphys_gui.model.messages import field_words
from omphys_gui.model.plots import probe_series, read_probes
from omphys_gui.model.results import MANIFEST_FILE, ResultsError, RunResults, TypeTitles
from omphys_gui.model.shown_units import SI, Measured, Scale, ShownUnits
from omphys_gui.model.units import convert, is_temperature, split_quantity

DIMENSIONS = {"1d": 1, "2d": 2, "2d_axisymmetric": 2, "3d": 3}

FACTOR = {1: 2.0, 2: 2.0, 3: 1.6}
"""How many times smaller the cells of the second mesh are. In 3D half the size is eight times the
cells, more than many computers take; 1.6 is the step between two levels (ADR 0075)."""

COARSER = 1.5
"""How many times larger the zones refined by hand are, where the check goes one level down."""

LEAST_FACTOR = 1.2
"""The least change of the size of the cells, from their number, that says anything."""

SMALL, LARGE = 0.01, 0.05
"""Changes up to which a number hardly changed, and above which it depends on the mesh.

With elements that converge at the first order, and cells of half the size, what is left of the
error on the finer mesh is as large as the change. One percent is below what the data of the
materials are usually known to."""

NEARLY_ZERO = 0.01
"""Part of the largest value of its kind under which a value counts as zero: half of nothing is
nothing, and its percentage would only frighten."""

NOTHING = 1e-15
"""Values (SI) under this are what the arithmetic leaves of a zero."""

STILL_GROWING = 0.7
"""A peak whose growth is at least this part of that of the check before does not settle: with
elements of the first order it would have halved."""

MARK_FILE = "mesh_check.json"
"""In the folder of the second mesh: that this program made it, and what had changed."""

_MADE = re.compile(r"(.+)_finer_mesh(?:_(\d+))?")

Key = tuple[str, ...]


class CannotCheckError(ValueError):
    """The mesh of these results cannot be checked, with the reason for the user."""


# --------------------------------------------------------------------------- the other mesh


@dataclass(frozen=True, slots=True)
class OtherMesh:
    """The model with another mesh.

    Parameters
    ----------
    content : dict
        The model.
    dimension : int
        1, 2 or 3.
    ratio : float
        About how many times the cells of the first mesh it will have.
    finer : bool
        Whether it is finer; the finest level is compared with the one below it.
    adaptive : bool
        Whether the engine refines the mesh while it solves: only the end tells its cells.
    """

    content: dict[str, Any]
    dimension: int
    ratio: float
    finer: bool = True
    adaptive: bool = False


def other_mesh(manifest: Mapping[str, Any]) -> OtherMesh:
    """Return the model of a run with a finer mesh.

    Raises
    ------
    CannotCheckError
        If there is no way to it.
    """
    known = _mapping(manifest.get("model")).get("content")
    geometry = _mapping(_mapping(known).get("geometry"))
    dimension = DIMENSIONS.get(str(geometry.get("space")))
    if not isinstance(known, Mapping) or dimension is None:
        raise CannotCheckError(
            tr("These results are of an older version of Omphys. Run the model again first.")
        )
    if known.get("co_simulation"):
        raise CannotCheckError(
            tr("This model runs together with another program, which this check cannot start.")
        )
    content = copy.deepcopy(dict(known))
    content.pop("sweep", None)  # the point's values are already in their places
    mesh = dict(content.get("mesh") or {})
    content["mesh"] = mesh
    if mesh.get("adaptive"):
        return _adaptive(content, mesh, dimension, manifest)
    if source_kind(geometry.get("source")) == "mesh":
        raise CannotCheckError(
            tr(
                "The mesh of this model comes ready from a file, and Omphys cannot make it finer. "
                "Make a finer one in the program that made it, run the model with it, and compare."
            )
        )
    factor, finer = _refine(mesh, dimension)
    return OtherMesh(content, dimension, factor**dimension, finer)


def _refine(mesh: dict[str, Any], dimension: int) -> tuple[float, bool]:
    """Make the sizes smaller; return how many times, and whether they are."""
    factor, level = FACTOR[dimension], mesh.get("level")
    if level is None and mesh.get("max_size") is not None:
        largest = mesh["max_size"]
        for zone in _zones(mesh):
            if zone.get("transition") is None:  # it depends on the sizes: keep where it ends
                zone["transition"] = _transition(zone.get("size"), largest)
        for sizes in (mesh, *_zones(mesh)):
            for key in ("max_size", "min_size", "size"):
                if sizes.get(key) is not None:
                    sizes[key] = _times(sizes[key], 1 / factor)
        return factor, True
    if level == LEVELS[-1]:
        mesh["level"] = LEVELS[-2]
        for zone in _zones(mesh):
            zone["size"] = _times(zone.get("size"), COARSER)
        return 1 / factor, False
    # Without any size the cells are a tenth of the body: every level from normal up is finer.
    mesh.pop("min_size", None)
    mesh["level"] = LEVELS[LEVELS.index(level) + 1] if level in LEVELS else "normal"
    for zone in _zones(mesh):
        zone["size"] = _times(zone.get("size"), 1 / factor)
    return factor, True


def _adaptive(
    content: dict[str, Any], mesh: dict[str, Any], dimension: int, manifest: Mapping[str, Any]
) -> OtherMesh:
    """Ask for half the estimated error, and allow the cells that it takes."""
    asked = dict(mesh["adaptive"])
    mesh["adaptive"] = asked
    before = _mapping(_mapping(manifest.get("engine")).get("adaptive"))
    if (
        len(before.get("rounds") or ()) < 2
        and source_kind(content["geometry"].get("source")) != "mesh"
    ):
        _refine(mesh, dimension)  # the first mesh met the target: it is the one to make finer
    degrees = [
        int(_mapping(_mapping(p).get("discretization")).get("degree") or 1)
        for p in _mapping(manifest.get("physics")).values()
    ]
    ratio = 2.0 ** (dimension / min(degrees, default=1))
    asked["target_energy_error"] = float(asked["target_energy_error"]) / 2
    asked["max_cells"] = int(asked.get("max_cells") or 200_000) * 2**dimension
    asked["max_rounds"] = int(asked.get("max_rounds") or 20) + 5
    return OtherMesh(content, dimension, ratio, adaptive=True)


def _zones(mesh: dict[str, Any]) -> list[dict[str, Any]]:
    return [z for z in _mapping(mesh.get("refinements")).values() if isinstance(z, dict)]


def _times(size: Any, factor: float) -> Any:
    """Multiply a length as the model writes it: ``5 mm`` by 0.5 is ``2.5 mm``."""
    split = split_quantity(size)
    if split is None:
        raise CannotCheckError(tr("The size {0} of the mesh cannot be read.").format(size))
    return f"{float(split.number) * factor:.9g} {split.unit}".strip()


def _transition(size: Any, largest: Any) -> str:
    """Return the length that the engine takes when a zone gives none (``MeshRefinement``)."""
    ends = []
    for text in (size, largest):
        split = split_quantity(text)
        value = None if split is None else convert(split.number, split.unit, "m")
        if value is None:
            raise CannotCheckError(tr("The size {0} of the mesh cannot be read.").format(text))
        ends.append(float(value))
    return f"{max(2 * (ends[1] - ends[0]), ends[0]):.9g} m"


def finer_enough(before: int, after: int, dimension: int, *, finer: bool = True) -> bool:
    """Whether two meshes differ enough for the comparison to say anything.

    Examples
    --------
    >>> finer_enough(1000, 4000, 2), finer_enough(1000, 1100, 2), finer_enough(1000, 1000, 1)
    (True, False, False)
    >>> finer_enough(1000, 250, 2), finer_enough(1000, 250, 2, finer=False)
    (False, True)
    """
    ratio = after / before if finer else before / max(after, 1)
    return ratio >= LEAST_FACTOR**dimension


# --------------------------------------------------------------------------- what it takes


@dataclass(frozen=True, slots=True)
class Cost:
    """About what the second run takes.

    Parameters
    ----------
    cells : int
        Its cells.
    seconds : tuple of float, optional
        The least and the most time; ``None`` when the first run did not tell its own.
    memory : float, optional
        The most memory, in GB.
    """

    cells: int
    seconds: tuple[float, float] | None
    memory: float | None


STARTING_S = 10.0
"""Part of a run that does not grow with the mesh: the compilation of the equations."""


def cost(manifest: Mapping[str, Any], dimension: int, ratio: float) -> Cost:
    """Estimate the second run from the first one and how many times its cells there will be."""
    cells = int(_mapping(manifest.get("mesh")).get("cells") or 0)
    seconds = None
    took = manifest.get("elapsed_s")
    if isinstance(took, int | float) and took > 0:
        fixed = min(STARTING_S, 0.9 * took)
        grows = took - fixed
        most = {1: 1.0, 2: 1.5, 3: 2.0}[dimension]
        ends = sorted((fixed + grows * ratio, fixed + grows * ratio**most))
        seconds = ends[0], ends[1]
    unknowns = _mapping(manifest.get("engine")).get("unknowns")
    memory = None
    if isinstance(unknowns, int | float) and unknowns > 0:
        memory = _memory(unknowns * ratio, dimension)
    return Cost(about(cells * ratio), seconds, memory)


def _memory(unknowns: float, dimension: int) -> float:
    """Return about the most GB that the direct solver takes for a number of unknowns.

    Fitted from above to runs of one process of up to 193 000 unknowns in 2D (0.69 GB) and 67 000
    in 3D (0.83 GB), measured on 2026-12-29 (ADR 0078).
    """
    if dimension < 3:
        return 0.3 + 140e-9 * unknowns * max(math.log2(unknowns), 1)
    return 0.3 + 230e-9 * math.pow(unknowns, 4 / 3)


def about(count: float) -> int:
    """Return an estimate with the two digits that it is good for."""
    whole = round(count)
    return round(whole, 2 - len(str(whole))) if whole > 99 else whole


# --------------------------------------------------------------------------- the folders


def model_folder(results: RunResults, model: Path | None) -> Path:
    """Return the folder of the model of some results: its files are given from there.

    Parameters
    ----------
    results : RunResults
        The results.
    model : Path or None
        The file open in the window, which it most often is.

    Raises
    ------
    CannotCheckError
        If the model is not found.
    """
    name = model_name(results)
    if name:
        own = results.folder.resolve()
        near = [folder for folder in list(own.parents)[:4] if (folder / name).is_file()]
        if near:
            return near[0]
        if model is not None and model.name == name and model.is_file():
            return model.resolve().parent
    raise CannotCheckError(
        tr("The file {0} of the model is no longer near its results.").format(name or "?")
    )


def model_name(results: RunResults) -> str:
    """Return the name of the file of the model; of a second mesh, that of the user's own."""
    own = _mark(results.folder).get("model")
    file = own or _mapping(results.manifest.get("model")).get("file") or ""
    return PurePosixPath(str(file).replace("\\", "/")).name


def results_folder(of: Path) -> Path:
    """Return a folder for the second mesh beside that of the first; one of the user's is kept."""
    name, first = of.name, 1
    if made_by_a_check(of) and (made := _MADE.fullmatch(name)):
        name, first = made[1], int(made[2] or 1) + 1  # checked again: m_finer_mesh_2
    for number in range(first, first + 1000):
        folder = of.with_name(f"{name}_finer_mesh{'' if number == 1 else f'_{number}'}")
        if not folder.exists() or made_by_a_check(folder):
            return folder
    raise CannotCheckError(tr("There is no free name for the results of the finer mesh."))


def made_by_a_check(folder: Path) -> bool:
    """Return whether these results are of the second mesh of a check, and not of the user's."""
    return (folder / MARK_FILE).is_file()


def clear(folder: Path) -> None:
    """Remove a folder that a check made, and no other."""
    if made_by_a_check(folder):
        # The mark goes last: a folder that cannot be emptied now is still known the next time.
        for item in folder.iterdir():
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
            elif item.name != MARK_FILE:
                item.unlink(missing_ok=True)
        (folder / MARK_FILE).unlink(missing_ok=True)
        folder.rmdir()


def prepare(folder: Path, model: str) -> None:
    """Make the folder of the second mesh, empty but for its mark, with the name of the model."""
    clear(folder)
    folder.mkdir(parents=True)
    (folder / MARK_FILE).write_text(json.dumps({"model": model}) + "\n", encoding="utf-8")


def keep(folder: Path, comparison: Comparison) -> None:
    """Write what changed beside the results of the second mesh, for a check that goes on."""
    changes = [[list(row.key), row.growth] for row in comparison.rows if row.growth is not None]
    cells = [comparison.before, comparison.after]
    data = {**_mark(folder), "cells": cells, "changes": changes}
    (folder / MARK_FILE).write_text(json.dumps(data) + "\n", encoding="utf-8")


def kept(folder: Path) -> dict[Key, float]:
    """Return what had changed when the results in a folder were made by a check."""
    try:
        changes = _mark(folder).get("changes") or ()
        return {tuple(map(str, key)): float(value) for key, value in changes}
    except (ValueError, TypeError):
        return {}


def _mark(folder: Path) -> dict[str, Any]:
    try:
        data = json.loads((folder / MARK_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def written(content: Mapping[str, Any]) -> str:
    """Return the text of the copy of the model, which its reader reads as the same values."""
    note = "# Made by the Omphys window to check the mesh. It removes this file by itself.\n"
    return note + str(yaml.safe_dump(dict(content), sort_keys=False, allow_unicode=True))


def read_run(manifest: Path) -> RunResults:
    """Read the manifest of the second run; its pictures are not needed here."""
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ResultsError(tr("cannot read {0}: {1}").format(MANIFEST_FILE, error)) from error
    return RunResults(manifest.parent, data, ())


# --------------------------------------------------------------------------- what changed


class Size(Enum):
    """How much a number changed."""

    LITTLE = auto()
    SOME = auto()
    MUCH = auto()

    @classmethod
    def of(cls, change: float) -> Size:
        """Return the size of a change, given as a part of one."""
        return cls.LITTLE if change <= SMALL else cls.SOME if change <= LARGE else cls.MUCH


@dataclass(frozen=True, slots=True)
class Row:
    """A number on the two meshes.

    Parameters
    ----------
    key : tuple of str
        What it is, the same in every run of the model.
    what : str
        Its name in words.
    before, after : float
        Its value on the first mesh and on the second, in the unit shown.
    unit : str
        The unit shown.
    change : float
        How much it changed, as a part of one: of its own value; of the range of the temperatures
        for one; of the farthest from zero of the two ends of a field for each of them; and of
        the largest value of its kind for a value that is nearly zero.
    zero : bool, optional
        Whether it is nearly zero.
    peak : bool, optional
        Whether it is the largest or the smallest value of a field, wherever that is.
    growth : float, optional
        For a peak, its change with a sign: above zero when it got further out.
    settles : bool, optional
        ``False`` for a peak that grew in the check before too, and as much.
    """

    key: Key
    what: str
    before: float
    after: float
    unit: str
    change: float
    zero: bool = False
    peak: bool = False
    growth: float | None = None
    settles: bool = True

    @property
    def size(self) -> Size:
        """How much it changed."""
        return Size.of(self.change)

    @property
    def grows(self) -> bool:
        """Whether it is a peak that a finer mesh makes much larger."""
        return self.peak and not self.zero and (self.growth or 0.0) > LARGE


@dataclass(frozen=True, slots=True)
class Comparison:
    """The numbers of a model on two meshes, those that changed most first.

    Parameters
    ----------
    rows : tuple of Row
        The numbers.
    before, after : int
        The cells of the first mesh and of the second.
    dimension : int
        1, 2 or 3.
    finer : bool, optional
        Whether the second mesh is the finer one.
    transient : bool, optional
        Whether time passes in the model.
    temperatures : bool, optional
        Whether some number is a temperature, compared with their range.
    same : bool, optional
        Whether both runs read the same files with the same version of Omphys.
    lost : int, optional
        How many numbers only one of the runs has.
    """

    rows: tuple[Row, ...]
    before: int
    after: int
    dimension: int
    finer: bool = True
    transient: bool = False
    temperatures: bool = False
    same: bool = True
    lost: int = 0

    @property
    def meshes_differ(self) -> bool:
        """Whether the second mesh is different enough to say anything."""
        return finer_enough(self.before, self.after, self.dimension, finer=self.finer)

    @property
    def largest(self) -> float:
        """The largest change."""
        return max((row.change for row in self.rows), default=0.0)

    @property
    def largest_away(self) -> float:
        """The largest change of a number that is not a peak that grows."""
        return max((row.change for row in self.rows if not row.grows), default=0.0)

    @property
    def growing(self) -> tuple[Row, ...]:
        """The peaks that a finer mesh makes much larger."""
        return tuple(row for row in self.rows if row.grows)


@dataclass(frozen=True, slots=True)
class _Number:
    """A number of one run, in SI."""

    what: str
    value: float
    unit: str
    physics: str = ""
    name: str = ""
    kind: Key = ()
    """Those of the same kind are compared in size, to tell which are nearly zero."""
    place: str = ""
    """For the largest and the smallest value: of what line or region, or of the whole field."""
    outwards: int = 0
    """1 for the largest value of a field, -1 for the smallest, 0 for a number at a place."""
    time: float | None = None
    size: float = 0.0
    """Its largest size over time, where it was followed."""
    quantity: str = ""
    """What the manifest calls it, where it is not a field: its unit is chosen by that name."""


def compare(
    first: RunResults,
    second: RunResults,
    *,
    finer: bool = True,
    units: ShownUnits | None = None,
    titles: TypeTitles | None = None,
) -> Comparison:
    """Compare the numbers of two runs of a model that differ in the mesh alone.

    Parameters
    ----------
    first, second : RunResults
        The runs. Growth that a check before found is read from the folder of the first.
    finer : bool, optional
        Whether the second mesh is the finer one.
    units : ShownUnits, optional
        The units that the window shows.
    titles : callable, optional
        Gives the title of a type of physics.
    """
    old, new = _numbers(first, titles), _numbers(second, titles)
    _follow(first, second, old, new, titles)
    sizes, extents, suits = _sizes(old, new), _extents(old), _suits(old.values())
    span = _temperatures(first.manifest, old)
    earlier = kept(first.folder)
    rows, temperatures = [], False
    for key, a in old.items():
        b = new.get(key)
        if b is None or not _same_time(a.time, b.time):
            continue
        range_ = span.get(a.physics) if _is_temperature(a) else None
        temperatures = temperatures or range_ is not None
        whole = extents.get((*a.kind, a.place)) if a.outwards else a.size or abs(a.value)
        rows.append(
            _row(
                key,
                a,
                b,
                sizes[a.kind],
                suits,
                range_ or whole,
                range_ is not None,
                units,
                finer,
                earlier.get(key),
            )
        )
    rows.sort(key=lambda row: (row.zero and row.size is Size.LITTLE, -row.change))
    return Comparison(
        rows=tuple(rows),
        before=_cells(first),
        after=_cells(second),
        dimension=_dimension(first),
        finer=finer,
        transient=_transient(first.manifest),
        temperatures=temperatures,
        same=_inputs(first.manifest) == _inputs(second.manifest),
        lost=len(old.keys() | new.keys()) - len(rows),
    )


def _row(
    key: Key,
    a: _Number,
    b: _Number,
    size: float,
    suits: Mapping[tuple[str, str], float],
    whole: float | None,
    temperature: bool,
    units: ShownUnits | None,
    finer: bool,
    earlier: float | None,
) -> Row:
    """Compare a number; ``size`` is the largest of its kind, ``whole`` what it is a part of."""
    difference = b.value - a.value
    own = max(abs(a.value), abs(b.value), a.size)
    zero = not temperature and own < NEARLY_ZERO * size
    if size < NOTHING:
        zero, change = True, 0.0
    else:
        change = abs(difference) / (size if zero else whole or own)
    growth = None
    if a.outwards:
        outwards = difference if finer else -difference  # towards the finer mesh
        larger = abs(b.value) > abs(a.value) if finer else abs(a.value) > abs(b.value)
        # The smallest stress that falls towards zero is no peak; a temperature has no zero.
        grew = outwards * a.outwards > 0 and (larger or temperature)
        growth = change if grew else -change
    grew_again = (
        growth is not None
        and earlier is not None
        and earlier > SMALL
        and growth >= STILL_GROWING * earlier
    )
    shown = _scale(a, suits, units)
    return Row(
        key,
        a.what,
        shown.value(a.value),
        shown.value(b.value),
        shown.label(a.unit),
        change,
        zero=zero,
        peak=bool(a.outwards),
        growth=growth,
        settles=not grew_again,
    )


def _scale(
    number: _Number, suits: Mapping[tuple[str, str], float], units: ShownUnits | None
) -> Scale:
    """Return the unit of a number: the one that the pages of the results show it in."""
    if units is None:
        return SI
    if number.name:
        return units.of(number.physics, number.name, number.unit)
    size = suits.get((number.quantity, number.unit))
    return units.scale(Measured(number.physics, number.quantity, number.unit, size))


def _suits(numbers: Iterable[_Number]) -> dict[tuple[str, str], float]:
    """Return the size that the unit of each quantity is chosen by, as in the tables of the run.

    One unit for all of a name: by the largest, but by the smallest for the modes, of which the
    first ones matter.
    """
    found: dict[tuple[str, str], float] = {}
    for n in numbers:
        if n.quantity and n.value:
            what, size = (n.quantity, n.unit), abs(n.value)
            pick = min if n.quantity in _MODES else max
            found[what] = pick(found.get(what, size), size)
    return found


def _numbers(results: RunResults, titles: TypeTitles | None) -> dict[Key, _Number]:
    """Return every number of a run that matters, by what it is."""
    manifest = results.manifest
    several = len(_mapping(manifest.get("physics"))) > 1
    steps = {
        (e.get("study"), e.get("step"))
        for kind in ("fields", "probes", "boundary_quantities", "region_quantities", "modes")
        for e in _entries(manifest, kind)
        if "step" in e
    }

    def named(entry: Mapping[str, Any], text: str) -> str:
        text = text[:1].upper() + text[1:]
        if several and entry.get("physics"):
            text = f"{results.physics_label(str(entry['physics']), titles)}: {text}"
        if len(steps) > 1:
            text += tr(" ({0}, step {1})").format(entry.get("study"), entry.get("step"))
        return text

    found: dict[Key, _Number] = {}

    def add(
        entry: Mapping[str, Any], rest: Iterable[Any], what: str, value: Any, **more: Any
    ) -> None:
        if isinstance(value, bool) or not isinstance(value, int | float):
            return
        if not math.isfinite(value):
            return
        place = (entry.get("study"), entry.get("step"), entry.get("physics"))
        time = entry.get("time")
        found[tuple(map(str, (*place, *rest)))] = _Number(
            named(entry, what),
            float(value),
            str(more.pop("unit", entry.get("unit")) or ""),
            physics=str(entry.get("physics")),
            time=float(time) if isinstance(time, int | float) else None,
            **more,
        )

    for entry in _entries(manifest, "fields"):
        name = str(entry.get("name"))
        words, kind = field_words(name), _kind(entry, name)
        for end, outwards, text in (("max", 1, _LARGEST), ("min", -1, _SMALLEST)):
            value, what = entry.get(end), tr(text).format(words)
            add(entry, ("field", name, end), what, value, name=name, kind=kind, outwards=outwards)
    for entry in _entries(manifest, "probes"):
        _add_probe(entry, add)
    fields = {(str(e.get("physics")), str(e.get("name"))) for e in _entries(manifest, "fields")}
    content = _mapping(_mapping(manifest.get("model")).get("content"))
    output = _mapping(content.get("output"))
    asked = {
        "region_quantities": _mapping(output.get("region_integrals")),
        "boundary_quantities": _mapping(output.get("boundary_integrals")),
    }
    for group, place in (("boundary_quantities", "boundary"), ("region_quantities", "region")):
        for entry in _entries(manifest, group):
            name, where = str(entry.get("name")), entry.get(place)
            sides = [str(entry[side]) for side in ("from", "to") if entry.get(side)]
            kind = _kind(entry, "quantity", str(entry.get("unit")))
            what, field, outwards = field_words(name), "", 0
            parts = _OF_A_REGION.fullmatch(name)
            if parts and (str(entry.get("physics")), parts["field"]) in fields:
                field = parts["field"]
                text, outwards = _ENDS.get(parts["end"], (_MEAN, 0))
                what, kind = tr(text).format(field_words(field)), _kind(entry, field)
            elif name in asked[group]:  # the largest value of an expression of the user
                _, outwards = _ENDS.get(
                    str(_mapping(asked[group][name]).get("operation")), ("", 0)
                )
            if where is not None:
                what = tr("{0} at {1}").format(what, " ".join([str(where), *sides[:1]]))
            rest = (group, name, where, *sides)
            value = entry.get("value")
            more = {"name": field, "kind": kind, "outwards": outwards, "quantity": name}
            add(entry, rest, what, value, place=f"{name} {where}", **more)
    for entry in _entries(manifest, "modes"):
        for key, unit in _OF_A_MODE:
            if isinstance(entry.get(key), int | float):
                if entry.get("flag") != "rigid":
                    what = tr("{0} of mode {1}").format(tr(key.replace("_", " ")), entry["mode"])
                    kind = _kind(entry, "mode", key)
                    more = {"unit": unit, "kind": kind, "quantity": key}
                    add(entry, ("mode", entry["mode"]), what, entry[key], **more)
                break
    return found


_LARGEST, _SMALLEST, _MEAN = later("largest {0}"), later("smallest {0}"), later("mean {0}")
_ENDS = {"max": (_LARGEST, 1), "min": (_SMALLEST, -1)}
_OF_A_REGION = re.compile(r"(?P<field>.+)_(?P<end>min|max|mean)")
"""How the engine calls the aggregates of a field in a region (ADR 0040)."""
_OF_A_MODE = (("frequency", "Hz"), ("load_factor", ""), ("decay_rate", "1/s"))
_MODES = {key for key, _ in _OF_A_MODE}
_MODE_WORDS = (later("frequency"), later("load factor"), later("decay rate"))


def _add_probe(entry: Mapping[str, Any], add: Any) -> None:
    name, probe = str(entry.get("field")), str(entry.get("probe"))
    parts = [str(p) for p in entry.get("components") or ()]
    line = entry.get("kind") == "line"
    ends = (("max", 1, _LARGEST), ("min", -1, _SMALLEST)) if line else (("value", 0, "{0}"),)
    for end, outwards, text in ends:
        values = entry.get(end)
        for index, value in enumerate(values if isinstance(values, list) else [values]):
            part = parts[index] if index < len(parts) else ""
            words = tr(text).format(f"{field_words(name)} {part}".strip())
            what = (tr("{0} along {1}") if line else tr("{0} at {1}")).format(words, probe)
            rest = ("probe", name, part, probe, end)
            more = {"name": name, "kind": _kind(entry, name), "outwards": outwards}
            add(entry, rest, what, value, place=probe, **more)


def _follow(
    first: RunResults,
    second: RunResults,
    old: dict[Key, _Number],
    new: dict[Key, _Number],
    titles: TypeTitles | None,
) -> None:
    """Take each point probe at the instant in which it changed most, not at the last one."""
    others = {s.label: s for s in probe_series(second, titles)}
    for series in probe_series(first, titles):
        other = others.get(series.label)
        if series.line or other is None or not any("time" in e for e in series.entries):
            continue
        try:
            a, b = read_probes(series), read_probes(other)
        except ResultsError:
            continue  # the last instant, from the manifest, is still compared
        pairs = _same_instants(a.times, b.times)
        for entry in series.entries:
            probe, name = str(entry.get("probe")), str(entry.get("field"))
            parts = [str(p) for p in entry.get("components") or ()] or [""]
            place = (entry.get("study"), entry.get("step"), entry.get("physics"))
            key = tuple(map(str, (*place, "probe", name, parts[series.component], probe, "value")))
            if key not in old or key not in new or probe not in a.values or probe not in b.values:
                continue
            seen = [
                (a.times[i], a.values[probe][i][0][series.component],
                 b.values[probe][j][0][series.component])
                for i, j in pairs
            ]  # fmt: skip
            seen = [s for s in seen if math.isfinite(s[1]) and math.isfinite(s[2])]
            if not seen:
                continue
            time, x, y = max(seen, key=lambda s: abs(s[2] - s[1]))
            size = max(max(abs(s[1]), abs(s[2])) for s in seen)
            what = tr("{0}, at {1} s").format(old[key].what, f"{time:.4g}")
            for numbers, value in ((old, x), (new, y)):
                n = numbers[key]
                numbers[key] = _Number(
                    what, value, n.unit, n.physics, n.name, n.kind, time=time, size=size
                )


def _same_instants(a: Sequence[float], b: Sequence[float]) -> list[tuple[int, int]]:
    """Return the places of the instants that both have: steps that adapt may differ."""
    pairs, j = [], 0
    for i, time in enumerate(a):
        while j < len(b) and b[j] < time and not _same_time(time, b[j]):
            j += 1
        if j < len(b) and _same_time(time, b[j]):
            pairs.append((i, j))
    return pairs


def _same_time(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return a is b
    return math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-12)


def _kind(entry: Mapping[str, Any], *more: str) -> Key:
    return tuple(map(str, (entry.get("study"), entry.get("step"), entry.get("physics"), *more)))


def _sizes(*runs: Mapping[Key, _Number]) -> dict[Key, float]:
    """Return the largest size of each kind of number."""
    sizes: dict[Key, float] = {}
    for numbers in runs:
        for n in numbers.values():
            sizes[n.kind] = max(sizes.get(n.kind, 0.0), abs(n.value), n.size)
    return sizes


def _extents(numbers: Mapping[Key, _Number]) -> dict[Key, float]:
    """Return how far from zero each field goes, in the whole and in each line and region.

    The smallest stress of a part is of no use by itself, and near zero its percentage is any.
    """
    found: dict[Key, float] = {}
    for n in numbers.values():
        if n.outwards:
            key = (*n.kind, n.place)
            found[key] = max(found.get(key, 0.0), abs(n.value))
    return found


def _is_temperature(number: _Number) -> bool:
    return number.unit == "K" and (is_temperature(number.name) or not number.name)


def _temperatures(manifest: Mapping[str, Any], numbers: Mapping[Key, _Number]) -> dict[str, float]:
    """Return for each physics how far apart its temperatures are, in K.

    Those of the solution, and those that the model gives (what is around, the start): 1 K is
    little in 300 K, and much where nothing is more than 5 K warmer than the air. A physics whose
    temperatures are all the same is left out: its numbers are compared with themselves.
    """
    found: dict[str, list[float]] = {}
    for number in numbers.values():
        if _is_temperature(number):
            found.setdefault(number.physics, []).append(number.value)
    content = _mapping(_mapping(manifest.get("model")).get("content"))
    for physics, values in found.items():
        values.extend(_given_temperatures(_mapping(content.get("physics")).get(physics)))
    spans = {physics: max(v) - min(v) for physics, v in found.items()}
    return {physics: span for physics, span in spans.items() if span > 1e-6}


def _given_temperatures(value: Any, key: str = "") -> Iterator[float]:
    if isinstance(value, Mapping):
        for name, item in value.items():
            yield from _given_temperatures(item, str(name))
    elif isinstance(value, list):
        for item in value:
            yield from _given_temperatures(item, key)
    elif is_temperature(key):
        split = split_quantity(value)
        kelvin = convert(split.number, split.unit, "K") if split and split.unit else None
        if kelvin is not None:
            yield float(kelvin)


def _transient(manifest: Mapping[str, Any]) -> bool:
    groups = ("fields", "probes", "boundary_quantities", "region_quantities")
    return any("time" in entry for group in groups for entry in _entries(manifest, group))


def _cells(results: RunResults) -> int:
    return int(_mapping(results.manifest.get("mesh")).get("cells") or 0)


def _dimension(results: RunResults) -> int:
    content = _mapping(_mapping(results.manifest.get("model")).get("content"))
    return DIMENSIONS.get(str(_mapping(content.get("geometry")).get("space")), 2)


def _inputs(manifest: Mapping[str, Any]) -> tuple[Any, ...]:
    """Return what tells that two runs read the same: the version and the hashes of the files."""
    hashes = [
        sorted(re.findall(r'"sha256": "(\w+)"', json.dumps(manifest.get(key))))
        for key in ("geometry", "library_materials", "coupling_data")
    ]
    return manifest.get("omphys_version"), hashes


def _entries(manifest: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    return [e for e in manifest.get(key) or () if isinstance(e, Mapping)]


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


# --------------------------------------------------------------------------- in words


def percent(change: float) -> str:
    """Write a part of one as a percentage, with the digits that mean something.

    Examples
    --------
    >>> [percent(c) for c in (0.0, 3e-6, 0.00312, 0.0264, 0.254, 30.0)]
    ['0 %', '< 0.01 %', '0.31 %', '2.6 %', '25 %', '> 1000 %']
    """
    if change == 0:
        return "0 %"
    if change < 1e-4:
        return "< 0.01 %"
    if change > 10:
        return "> 1000 %"
    return f"{change * 100:.0f} %" if change >= 0.0995 else f"{change * 100:.2g} %"


def values(row: Row) -> tuple[str, str]:
    """Write the two values of a row, with enough digits to tell them apart."""
    pair = "", ""
    for digits in (4, 5, 6, 7):
        pair = f"{row.before:.{digits}g}", f"{row.after:.{digits}g}"
        if row.change < 1e-4 or row.zero or pair[0] != pair[1]:
            break
    return pair


def lasting(seconds: float) -> str:
    """Write a duration roughly, as an estimate deserves."""
    if seconds < 50:
        return tr("less than a minute")
    if seconds < 90:
        return tr("1 minute")
    if seconds < 5400:
        return tr("{0} minutes").format(about(seconds / 60))
    return tr("{0} hours").format(f"{seconds / 3600:.2g}")


def verdict(comparison: Comparison) -> tuple[str, tuple[str, ...]]:
    """Return what the comparison means: one sentence, and what the user should know besides.

    It never says that a result is right.
    """
    c = comparison
    if not c.same:
        return tr("These two runs cannot be compared."), (
            tr(
                "A file of the model, or the version of Omphys, changed since the first run. "
                "Run the model again, and check the mesh then."
            ),
        )
    if not c.meshes_differ:
        return tr("This check says nothing: the second mesh came out almost the same."), (
            tr("Write smaller sizes for the cells by hand, in Mesh, run the model, and compare."),
        )
    if not c.rows:
        return tr("There is no number to compare."), (
            tr("Add a probe where the result matters to you, run the model, and check again."),
        )
    growing = c.growing
    worst, away = percent(c.largest), percent(c.largest_away)
    size = Size.of(c.largest)
    notes = []
    if (
        growing
        and Size.of(c.largest_away) is Size.LITTLE
        and len(growing) < sum(not row.zero for row in c.rows)
    ):
        title = tr("Only the extreme values depend on the mesh: they changed by up to {0}.")
        title = title.format(worst)
        notes.append(tr("The other numbers changed by {0} at most.").format(away))
    elif size is Size.LITTLE:
        title = tr("The numbers hardly changed: {0} at most.").format(worst)
        notes.append(tr("The mesh is probably not the main source of error."))
    elif size is Size.SOME:
        title = tr("The numbers changed by up to {0}.").format(worst)
        notes.append(tr("If that is too much for you, use a finer mesh."))
    else:
        title = tr("The numbers still depend on the mesh: they changed by up to {0}.").format(
            worst
        )
        notes.append(tr("Do not rely on them yet: use a finer mesh, and check again."))
    if growing:
        stuck = [row for row in growing if not row.settles]
        text = (
            tr("Grew again as much as in the check before, and does not settle: {0}.")
            if stuck
            else tr("Grew with the finer mesh: {0}.")
        )
        notes.append(
            text.format("; ".join(row.what for row in (stuck or growing)[:2]))
            + " "
            + tr(
                "At a sharp inner corner, or where a load or a support ends, such a value may "
                "grow with every finer mesh. Look at a point a little away from it."
            )
        )
    if c.temperatures:
        notes.append(
            tr("Changes of temperature are parts of the range of temperatures in the model.")
        )
    if c.transient:
        notes.append(
            tr(
                "The time step was not checked: run the model with half the step, too, and "
                "compare."
            )
        )
    if c.lost:
        notes.append(tr("Numbers that only one of the runs has: {0}.").format(c.lost))
    notes.append(
        tr(
            "This does not say that the result is right: the materials, the loads and the "
            "supports are for you to check."
        )
    )
    return title, tuple(notes)
