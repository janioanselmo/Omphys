"""What a FreeCAD document has to offer a model, for a list to choose from (ADR 0067, §4)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from omphys.infrastructure.freecad.cells import shown
from omphys.infrastructure.freecad.document import FreeCadDocument, read_document
from omphys.infrastructure.freecad.errors import FreeCadError


@dataclass(frozen=True, slots=True)
class DocumentSolids:
    """A label that a region can use: a solid, a body or a group.

    Parameters
    ----------
    label : str
        The label in FreeCAD's tree.
    group : bool
        Whether it stands for the solids that it holds.
    solids : tuple of str
        Labels of those solids; its own if it is one. Empty if it is refused.
    operand : bool
        Whether another solid is made out of it (the block that a hole was cut from).
    problem : str
        Why a region cannot use it; empty if it can.
    """

    label: str
    group: bool
    solids: tuple[str, ...]
    operand: bool
    problem: str = ""


@dataclass(frozen=True, slots=True)
class DocumentFaces:
    """A label that a boundary or an interface can use: a ``SubShapeBinder``.

    Parameters
    ----------
    label : str
        The label in FreeCAD's tree.
    count : int
        Number of faces it refers to; 0 if it is refused.
    problem : str
        Why it cannot be used; empty if it can.
    """

    label: str
    count: int
    problem: str = ""


@dataclass(frozen=True, slots=True)
class DocumentCell:
    """A cell of a Spreadsheet that has an alias.

    Parameters
    ----------
    key : str
        What ``geometry.source.cells`` calls it: the alias, or ``Label.alias`` if two have it.
    value : str
        What it holds, in FreeCAD's units (``40 mm``); empty if it is refused.
    unit : str
        That unit: ``mm``, ``deg`` or empty.
    problem : str
        Why a model cannot set it; empty if it can.
    """

    key: str
    value: str
    unit: str
    problem: str = ""


@dataclass(frozen=True, slots=True)
class DocumentReport:
    """The labels and cells of a FreeCAD document, in its order.

    Parameters
    ----------
    program : str
        Version of FreeCAD that saved it.
    solids : tuple of DocumentSolids
        What regions can use.
    faces : tuple of DocumentFaces
        What boundaries and interfaces can use.
    cells : tuple of DocumentCell
        What ``cells`` can set.
    """

    program: str
    solids: tuple[DocumentSolids, ...]
    faces: tuple[DocumentFaces, ...]
    cells: tuple[DocumentCell, ...]


def report_document(path: Path) -> DocumentReport:
    """Read a document and list its labels and cells, those refused with the reason.

    The reasons are those of a run. Neither Gmsh nor FreeCAD is needed.

    Raises
    ------
    FreeCadError
        If the file is not a FreeCAD document that can be read.
    """
    document = read_document(path)
    aliases = Counter(cell.alias for cell in document.cells)
    keys = [c.alias if aliases[c.alias] == 1 else f"{c.label}.{c.alias}" for c in document.cells]
    return DocumentReport(
        document.program,
        tuple(_solids(document, label) for label in _solid_labels(document)),
        tuple(_faces(document, label) for label in dict.fromkeys(document.binder_labels())),
        tuple(_cell(document, key) for key in dict.fromkeys(keys)),
    )


def _solid_labels(document: FreeCadDocument) -> tuple[str, ...]:
    """Labels for regions, and the links: they look like solids in FreeCAD, and are refused."""
    known = set(document.solid_labels())
    items = document.objects.values()
    return tuple(dict.fromkeys(i.label for i in items if i.label in known or i.is_link))


def _attempt[T](call: Callable[[], T]) -> tuple[T | None, str]:
    try:
        return call(), ""
    except FreeCadError as error:
        return None, str(error)


def _solids(document: FreeCadDocument, label: str) -> DocumentSolids:
    found, problem = _attempt(lambda: document.solids(label))
    items = [item for item in document.objects.values() if item.label == label]
    return DocumentSolids(
        label,
        all(not item.shape and not item.is_link for item in items),
        tuple(shape.label for shape in found or ()),
        any(document.is_operand(item) for item in items),
        problem,
    )


def _faces(document: FreeCadDocument, label: str) -> DocumentFaces:
    found, problem = _attempt(lambda: document.faces(label))
    return DocumentFaces(label, found.faces if found is not None else 0, problem)


def _cell(document: FreeCadDocument, key: str) -> DocumentCell:
    found, problem = _attempt(lambda: document.cell(key).value)
    if found is None:
        return DocumentCell(key, "", "", problem)
    value = shown(found)
    return DocumentCell(key, value, value.partition(" ")[2])
