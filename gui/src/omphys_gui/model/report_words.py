"""A model file told to who does not know Omphys: its materials, its physics and their conditions.

The words are those of the forms: the titles that the modules give to their types and values, read
from the schema in the language in use, so a new module is described without a change here. The
names that the user gave (regions, boundaries, a physics of its own name) stay as they are.

Nothing here leaves the model file but the values: a path is cut to the name of its file
(:func:`file_name`), as a report may go to someone else.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from omphys.interfaces.private import base_name, is_path, without_library
from omphys_gui.model.document import KeyPath
from omphys_gui.model.geometry import shape_title
from omphys_gui.model.language import tr
from omphys_gui.model.library import LibraryMaterial, property_title
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.titles import TITLES, choice_text, field_title, in_words
from omphys_gui.model.units import convert, split_quantity

_PLACES = ("boundaries", "regions", "interfaces")
_NOT_SAID = frozenset({"type", "name", *_PLACES})
"""Keys of a condition that have a column of their own, or none."""

_SUPERSCRIPT = str.maketrans(
    "0123456789-", "\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207b"
)
_POWER = re.compile(r"(?:\*\*|\^)\(?(-?\d+)\)?")
_UNITS = re.compile(r"(?:1/)?[A-Za-z%\u00b0\u00b5][\w\s*/^().\-\u00b0\u00b5\u00b7]*")
_WORDS = {
    "degC": "\u00b0C",
    "degF": "\u00b0F",
    "degree": "\u00b0",
    "ohm": "\u03a9",
    "um": "\u00b5m",
    "micrometer": "\u00b5m",
}
_WORD = re.compile(r"[A-Za-z]+")
_FILE = re.compile(r"[^\s*+()]*[\\/][^\\/*+()]*\.[A-Za-z][A-Za-z0-9]{1,5}")
_UNIT_INSIDE = re.compile(r"\[([^\[\]]+)\]")
_NUMBER_INSIDE = re.compile(r"(?<![\w.])\d+\.?\d*(?:[eE][-+]?\d+)?(?![\w.])")


def unit_words(unit: str) -> str:
    """Return a unit as it is printed: ``W/(m**2*K)`` as ``W/(m\u00b2\u00b7K)``.

    Examples
    --------
    >>> unit_words("kg/m**3"), unit_words("degC"), unit_words("1/s^2")
    ('kg/m\u00b3', '\u00b0C', '1/s\u00b2')
    """
    text = _WORD.sub(lambda word: _WORDS.get(word[0], word[0]), unit)
    text = _POWER.sub(lambda power: power[1].translate(_SUPERSCRIPT), text)
    return text.replace("*", "\u00b7").replace(" ", "")


def number_words(value: float | str) -> str:
    """Return a number with six digits at most, a decimal point in every language (ADR 0073).

    Examples
    --------
    >>> number_words("373.15000000000003"), number_words(0.30), number_words("1e-05")
    ('373.15', '0.3', '1e-05')
    """
    return f"{float(value):.6g}"


def quantity_words(text: str) -> str | None:
    """Return a value with its unit as it is printed; ``None`` if the text is not one.

    Examples
    --------
    >>> quantity_words("50 W/(m^2*K)"), quantity_words("20 degC"), quantity_words("wall")
    ('50 W/(m\u00b2\u00b7K)', '20 \u00b0C', None)
    """
    split = split_quantity(text)
    if split is None or (split.unit and not _UNITS.fullmatch(split.unit)):
        return None
    return f"{number_words(split.number)} {unit_words(split.unit)}".rstrip()


def expression_words(text: str) -> str:
    """Return an expression with its units as they are printed and its numbers in six digits.

    Examples
    --------
    >>> expression_words("(9.810000000000001[m/s**2])*(T0 - 300.0[K])")
    '(9.81[m/s²])*(T0 - 300[K])'
    """
    if not _UNIT_INSIDE.search(text):
        return text
    parts = _UNIT_INSIDE.split(text)
    parts[::2] = [_NUMBER_INSIDE.sub(lambda n: number_words(n[0]), part) for part in parts[::2]]
    parts[1::2] = [f"[{unit_words(unit)}]" for unit in parts[1::2]]
    return "".join(parts)


def file_name(text: str) -> str:
    """Return the name of a file without its folders; any other text as it is.

    Examples
    --------
    >>> file_name("C:/Users/ana/parts/arm.step"), file_name("../arm.step"), file_name("W/m")
    ('arm.step', 'arm.step', 'W/m')
    """
    if is_path(text):
        return base_name(text)
    if _FILE.fullmatch(text):
        return re.split(r"[\\/]", text)[-1]
    return text


@dataclass(frozen=True, slots=True)
class Condition:
    """A condition or a source, in words.

    Parameters
    ----------
    title : str
        What it is (``Convection``), or the name that the user gave it with that.
    where : str
        The boundaries, regions or interfaces it is on, by their names.
    values : str
        What it says.
    """

    title: str
    where: str
    values: str


@dataclass(frozen=True, slots=True)
class PhysicsWords:
    """A physics or a coupling, in words: what it is called, what it says, its conditions."""

    title: str
    lines: tuple[str, ...]
    conditions: tuple[Condition, ...] = ()


@dataclass(frozen=True, slots=True)
class MaterialWords:
    """A material: its name, where it is, and each property with its value and its source."""

    title: str
    regions: str
    properties: tuple[tuple[str, str, str], ...]
    note: str = ""


class ModelWords:
    """What a model says, told in words.

    Parameters
    ----------
    data : mapping
        The model, with its parameters resolved.
    index : SchemaIndex
        The schema with the titles of the modules, in the language in use.
    """

    def __init__(self, data: Mapping[str, Any], index: SchemaIndex) -> None:
        self.data = data
        self.index = index

    # ------------------------------------------------------------------ values
    def value(self, path: KeyPath, value: Any) -> str:
        """Return the value at a key path in words."""
        if value is None:
            return ""
        if isinstance(value, Mapping):
            return self._mapping(path, value)
        if isinstance(value, Sequence) and not isinstance(value, str):
            parts = [self.value((*path, place), one) for place, one in enumerate(value)]
            joint = "; " if any("," in p or ";" in p or ": " in p for p in parts) else ", "
            return joint.join(filter(None, parts))
        schema = self.index.at(self.data, path)
        titles = schema.get(TITLES)
        if isinstance(value, bool) or titles or "enum" in schema:
            return choice_text(value, titles)  # before the values: 3d is not three days
        if isinstance(value, int | float):
            return number_words(value)
        told = quantity_words(str(value))
        return expression_words(file_name(str(value))) if told is None else told

    def _mapping(self, path: KeyPath, value: Mapping[str, Any]) -> str:
        """Say a value that is a table, an expression, a tensor or has several parts."""
        if isinstance(table := value.get("table"), Mapping):
            return _table_words(table)
        for key in ("value", "expression"):
            if value.get(key) is not None:
                return self.value((*path, key), value[key])
        if value.get("principal") is not None:
            text = self.value((*path, "principal"), value["principal"])
            return tr("{0} (along the principal directions)").format(text)
        if value.get("tensor") is not None:
            return tr("tensor {0}").format(self.value((*path, "tensor"), value["tensor"]))
        return "; ".join(self.pairs(path, value, ("reference",)))

    def pairs(
        self, path: KeyPath, value: Mapping[str, Any], without: Iterable[str] = ()
    ) -> list[str]:
        """Return ``title: value`` for each key of a map that says something."""
        found = []
        for key, item in value.items():
            if key in without:
                continue
            if key == "span" and isinstance(item, Mapping):  # of time: its parts are enough
                found += self.pairs((*path, key), item)
            elif text := self.value((*path, key), item):
                title = field_title(str(key), self.index.at(self.data, (*path, key)))
                found.append(tr("{0}: {1}").format(title, text))
        return found

    # ------------------------------------------------------------------ the parts of a model
    @property
    def title(self) -> str:
        """The model's name in words: it is an identifier, so its spaces are underscores."""
        return in_words(str(self.data.get("name") or tr("Model")))

    @property
    def description(self) -> str:
        """The description that the user wrote, on one line."""
        return " ".join(str(self.data.get("description") or "").split())

    @property
    def space(self) -> str:
        """The kind of geometry (``3D``, ``2D axisymmetric``)."""
        path = ("geometry", "space")
        return self.value(path, _map(self.data.get("geometry")).get("space"))

    @property
    def source(self) -> str:
        """Where the geometry comes from: a file, a shape or several."""
        source = _map(_map(self.data.get("geometry")).get("source"))
        if "primitive" in source:
            return shape_title(source["primitive"])
        if isinstance(shapes := source.get("shapes"), Mapping):
            kinds = [shape_title(_map(shape).get("primitive")) for shape in shapes.values()]
            many = {kind: kinds.count(kind) for kind in dict.fromkeys(kinds)}
            return ", ".join(f"{kind} ({n})" if n > 1 else kind for kind, n in many.items())
        files = [file_name(text) for text in _texts(source) if _FILE.search(f"/{text}")]
        return ", ".join(dict.fromkeys(files))

    @property
    def mesh_level(self) -> str:
        """The level of the mesh (``Normal``); empty when the model gives sizes instead."""
        return self.value(("mesh", "level"), _map(self.data.get("mesh")).get("level"))

    def physics(self) -> tuple[PhysicsWords, ...]:
        """Return each physics with its conditions and sources, then each coupling."""
        found = []
        entries = _map(self.data.get("physics"))
        types = [_map(entry).get("type") for entry in entries.values()]
        for name, entry in entries.items():
            path: KeyPath = ("physics", str(name))
            kind = self.index.type_title(self.data, path) or in_words(str(name))
            own = types.count(_map(entry).get("type")) > 1  # its name tells it from the other
            lines = []
            if regions := _where(entry):
                lines.append(tr("Solved in: {0}").format(regions))
            apart = ("boundary_conditions", "sources", "discretization", *_NOT_SAID)
            lines += self.pairs(path, _map(entry), apart)
            found.append(
                PhysicsWords(
                    f"{kind} ({name})" if own else kind,
                    tuple(lines),
                    (*self._items(path, "boundary_conditions"), *self._items(path, "sources")),
                )
            )
        for name, entry in _map(self.data.get("couplings")).items():
            path = ("couplings", str(name))
            title = self.index.type_title(self.data, path) or in_words(str(name))
            lines = self.pairs(path, _map(entry), ("type",))
            found.append(PhysicsWords(tr("Coupling: {0}").format(title), tuple(lines)))
        return tuple(found)

    def state_variables(self) -> tuple[str, ...]:
        """Return a line for each quantity that the model follows beside the fields."""
        entries = _map(self.data.get("state_variables")).items()
        return tuple(
            tr("{0}: {1}").format(name, "; ".join(self.pairs(("state_variables", name), entry)))
            for name, entry in entries
        )

    def _items(self, path: KeyPath, key: str) -> list[Condition]:
        entries = _map(self.index_value(path)).get(key)
        if not isinstance(entries, Sequence) or isinstance(entries, str):
            return []
        found = []
        for place, item in enumerate(entries):
            at = (*path, key, place)
            title = self.index.type_title(self.data, at)
            if name := _map(item).get("name"):
                title = f"{title} ({name})"
            values = "; ".join(self.pairs(at, _map(item), _NOT_SAID))
            found.append(Condition(title, _where(item) or tr("everywhere"), values))
        return found

    def index_value(self, path: KeyPath) -> Any:
        """Return the value at a key path of the model."""
        return self.index.raw_at(self.data, path)[1]

    def studies(self) -> tuple[str, ...]:
        """Return a line for each step of each study."""
        found = []
        studies = _map(self.data.get("studies"))
        for name, study in studies.items():
            steps = _map(study).get("steps") or ()
            for place, step in enumerate(steps):
                path: KeyPath = ("studies", str(name), "steps", place)
                title = self.index.type_title(self.data, path)
                said = "; ".join(self.pairs(path, _map(step), ("type",)))
                text = f"{title} ({said})" if said else title
                found.append(f"{name}: {text}" if len(studies) > 1 else text)
        return tuple(found)

    def materials(
        self, library: Mapping[str, LibraryMaterial], stale: Iterable[str] = ()
    ) -> tuple[tuple[MaterialWords, ...], tuple[str, ...]]:
        """Return the materials, and the sources that their properties give, numbered from 1.

        Parameters
        ----------
        library : mapping
            The materials of the library, by what the model writes.
        stale : iterable of str
            Those of the library whose file is not the one of the run: their values are not told.
        """
        sources: dict[str, int] = {}
        found = []
        for label, entry in _map(self.data.get("materials")).items():
            path: KeyPath = ("materials", str(label))
            given = _map(entry)
            values: dict[str, tuple[str, str]] = {}
            note = ""
            kept = library.get(str(given.get("library")))
            if given.get("library") is not None:
                if kept is None or str(given["library"]) in set(stale):
                    note = tr(
                        "It comes from the material library ({0}), whose file is not the one of "
                        "the run any more: its values are not repeated here."
                    ).format(without_library(str(given["library"])))  # not its folder
                else:
                    cited = dict(kept.references)
                    for name, value, key in kept.properties:
                        values[name] = _said(value), cited.get(key, key)
            cited = {
                str(key): " ".join(str(_map(one).get("citation") or key).split())
                for key, one in _map(given.get("references")).items()
            }
            for name, value in _map(given.get("properties")).items():
                key = str(_map(value).get("reference") or "")
                told = self.value((*path, "properties", str(name)), value)
                values[str(name)] = told, cited.get(key, key)
            rows = []
            for name, (value, source) in values.items():
                number = sources.setdefault(source, len(sources) + 1) if source else None
                rows.append((property_title(name), value, f"[{number}]" if number else ""))
            title = str(given.get("name") or (kept.title if kept else "") or label)
            found.append(MaterialWords(title, _where(given), tuple(rows), note))
        return tuple(found), tuple(f"[{number}] {text}" for text, number in sources.items())


def as_written(data: Mapping[str, Any], source: Any) -> Mapping[str, Any]:
    """Return a model with the units of its parameters as the user wrote them.

    The run has each ``$T_air`` replaced by its value in SI (``298.15 K``); who reads the report
    knows it as ``25 degC``. In an expression the names of the parameters stay.

    Parameters
    ----------
    data : mapping
        The model as it was run.
    source : object
        The same model as the file has it, before that.
    """
    known = {}
    for name, value in _map(_map(source).get("parameters")).items():
        used = _map(data.get("parameters")).get(name)
        ours, theirs = split_quantity(value), split_quantity(used)
        if ours is None or theirs is None:
            continue
        same = convert(ours.number, ours.unit, theirs.unit)
        if same is not None and math.isclose(float(same), float(theirs.number), rel_tol=1e-9):
            known[f"${name}"] = value

    def told(value: Any, written: Any) -> Any:
        if isinstance(written, str) and written.strip() in known:
            return known[written.strip()]
        text = isinstance(written, str) and isinstance(value, str) and written != value
        if text and split_quantity(value) is None:
            return written.replace("$", "")  # an expression reads best with the names
        if isinstance(value, Mapping):
            return {key: told(one, _map(written).get(key)) for key, one in value.items()}
        if isinstance(value, list):
            others = written if isinstance(written, list) else []
            if len(others) == len(value):
                return [told(one, other) for one, other in zip(value, others, strict=True)]
        return value

    found: dict[str, Any] = told(data, source)
    found["parameters"] = {
        name: known.get(f"${name}", value) for name, value in _map(data.get("parameters")).items()
    }
    return found


def _said(value: str) -> str:
    """Return a value of the library as it is printed; what the library said of it stays."""
    told = quantity_words(value)
    if told is not None:
        return told
    return re.sub(
        r"(?<![\w.])(-?\d+\.?\d*(?:e[-+]?\d+)?) ([A-Za-z][\w/*^()]*)",
        lambda part: quantity_words(part[0]) or part[0],
        value,
    )


def _table_words(table: Mapping[str, Any]) -> str:
    """Say how a table goes: its first and last value and where they are."""
    columns = {str(k): list(v) for k, v in table.items() if isinstance(v, Sequence) and v}
    values = columns.pop("value", [])
    if not values or len(columns) != 1:
        return tr("table")
    ((name, places),) = columns.items()
    ends = [quantity_words(str(one)) or str(one) for one in (values[0], values[-1])]
    where = [quantity_words(str(one)) or str(one) for one in (places[0], places[-1])]
    return tr("table of {0} points: {1} at {3} = {4}, to {2} at {5}").format(
        len(values), *ends, in_words(name).lower(), *where
    )


def _where(entry: Any) -> str:
    for key in _PLACES:
        names = _map(entry).get(key)
        if isinstance(names, str):
            return names
        if isinstance(names, Sequence) and names:
            return ", ".join(map(str, names))
    return ""


def _texts(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for one in value.values():
            yield from _texts(one)
    elif isinstance(value, Sequence):
        for one in value:
            yield from _texts(one)


def _map(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}
