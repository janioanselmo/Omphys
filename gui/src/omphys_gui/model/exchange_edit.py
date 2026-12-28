"""Edit what an interface of a co-simulation reads and writes (ADR 0053): no toolkit.

The keys that depend on the type of co-simulation are those its module declares, which the schema
gives in :data:`READ_FLAGS` and :data:`FLUX_FORMS`. A type that declares no form of a flow has its
``write`` as a YAML text, checked like the rest of the model.

Every function changes only the entry it is about, in the document, so the comments and the
order of the rest stay. An entry is told by its place, which another name does not change.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any

from ruamel.yaml.comments import CommentedMap

from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.geometry import unused_name
from omphys_gui.model.language import tr
from omphys_gui.model.validation import Finding

READ, WRITE = "read", "write"

INTERFACES: KeyPath = ("co_simulation", "interfaces")

DATA, SENDS, GIVEN = "(data)", "(sends)", "(given)"
"""Fields that are no key of the model: the name of an entry, what it sends and in which form."""

FIELD, FLUX = "field", "flux"
SOURCES = (FIELD, FLUX)
"""What an entry of ``write`` sends."""

NEW = "data"
"""The name of a new entry, until it has the one of the other program."""


READ_FLAGS = "x-omphys-read-flags"
"""Keyword of the schema of ``read``: the flags of an entry, each with its help."""

FLUX_FORMS = "x-omphys-flux-forms"
"""Keyword of the schema of ``write``: the ways to give a flow, each with its help."""

BOUNDARY_FLOWS = "x-omphys-boundary-flows"
"""Keyword of the schema of a physics: the flows it declares."""


def is_data(path: KeyPath) -> bool:
    """Whether a place is the ``read`` or the ``write`` of an interface, or is inside it."""
    return path[:2] == INTERFACES and len(path) > 3 and path[3] in (READ, WRITE)


def is_short(entry: Any, interface: Any) -> bool:
    """Whether an entry of ``read`` is a name and its unit alone (ADR 0065)."""
    return not isinstance(entry, Mapping) and on_regions(interface)


def on_regions(interface: Any) -> bool:
    """Whether an interface is of regions: one number per quantity, never a vector."""
    return isinstance(interface, Mapping) and "regions" in interface


def add_entry(document: ModelDocument, block: KeyPath, field: str = "") -> None:
    """Add an entry to a ``read`` or a ``write``, to be filled in.

    Parameters
    ----------
    document : ModelDocument
        The model.
    block : KeyPath
        The ``read`` or the ``write``.
    field : str, optional
        The field that a new entry of ``write`` sends, where only one is solved.
    """
    entries = document.value(block)
    short = block[-1] == READ and on_regions(document.value(block[:-1]))
    entry: Any = None
    if not short:
        keys = {"name": None, "unit": None} if block[-1] == READ else {FIELD: field or None}
        entry = _on_one_line(keys)
    if entries:
        document.set_value((*block, unused_name(map(str, entries), NEW)), entry)
    else:
        document.set_value(
            block, _on_one_line({NEW: None}) if short else CommentedMap({NEW: entry})
        )


def remove_entry(document: ModelDocument, block: KeyPath, name: str) -> None:
    """Take an entry out, and its ``read`` or ``write`` with the last one."""
    document.cut(block if list(document.value(block, ())) == [name] else (*block, name))


def set_field(
    document: ModelDocument, path: KeyPath, value: Any, forms: Sequence[str] = ()
) -> None:
    """Write one of :data:`DATA`, :data:`SENDS` and :data:`GIVEN` of an entry.

    Parameters
    ----------
    document : ModelDocument
        The model.
    path : KeyPath
        The ``read`` or the ``write``, the field and the place of the entry.
    value : Any
        A name, one of :data:`SOURCES` or one of the forms.
    forms : sequence of str, optional
        The ways to give a flow that the type declares.

    Raises
    ------
    DocumentError
        If the entry has gone or the name is taken.
    """
    block, key, place = path[:-2], path[-2], int(path[-1])
    names = [str(name) for name in document.value(block) or ()]
    if place >= len(names):
        raise DocumentError(tr("there is no such entry in {0}").format(block[-1]))
    entry = (*block, names[place])
    if key == DATA:
        document.rename(entry, str(value))
    elif key == SENDS:
        _send(document, entry, str(value), forms)
    else:
        _give(document, entry, str(value), forms)


def _send(document: ModelDocument, entry: KeyPath, source: str, forms: Sequence[str]) -> None:
    """Send a solved field or a boundary flow, which are not each other's names."""
    [other] = (each for each in SOURCES if each != source)
    _take_the_place(document, entry, source, (other,), None)
    if source == FIELD:  # the forms are of a flow
        for form in forms:
            document.remove((*entry, form))


def _give(document: ModelDocument, entry: KeyPath, form: str, forms: Sequence[str]) -> None:
    others = tuple(each for each in forms if each != form)
    _take_the_place(document, entry, form, others, True)


def _take_the_place(
    document: ModelDocument, entry: KeyPath, key: str, others: Sequence[str], value: Any
) -> None:
    """Write a key where another one was, so that its place and its comment stay."""
    written = document.value(entry) or {}
    if not isinstance(written, Mapping) or not written:
        document.set_value(entry, _on_one_line({key: value}))
        return
    there = [other for other in others if other in written]
    if there and key not in written:
        document.rename((*entry, there.pop(0)), key)
    document.set_value((*entry, key), value)
    for other in there:
        document.remove((*entry, other))


def _on_one_line(keys: Mapping[str, Any]) -> CommentedMap:
    made = CommentedMap(keys)
    made.fa.set_flow_style()
    return made


def located(
    finding: Finding,
    value_at: Callable[[KeyPath], Any],
    line_of: Callable[[KeyPath], int | None],
) -> Finding:
    """Take a problem of a whole interface, or of its ``read``, to the field it speaks of.

    The check says what is wrong with a unit or a name that is read at the interface, or at its
    ``read``, and quotes it in the message.

    Parameters
    ----------
    finding : Finding
        What was found.
    value_at : callable
        Gives the model's value at a key path.
    line_of : callable
        Gives the line of a key path in the text.
    """
    here = finding.path
    if here[:2] != INTERFACES or not (len(here) == 3 or here[3:] == (READ,)):
        return finding
    entries = value_at((*here[:3], READ))
    found: KeyPath = ()
    for name, entry in entries.items() if isinstance(entries, Mapping) else ():
        keys = entry if isinstance(entry, Mapping) else {"name": name, "unit": entry}
        for key, start in (("unit", "unknown unit "), ("name", "")):
            text = keys.get(key)
            if text is None or not _speaks_of(finding.message, start, str(text)):
                continue
            found = (*here[:3], READ, str(name))  # of two with a name, the second is wrong
            if isinstance(entry, Mapping):
                found = (*found, "vector" if "not vectors" in finding.message else key)
    return replace(finding, path=found, line=line_of(found)) if found else finding


def _speaks_of(message: str, start: str, text: str) -> bool:
    named = re.escape(text)
    if start:
        return re.search(rf"{start}'{named}'", message) is not None
    phrases = (
        rf"invalid identifier '{named}'",
        rf"external field {named}(_[xyzr])? is ",
        rf"the name {named}(_[xyzr])? is taken",
        rf"^{named}: .*not vectors",
    )
    return any(re.search(phrase, message) for phrase in phrases)
