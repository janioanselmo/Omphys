"""A FreeCAD document as the geometry: what it offers, and the fields that use it (ADR 0067, §4).

The report of the document (``api.freecad_document``) lists its solids and groups, its named
faces (``SubShapeBinder``) and the cells of its Spreadsheets. :func:`choose` writes the regions
and boundaries chosen from it, and :mod:`omphys_gui.model.forms`
makes the maps of ``geometry.source`` a field for each region, boundary, interface and cell.

No Qt here (import-linter).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ruamel.yaml.comments import CommentedMap

from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.geometry import declared, flow, source_kind, unused_name
from omphys_gui.model.language import later, tr

if TYPE_CHECKING:
    from omphys.interfaces.api import DocumentReport

SOURCE: KeyPath = ("geometry", "source")
CELLS: KeyPath = (*SOURCE, "cells")

SOLIDS, FACES = "solids", "faces"
"""What a field of names picks from the document (``FieldSpec.picks``)."""

PICKS: Mapping[str, str] = {"regions": SOLIDS, "boundaries": FACES, "interfaces": FACES}
"""By map of the source, which labels its entries take."""

HELP: Mapping[str, str] = {
    "regions": later(
        "Labels of solids, bodies or groups of the document; the region's name by default."
    ),
    "boundaries": later(
        "Labels of SubShapeBinders of the document; the boundary's name by default. "
        "A plane or a box, {plane: {x: 40 mm}}, is written in the YAML tab."
    ),
    "interfaces": later(
        "Labels of SubShapeBinders of the document; left empty, it takes every face "
        "between its two regions."
    ),
}

_ILLEGAL = re.compile(r"[^A-Za-z0-9_.-]+")
_LONGEST = 64


@dataclass(frozen=True, slots=True)
class Choice:
    """A label of the document that the model can use, or why it cannot.

    Parameters
    ----------
    label : str
        The label in FreeCAD's tree.
    what : str
        What it is, in a few words.
    name : str
        A name for it in the model.
    marked : bool
        Whether to propose it: a solid that nothing else is made of, or named faces.
    problem : str
        Why it cannot be used; empty if it can.
    """

    label: str
    what: str
    name: str
    marked: bool
    problem: str = ""


def document_file(source: Any, base_folder: Path) -> Path | None:
    """Return the FreeCAD document of a ``geometry.source``; ``None`` if it has none."""
    if source_kind(source) != "freecad" or not isinstance(source["freecad"], str):
        return None
    path = Path(source["freecad"])
    return path if path.is_absolute() else base_folder / path


def sets_cells(source: Any) -> bool:
    """Whether a ``geometry.source`` has values for cells, so that FreeCAD may be called."""
    return source_kind(source) == "freecad" and bool(source.get("cells"))


def read_report(file: Path) -> DocumentReport:
    """Read what a document offers.

    Raises
    ------
    Exception
        The refusal of the reader (``SimulationError``), with the reason.
    """
    from omphys.interfaces import api

    return api.freecad_document(file)


def model_name(label: str, taken: Iterable[str]) -> str:
    """Return a name that a model takes, near a label and not taken.

    Examples
    --------
    >>> model_name("Plate", ()), model_name("Chapa de aço 2", ()), model_name("2nd", ["n_2nd"])
    ('Plate', 'Chapa_de_aco_2', 'n_2nd_2')
    """
    plain = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode()
    name = _ILLEGAL.sub("_", plain).strip("_.-")
    if not name[:1].isalpha():
        name = f"n_{name}".rstrip("_")
    return unused_name(taken, name[: _LONGEST - 4])


def used(document: ModelDocument, blocks: Iterable[str]) -> set[str]:
    """Return the labels that the model uses already in some maps of the source."""
    found: set[str] = set()
    for block in blocks:
        names = {str(name) for name in declared(document, block)}
        entries = document.value((*SOURCE, block))
        entries = entries if isinstance(entries, Mapping) else {}
        if block != "interfaces":  # without an entry, the name is the label
            found |= names - set(map(str, entries))
        for value in entries.values():
            found.update(_labels(value) or ())
    return found


def choices(document: ModelDocument, report: DocumentReport) -> tuple[list[Choice], list[Choice]]:
    """Return the solids and the faces of the document that the model does not use yet."""
    names = {n for kind in PICKS for n in declared(document, kind)}
    solids, faces = [], []
    gone = used(document, ("regions",))
    for item in report.solids:
        if item.label in gone:
            continue
        what = tr("group: {0}").format(", ".join(item.solids)) if item.group else tr("solid")
        if item.operand:
            what = tr("solid, part of another one")
        marked = not (item.problem or item.group or item.operand)
        name = model_name(item.label, names)
        names.add(name)
        solids.append(Choice(item.label, what, name, marked, item.problem))
    gone = used(document, ("boundaries", "interfaces"))
    for binder in report.faces:
        if binder.label in gone:
            continue
        what = tr("1 face") if binder.count == 1 else tr("{0} faces").format(binder.count)
        name = model_name(binder.label, names)
        names.add(name)
        problem = binder.problem
        faces.append(Choice(binder.label, what, name, not problem, problem))
    return solids, faces


def choose(
    document: ModelDocument,
    regions: Sequence[tuple[str, str]],
    faces: Sequence[tuple[str, str]],
) -> None:
    """Declare regions and boundaries, each a name and a label of the document.

    A name given twice, or that the model has, takes the labels together. The name of an
    interface of the model takes the faces for it.

    Raises
    ------
    DocumentError
        If a name is empty, is used for a region and for faces, or selects by a plane or a
        box, before anything is written.
    """
    interfaces = declared(document, "interfaces")
    wanted: dict[tuple[str, str], list[str]] = {}
    for name, label in regions:
        wanted.setdefault(("regions", name), []).append(label)
    for name, label in faces:
        block = "interfaces" if name in interfaces else "boundaries"
        wanted.setdefault((block, name), []).append(label)
    for block, name in wanted:
        if not name:
            raise DocumentError(tr("a region or a boundary needs a name"))
        others = [b for b in PICKS if (b == "regions") != (block == "regions")]
        if any(name in declared(document, b) or (b, name) in wanted for b in others):
            raise DocumentError(tr("{0!r} cannot name both a region and faces").format(name))
        if _labels(document.value((*SOURCE, block, name))) is None:
            raise DocumentError(tr("{0!r} is selected by a plane or a box already").format(name))
    for (block, name), labels in wanted.items():
        _declare(document, block, name)
        before = _labels(document.value((*SOURCE, block, name))) or ()
        together = list(dict.fromkeys((*before, *labels)))
        if not isinstance(document.value((*SOURCE, block)), Mapping):
            document.set_value((*SOURCE, block), CommentedMap())
        value = together[0] if len(together) == 1 else flow(together)
        document.set_value((*SOURCE, block, name), value)


def _declare(document: ModelDocument, block: str, name: str) -> None:
    names = declared(document, block)
    if name in names:
        return
    current = document.value(("geometry", block))
    if isinstance(current, list):
        document.set_value(("geometry", block, len(current)), name)
    else:
        document.set_value(("geometry", block), flow([*names, name]))


def _labels(value: Any) -> tuple[str, ...] | None:
    """Return the labels of an entry of the source; ``None`` for a plane or a box."""
    if isinstance(value, str):
        return (value,)
    if isinstance(value, Mapping):
        return None
    return tuple(map(str, value)) if isinstance(value, Sequence) else ()


def labels(report: DocumentReport | None, picks: str) -> tuple[str, ...]:
    """Return the labels a field offers. One with a comma cannot be typed in a list of names."""
    if report is None:
        return ()
    found = report.solids if picks == SOLIDS else report.faces
    return tuple(item.label for item in found if not item.problem and "," not in item.label)


def named(value: Any) -> bool:
    """Whether an entry can be edited as a list of labels."""
    found = _labels(value)
    return found is not None and not any("," in label for label in found)


def cell_values(report: DocumentReport | None, written: Any) -> dict[str, tuple[str, str]]:
    """Return the cells to edit, by key, each with its value in the file and its unit.

    Those that a model can set, and those that the model has already.
    """
    cells = {c.key: (c.value, c.unit) for c in (report.cells if report else ()) if not c.problem}
    same = {key.rpartition(".")[2]: key for key in cells if "." not in key}
    for key in map(str, written if isinstance(written, Mapping) else ()):
        if key in cells:
            continue
        plain = same.get(key.rpartition(".")[2], "")  # written Sheet.alias, listed as alias
        value = cells.pop(plain) if plain and plain not in written else ("", "")
        cells[key] = value
    return cells


def refused(report: DocumentReport) -> tuple[str, ...]:
    """Return why each label or cell of the document cannot be used."""
    problems = [
        *(item.problem for item in report.solids),
        *(item.problem for item in report.faces),
        *(item.problem for item in report.cells),
    ]
    return tuple(problem for problem in problems if problem)
