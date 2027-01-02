"""What changed in a model between two runs, in words: ``height 25 mm → 40 mm`` (no Qt).

It compares the texts of the model as they were run, so a parameter used in seven places is one
change. Where a run has no text, as one of the command line, it compares the models that the
manifests keep, with their parameters resolved. The manifests also tell what a model only names: a
file of the geometry or a material of the library with other contents, and another Omphys.

Probes, outputs, saved views and descriptions are not said: they do not change the fields.
"""

from __future__ import annotations

import difflib
import json
import math
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from omphys_gui.model.document import KeyPath, ModelDocument
from omphys_gui.model.language import tr
from omphys_gui.model.outline import NodeKind, OutlineNode, outline
from omphys_gui.model.report_words import ModelWords, quantity_words
from omphys_gui.model.run_folders import NOT_SOLVED, read_manifest, read_record
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.titles import field_title, in_words
from omphys_gui.model.units import convert, split_quantity

SAID = 2
"""Changes said in a sentence; the others are counted."""

LONG = 40
"""Letters over which a value is not written: that it changed is enough."""

SHORT_UNIT = 3
"""Letters of a unit that is written beside both values."""

_ARROW = " \N{RIGHTWARDS ARROW} "
_INSIDE = " \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK} "
_NOT_SAID = ("reference", "references")
_PASSED = frozenset({"properties", "source", "value", "expression"})
"""Keys that a path in words does without."""


@dataclass(frozen=True, slots=True)
class Change:
    """One change.

    Parameters
    ----------
    text : str
        It in words.
    before, now : str
        What each run has, to write over its picture; empty for what only one of them has.
    """

    text: str
    before: str = ""
    now: str = ""


@dataclass(frozen=True, slots=True)
class Changes:
    """What changed between two runs.

    Parameters
    ----------
    all : tuple of Change
        In the order of a model file.
    known : bool, optional
        ``False`` where a run says too little to tell.
    """

    all: tuple[Change, ...]
    known: bool = True

    @property
    def sentence(self) -> str:
        """Return them in one sentence, with the first two and how many others there are."""
        if not self.known or not self.all:
            return tr("It is not known what changed since the previous run.")
        said = "; ".join(change.text for change in self.all[:SAID])
        left = len(self.all) - SAID
        if left == 1:
            said = f"{said} {tr('and 1 more change')}"
        elif left > 1:
            said = f"{said} {tr('and {0} more changes').format(left)}"
        return tr("Changed since the previous run: {0}.").format(said)

    @property
    def tip(self) -> str:
        """Return every change, one in each line, where the sentence has not all."""
        return "\n".join(change.text for change in self.all) if len(self.all) > SAID else ""

    @property
    def heads(self) -> tuple[str, str]:
        """Return what to write over the picture of the run before and over that of now."""
        if len(self.all) > SAID:
            return "", ""
        both = [change for change in self.all if change.before and change.now]
        return "; ".join(c.before for c in both), "; ".join(c.now for c in both)


def changes_between(before: Path, now: Path, index: SchemaIndex | None = None) -> Changes:
    """Return what changed in the model between the runs in two folders.

    Parameters
    ----------
    before, now : Path
        The folders of the runs.
    index : SchemaIndex, optional
        The schema, for the titles of the fields and of their values.
    """
    manifests = read_manifest(before) or {}, read_manifest(now) or {}
    contents = [_present(_map(_map(one.get("model")).get("content"))) for one in manifests]
    found: list[Change] = []
    known = all(contents)
    runs = zip((before, now), manifests, strict=True)
    texts = [_written(folder, str(manifest.get("started") or "")) for folder, manifest in runs]
    if texts[0] and texts[1]:
        known = True
        found = _model_changes(texts[0], texts[1], index)
    if not found and all(contents):
        found = _model_changes(contents[0], contents[1], index)
    found += _file_changes(*manifests)
    return Changes(tuple(found), known)


def _written(folder: Path, started: str) -> Mapping[str, Any]:
    """Return the model as the file had it when it was run; empty if that is not known.

    The text is not that of the run if the command line has run there since.
    """
    record = read_record(folder)
    if record is None or not record.text or record.started != started:
        return {}
    document = ModelDocument(record.text)
    document.update()
    return _plain(document)


def _present(model: Mapping[str, Any]) -> Mapping[str, Any]:
    """Return a model that an earlier version ran as the present one writes it."""
    if not model:
        return model
    document = ModelDocument(json.dumps(model))
    return _plain(document) if document.update() is not None else model


def _plain(document: ModelDocument) -> Mapping[str, Any]:
    """Return the model in plain values: those of the document keep how they were written."""
    return _map(json.loads(json.dumps(document.data, default=str)))


def _model_changes(
    before: Mapping[str, Any], now: Mapping[str, Any], index: SchemaIndex | None
) -> list[Change]:
    said = _Said(before, index), _Said(now, index)
    solved = [{k: v for k, v in one.items() if k not in NOT_SOLVED} for one in (before, now)]
    return [
        _change(path, one, other, *said) for path, one, other in _found((), solved[0], solved[1])
    ]


# --------------------------------------------------------------------------- where they differ


class _Nothing:
    """What a model does not have."""


_NOTHING = _Nothing()
_Found = tuple[tuple[KeyPath, KeyPath], Any, Any]


def _found(path: KeyPath, before: Any, now: Any, other: KeyPath | None = None) -> Iterator[Any]:
    """Give each place that differs: its path in each model, and what each has there."""
    old = path if other is None else other
    before, now = _alone(before), _alone(now)
    if _same(before, now):
        return
    if isinstance(before, Mapping) and isinstance(now, Mapping):
        if before.get("type") != now.get("type") or "table" in before or "table" in now:
            yield (old, path), before, now
            return
        for key in (*now, *(key for key in before if key not in now)):
            if key not in _NOT_SAID:
                at = (*path, str(key)), (*old, str(key))
                yield from _found(at[0], before.get(key, _NOTHING), now.get(key, _NOTHING), at[1])
        return
    if _items(before) and _items(now):
        yield from _found_in_lists(path, old, before, now)
        return
    yield (old, path), before, now


def _found_in_lists(
    path: KeyPath, old: KeyPath, before: Sequence[Any], now: Sequence[Any]
) -> Iterator[Any]:
    """Compare two lists of conditions or steps: one that was put in does not move the others."""
    kinds = [[str(_map(item).get("type")) for item in one] for one in (before, now)]
    if kinds[0] == kinds[1]:
        pairs = [(place, place) for place in range(len(now))]
    else:
        texts = [[json.dumps(item, sort_keys=True) for item in one] for one in (before, now)]
        same = difflib.SequenceMatcher(
            None, texts[0], texts[1], autojunk=False
        ).get_matching_blocks()
        pairs = [(a + n, b + n) for a, b, size in same for n in range(size)]
        left = [set(range(len(before))) - {a for a, _ in pairs}]
        left.append(set(range(len(now))) - {b for _, b in pairs})
        for place in sorted(left[1]):  # the first of the same kind that has none
            alike = [a for a in sorted(left[0]) if kinds[0][a] == kinds[1][place]]
            if alike:
                pairs.append((alike[0], place))
                left[0].remove(alike[0])
                left[1].remove(place)
        for place in sorted(left[1]):
            yield ((*old, place), (*path, place)), _NOTHING, now[place]
        for place in sorted(left[0]):
            yield ((*old, place), (*path, place)), before[place], _NOTHING
    for a, b in sorted(pairs, key=lambda pair: pair[1]):
        yield from _found((*path, b), before[a], now[b], (*old, a))


def _items(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(v, Mapping) for v in value)


def _alone(value: Any) -> Any:
    """Return the value of a property that has only that, and the one item of a list of names."""
    if isinstance(value, Mapping):
        rest = [key for key in value if key not in _NOT_SAID]
        return value["value"] if rest == ["value"] else value
    if isinstance(value, list) and len(value) == 1 and not isinstance(value[0], Mapping):
        return value[0]
    return value


def _same(one: Any, other: Any) -> bool:
    """Whether two values are the same, in whatever units they are written."""
    one, other = _alone(one), _alone(other)
    if isinstance(one, Mapping) and isinstance(other, Mapping):
        keys = {key for each in (one, other) for key in each if key not in _NOT_SAID}
        return all(_same(one.get(key, _NOTHING), other.get(key, _NOTHING)) for key in keys)
    if isinstance(one, list) and isinstance(other, list):
        return len(one) == len(other) and all(map(_same, one, other))
    if one == other and isinstance(one, bool) == isinstance(other, bool):
        return True
    if isinstance(one, Mapping) != isinstance(other, Mapping):
        return _same_angle(one, other) or _same_angle(other, one)
    first, second = split_quantity(one), split_quantity(other)
    if first is None or second is None:
        return False
    number = second.number
    if first.unit != second.unit:
        if not (first.unit and second.unit):
            return False
        converted = convert(second.number, second.unit, first.unit)
        if converted is None:
            return False
        number = converted
    return math.isclose(float(first.number), float(number), rel_tol=1e-9)


def _same_angle(calculated: Any, written: Any) -> bool:
    """Whether an expression, a number of radians, is the angle that the other has with its unit.

    What ``$name`` gave is the second in the manifest of an earlier version, and the first now.
    """
    from omphys.interfaces.api import constant_in

    quantity = split_quantity(written)
    if quantity is None or not quantity.unit or list(_map(calculated)) != ["expression"]:
        return False
    angle = constant_in(written, "rad")
    number = constant_in(f"$({calculated['expression']})", "rad")
    return angle is not None and number is not None and math.isclose(angle, number, rel_tol=1e-9)


# --------------------------------------------------------------------------- in words


class _Said:
    """A model and the words for what is in it."""

    def __init__(self, data: Mapping[str, Any], index: SchemaIndex | None) -> None:
        self.data, self.index = data, index
        titles = (lambda path: index.type_title(data, path)) if index is not None else None
        self._nodes: dict[KeyPath, tuple[OutlineNode, tuple[OutlineNode, ...]]] = {}
        for root in outline(data, titles):
            for node in root.walk():
                for child in node.children:
                    self._nodes[child.path] = child, node.children
            self._nodes[root.path] = root, ()
        self._words = ModelWords(data, index) if index is not None else None

    def node(self, path: KeyPath) -> OutlineNode | None:
        """Return the node of the tree at a path, if it is one."""
        return self._nodes[path][0] if path in self._nodes else None

    def label(self, path: KeyPath) -> str:
        """Return what to call a node: an item without its number, where that is enough."""
        node, beside = self._nodes[path]
        if node.kind is not NodeKind.ITEM:
            return node.label
        bare = [_bare(other.label) for other in beside]
        own = _bare(node.label)
        return own if bare.count(own) == 1 else node.label

    def where(self, path: KeyPath) -> str:
        """Return a path in words, with the nodes and the fields that tell it from others."""
        if len(path) == 2 and path[0] == "parameters":
            return str(path[1])
        inside = any(
            node is not None and node.kind is NodeKind.ITEM
            for node in (self.node(path[:end]) for end in range(1, len(path) + 1))
        )
        words = []
        for end in range(1, len(path) + 1):
            here = path[:end]
            node = self.node(here)
            if node is not None:
                alone = node.kind is NodeKind.ENTRY and inside and len(self._nodes[here][1]) == 1
                if node.kind is not NodeKind.GROUP and not alone:
                    words.append(self.label(here))
            elif isinstance(here[-1], int):
                words.append(str(here[-1] + 1))
            elif here[-1] not in _PASSED or end == 1:
                words.append(self._field(here))
        return _INSIDE.join(words)

    def _field(self, path: KeyPath) -> str:
        key = str(path[-1])
        if self.index is None:
            return in_words(key)
        return str(field_title(key, self.index.at(self.data, path)))

    def value(self, path: KeyPath, value: Any) -> str:
        """Return a value in words; empty for one that is long, or that is not one."""
        if isinstance(value, _Nothing):
            return ""
        if self._words is not None:
            text = self._words.value(path, value)
        elif isinstance(value, Mapping | list):
            return ""
        else:
            text = quantity_words(str(value)) or str(value)
        return text if len(text) <= LONG and "\n" not in text else ""


def _bare(label: str) -> str:
    """Return the label of an item without its number."""
    number, _, text = label.partition(". ")
    return text if number.isdigit() else label


def _change(
    paths: tuple[KeyPath, KeyPath], before: Any, now: Any, old: _Said, new: _Said
) -> Change:
    if isinstance(before, _Nothing) or isinstance(now, _Nothing):
        added = isinstance(before, _Nothing)
        said, path, value = (new, paths[1], now) if added else (old, paths[0], before)
        node = said.node(path)
        if node is not None and node.kind is NodeKind.ITEM:
            what = said.label(path)
        else:
            text = "" if isinstance(value, Mapping) else said.value(path, value)
            what = f"{said.where(path)} {text}".rstrip()
        return Change((tr("added: {0}") if added else tr("removed: {0}")).format(what))
    where = new.where(paths[1])
    texts = old.value(paths[0], before), new.value(paths[1], now)
    if not all(texts) or texts[0] == texts[1] or isinstance(now, Mapping):
        return Change(tr("{0} (changed)").format(where))
    first, last = _beside(before, now, *texts)
    return Change(f"{where} {first}{_ARROW}{last}", f"{where} {texts[0]}", f"{where} {texts[1]}")


def _beside(before: Any, now: Any, first: str, last: str) -> tuple[str, str]:
    """Write a long unit once, after the second value."""
    one, other = split_quantity(before), split_quantity(now)
    if one is None or other is None or one.unit != other.unit or len(one.unit) <= SHORT_UNIT:
        return first, last
    return first.split(" ", 1)[0], last


# --------------------------------------------------------------------------- what a model names


def _file_changes(before: Mapping[str, Any], now: Mapping[str, Any]) -> list[Change]:
    """Return what the manifests say that changed and the model does not: files, versions."""
    found = []
    old, new = _files(before), _files(now)
    for name, mark in new.items():
        if name in old and old[name] != mark:
            found.append(Change(tr("the file {0} has other contents").format(name)))
    materials = [_map(one.get("library_materials")) for one in (before, now)]
    marks = [
        {str(_map(use).get("library")): _map(use).get("sha256") for use in one.values()}
        for one in materials
    ]
    for name, mark in marks[1].items():
        if name in marks[0] and marks[0][name] != mark:
            text = tr("the material {0} of the library has other values")
            found.append(Change(text.format(name)))
    versions = [str(one.get("omphys_version") or "") for one in (before, now)]
    if versions[0] != versions[1] and all(versions):
        found.append(Change(f"Omphys {versions[0]}{_ARROW}{versions[1]}"))
    elif before.get("provenance") != now.get("provenance") and all(versions):
        found.append(Change(tr("Omphys or one of its modules has another version")))
    return found


def _files(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Return the hash of each file that the geometry and the couplings read, by its name."""
    geometry = _map(manifest.get("geometry"))
    entries = [
        geometry,
        *(item for key in ("files", "data_files") for item in geometry.get(key) or ()),
        *_map(manifest.get("coupling_data")).values(),
    ]
    return {
        str(entry["file"]).replace("\\", "/").rsplit("/", 1)[-1]: entry.get("sha256")
        for entry in entries
        if isinstance(entry, Mapping) and entry.get("file")
    }


def _map(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}
