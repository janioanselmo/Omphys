"""What a model still lacks, told apart from what is wrong in it.

A model being built is incomplete most of the time, and the check says so with the words of a
file format ("Dictionary should have at least 1 item"). :func:`explained` turns those problems
into what is left to do ("Add at least one physics"), as :attr:`~.validation.Severity.MISSING`.

It decides by the place of a problem, not by its words: the model has nothing there, and the key
is required or was written empty, to be filled in. A key the schema does not know is a mistake,
and so is any value. A value of a list that may be one number or two (``0,5``) is told as that,
whatever the check makes of it. A property that the material has, but whose value changes with
something the model does not calculate, is told as that: it is not there in the model, and yet
nothing lacks. Any other problem stays as the check gave it, and what it said is
kept in :attr:`~.validation.Finding.detail`. The model is valid only when nothing is left of
either.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from typing import Any

from omphys_gui.model.builder import TWO_WAYS, two_ways
from omphys_gui.model.document import KeyPath
from omphys_gui.model.language import later, tr
from omphys_gui.model.library import property_title
from omphys_gui.model.messages import field_words
from omphys_gui.model.schema import Schema, SchemaIndex
from omphys_gui.model.titles import field_title
from omphys_gui.model.validation import Finding, Severity, by_rank

SOURCE: KeyPath = ("geometry", "source")

_TASKS: Mapping[KeyPath, str] = {
    ("geometry", "regions"): later("Add a shape, import a geometry file or name the regions"),
    SOURCE: later("Add a shape or import a geometry file"),
    (*SOURCE, "sides"): later("Say which side of the shape each boundary is"),
    ("materials",): later("Add a material"),
    ("physics",): later("Add at least one physics"),
    ("studies",): later("Add a study"),
}
"""What to do about the sections of a model file; for any other key, fill it in."""

_NO_MATERIAL = re.compile(r"region ([\w.-]+) has no material(?: \((?:needs|.*? reads) ([^)]*)\))?")

_VALUE = re.compile(r"\bmaterial [^\s:]+: ")
"""A problem of the value that a material has; one that lacks it is "in region"."""
_VARIES = re.compile(r"(?: is tabulated in|\) reads) (\w+), which .*?physics .*?solve")
_NO_AXIS = re.compile(
    r" gives \w+_([xyzr]), but the components of a|: \w+_([xyzr]) is not a coordinate of the"
)


def explained(
    findings: Iterable[Finding],
    index: SchemaIndex,
    data: Any,
    line_of: Callable[[KeyPath], int | None],
) -> tuple[Finding, ...]:
    """Say what is left to do where a problem is only something that is not there yet.

    Parameters
    ----------
    findings : iterable of Finding
        What the check found.
    index : SchemaIndex
        The complete model schema.
    data : Any
        The model that was checked.
    line_of : callable
        Gives the line of a key path in the text.

    Returns
    -------
    tuple of Finding
        Errors first, then what is missing, the warnings and the notes. Several problems with
        the same cause (a region without a material, for each physics) are one. The check stops
        at the first stage that finds a problem: the required keys that are still empty in the
        rest of the model are told too.
    """
    findings = tuple(findings)
    found: dict[tuple[KeyPath, str, Severity], Finding] = {}
    for item in findings:
        for new in _explain(item, index, data, line_of):
            key = (new.path, new.message, new.severity)
            if new.severity is Severity.MISSING and key in found:
                old = found[key]
                if item.message not in old.detail.splitlines():
                    found[key] = replace(old, detail=f"{old.detail}\n{item.message}")
            elif key in found:  # the check said it twice: so does the list
                found[(*new.path, len(found)), new.message, new.severity] = new
            else:
                found[key] = new
    if any(item.severity is Severity.ERROR and item.path for item in findings):
        told = {item.path for item in found.values()}
        for path in _blanks(index, data):
            if path not in told:
                text = _task(index, data, path)
                found[path, text, Severity.MISSING] = Finding(
                    Severity.MISSING, text, path, line_of(path)
                )
    return by_rank(found.values())


def without_material(findings: Sequence[Finding], data: Any) -> dict[str, frozenset[str]]:
    """Return the regions to ask the material of before a run, with the properties each needs.

    Parameters
    ----------
    findings : sequence of Finding
        What the check found, :func:`explained`.
    data : Any
        The model that was checked.

    Returns
    -------
    dict of str to frozenset of str
        In the order of the model; empty while something is wrong, or the geometry is not
        complete: that comes first. A model without a physics is asked about every region that
        has no material, and nothing is known yet of what each needs.
    """
    missing = [item for item in findings if item.severity is Severity.MISSING]
    if any(item.severity is Severity.ERROR for item in findings) or any(
        item.path[:1] == ("geometry",) for item in missing
    ):
        return {}
    needs: dict[str, frozenset[str]] = {}
    for item in missing:
        if item.path != ("materials",):
            continue
        for region, properties in _NO_MATERIAL.findall(item.detail):
            asked = frozenset(re.findall(r"\w+", properties)) - {"none"}
            needs[region] = needs.get(region, frozenset()) | asked
    regions = _value(data, ("geometry", "regions"))
    declared = [str(name) for name in regions] if isinstance(regions, Sequence) else []
    if any(item.path == ("physics",) for item in missing):
        needs |= {name: frozenset() for name in declared if name not in _with_material(data)}
    return {name: needs[name] for name in declared if name in needs}


def _explain(
    item: Finding, index: SchemaIndex, data: Any, line_of: Callable[[KeyPath], int | None]
) -> tuple[Finding, ...]:
    if item.severity is not Severity.ERROR or not item.path:
        return (item,)

    def missing(path: KeyPath, text: str) -> Finding:
        line = item.line if path == item.path else line_of(path)
        return Finding(Severity.MISSING, text, path, line, detail=item.message)

    if unclear := _unclear(data, item):
        return (replace(item, message=tr(TWO_WAYS).format(unclear), detail=item.message),)
    if _of_property(item.path) and _VALUE.search(item.message):
        return (_with_its_value(item),)  # its file may have it: there is nothing to fill in
    if axis := _NO_AXIS.search(item.message):
        text = tr("This model has no axis {0}: clear this value.").format(axis[1] or axis[2])
        return (replace(item, message=text, detail=item.message),)
    if _empty(_value(data, item.path)) and _wanted(index, data, item.path):
        return (missing(item.path, _task(index, data, item.path)),)
    region = _NO_MATERIAL.search(item.message)
    if region and region[1] not in _with_material(data):
        path: KeyPath = ("materials",)
        return (missing(path, tr('Add a material for the region "{0}"').format(region[1])),)
    lacking = _lacking(index, data, item)
    return tuple(missing(path, _task(index, data, path)) for path in lacking) or (item,)


def _of_property(path: KeyPath) -> bool:
    return path[:1] == ("materials",) and path[2:-1] == ("properties",)


def _with_its_value(item: Finding) -> Finding:
    """Say why the model cannot use the value that a material has, and what can be done."""
    varies = _VARIES.search(item.message)
    if varies is None:
        return item
    text = tr(
        'The value of "{0}" in "{1}" changes with the {2}, which no physics of the model '
        "calculates. Give it one value in this material, or choose another material."
    ).format(property_title(str(item.path[-1])), item.path[1], field_words(varies[1]))
    return replace(item, message=text, detail=item.message)


def _unclear(data: Any, item: Finding) -> str:
    """Return the value of a list, at a problem, that may be one number or two."""
    value = _value(data, item.path)
    if isinstance(value, str):  # a direction, or an item of a list; never a corner's coordinate
        inside = isinstance(item.path[-1], int) and "points" not in item.path
        value = [value] if inside or item.path[-1] in ("axis", "normal") else []
    if not isinstance(value, Sequence):
        return ""
    return next((text for text in value if isinstance(text, str) and two_ways(text)), "")


def _lacking(index: SchemaIndex, data: Any, item: Finding) -> tuple[KeyPath, ...]:
    """Return the required keys that the map at a problem lacks and the problem names."""
    here = _value(data, item.path)
    if not isinstance(here, Mapping):
        return ()
    raw = index.raw_at(data, item.path)[0]
    schema = index.resolve(raw, here)
    said = item.message.removeprefix(f"{here.get('type')}: ")

    def named(keys: Iterable[Any], values: Any, path: KeyPath) -> tuple[KeyPath, ...]:
        given = values if isinstance(values, Mapping) else {}
        return tuple(
            (*path, str(key))
            for key in keys
            if _empty(given.get(key)) and re.search(rf"(?<![\w.]){re.escape(key)}(?!\w)", said)
        )

    keys = schema.get("required", ()) or (("type",) if index.variants(raw) else ())
    if found := named(keys, here, item.path):
        return found
    # The parameters of a physics that has no block of them yet.
    block = (*item.path, "parameters")
    inside = index.at(data, block).get("required", ())
    return named(inside, here.get("parameters"), block)


def _blanks(index: SchemaIndex, data: Any, path: KeyPath = ()) -> Iterator[KeyPath]:
    """Yield the required keys with no value, in every block that the model has.

    Not the sections that the model lacks: the check always says them itself.
    """
    here = _value(data, path)
    if isinstance(here, Mapping):
        raw = index.raw_at(data, path)[0]
        required = index.resolve(raw, here).get("required", ())
        if not required and index.variants(raw):
            required = ("type",)
        blank = [key for key in required if path and here.get(key) in (None, "", [], {})]
        yield from ((*path, key) for key in blank)
        inside: Iterable[Any] = (key for key in here if key not in blank)
    elif isinstance(here, Sequence) and not isinstance(here, str):
        inside = range(len(here))
    else:
        return
    for key in inside:
        yield from _blanks(index, data, (*path, key))


def _wanted(index: SchemaIndex, data: Any, path: KeyPath) -> bool:
    """Whether the empty place at ``path`` is to be filled in, and not a mistake."""
    parent, key = path[:-1], path[-1]
    if path == SOURCE or key == "type":
        return True
    schema, holder = index.at(data, parent), _value(data, parent)
    rule = schema.get("properties", {}).get(key)
    if rule is None and not isinstance(schema.get("additionalProperties"), Mapping):
        return False  # an item of a list, or a key that the schema does not know
    if key in schema.get("required", ()) or (isinstance(holder, Mapping) and key in holder):
        return True
    # A property that a physics of the model reads: the check says which one is not given.
    return _of_property(path)


def _task(index: SchemaIndex, data: Any, path: KeyPath) -> str:
    if path in _TASKS:
        return tr(_TASKS[path])
    key = str(path[-1])
    rule: Schema | None = index.at(data, path[:-1]).get("properties", {}).get(key)
    known = rule is not None or key == "type" or path[2:-1] == ("properties",)
    title = field_title(key, rule or {}) if known else key  # else the user's name
    return tr('Fill in "{0}"').format(title)


def _value(data: Any, path: KeyPath) -> Any:
    for key in path:
        if isinstance(data, Mapping):
            data = data.get(key)
        elif isinstance(data, Sequence) and isinstance(key, int) and key < len(data):
            data = data[key]
        else:
            return None
    return data


def _empty(value: Any) -> bool:
    """Whether nothing was given: no value, a blank text, or a list or map of such."""
    if value is None or isinstance(value, str):
        return not (value or "").strip()
    if isinstance(value, Mapping):
        return all(map(_empty, value.values()))
    return isinstance(value, Sequence) and all(map(_empty, value))


def _with_material(data: Any) -> set[str]:
    materials = _value(data, ("materials",))
    found: set[str] = set()
    for entry in materials.values() if isinstance(materials, Mapping) else ():
        regions = entry.get("regions") if isinstance(entry, Mapping) else None
        names = [regions] if isinstance(regions, str) else regions
        found.update(map(str, names if isinstance(names, Sequence) else ()))
    return found
