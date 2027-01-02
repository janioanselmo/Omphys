"""Forms generated from the model schema: no widget is written per physics (ADR 0036 §3).

:func:`form_at` turns the schema at a key path of the document into a :class:`FormSpec`, a
list of :class:`FieldSpec` (what to edit, its kind, unit, choices and help). The Qt front
draws one widget per kind; a trame or notebook front could draw the same specification.

Kinds, from the schema keywords:

- ``x-omphys-kind: quantity``: a value with a unit (``x-omphys-unit``), and also an
  expression or a table when ``x-omphys-varies-in`` allows it (ADR 0015);
- ``x-omphys-picks``: names of regions, boundaries, interfaces or physics, picked from the
  geometry (and, from PR 9, in the 3D view);
- ``enum``/``const``: a choice; a ``oneOf`` discriminated by ``type`` makes ``type`` the
  choice of the variant (a condition, a source, a study step);
- booleans, integers, numbers and texts;
- a shape's list of lengths (``x-omphys-primitives``): the values on a line, with commas; only
  the fields its primitive takes are shown (ADR 0066). Its transformations are groups turned on
  and off, with an axis by name or as a vector. An outline (``points``, or ``start`` and
  ``segments``) is a table of corners (:mod:`omphys_gui.model.outline_edit`);
- an object with named keys: a group of fields;
- the maps of a FreeCAD source: a group with a field for each region, boundary, interface and
  cell (:mod:`omphys_gui.model.freecad`);
- the sides of a primitive and the interfaces: a table of names and lists
  (:mod:`omphys_gui.model.geometry_tables`), where one can hold what is written;
- what an interface of a co-simulation reads and writes: a group for each entry, with buttons
  that add and remove them (:mod:`omphys_gui.model.exchange_edit`);
- one of some words that may be written as a map with its details (``exchange``): a group with
  the word and, where it is not the default, the details;
- anything else (a list of points, a table, a PDE's ``equation``, a section read by code):
  a YAML text, checked like the rest of the model.

UI hints (ADR 0036 §3), optional: ``x-omphys-group`` (a heading) and ``x-omphys-advanced``
(folded) on a property; a missing hint never blocks a form.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from functools import partial
from typing import TYPE_CHECKING, Any

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from omphys_gui.model import exchange_edit, freecad, geometry_tables, refinement_table
from omphys_gui.model.builder import (
    BOUNDARIES,
    PRIMITIVES_KEY,
    REGIONS,
    SHAPES,
    split_list,
)
from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.geometry import OUTLINE_KEYS, shapes_for, source_kind
from omphys_gui.model.language import later, tr
from omphys_gui.model.outline import BLOCK_GROUPS, SECTION_KEYS
from omphys_gui.model.outline_edit import OUTLINE, change_primitive, read_table
from omphys_gui.model.schema import Schema, SchemaIndex, is_object
from omphys_gui.model.titles import TITLE, TITLES, choice_text, field_title, in_words
from omphys_gui.model.transforms import (
    AROUND,
    DIRECTIONS,
    SWITCHED,
    WAY,
    WAYS,
    applies,
    axes,
    change_directions,
    change_way,
    dimension,
    repeats,
    starting,
    way_of,
)
from omphys_gui.model.units import COMMON_UNITS

if TYPE_CHECKING:
    from omphys.interfaces.api import DocumentReport

PICK_SOURCES: Mapping[str, KeyPath] = {
    "regions": ("geometry", "regions"),
    "boundaries": ("geometry", "boundaries"),
    "interfaces": ("geometry", "interfaces"),
    "physics": ("physics",),
}
"""Where the names a field may pick are declared in the model."""

TREE_CHILDREN: Mapping[str, tuple[str, ...]] = {
    "physics": ("boundary_conditions", "sources"),
    "studies": ("steps",),
}
"""Lists an entry of a section shows as nodes of the tree, not in its form."""


_COMPONENTS = ("x", "y", "z", "r")
"""The axes that the components of a vector are named after."""


class _Remove:
    """The value an editor gives to take its key out of the model."""

    def __repr__(self) -> str:
        return "REMOVE"


REMOVE: Any = _Remove()
"""Edit value that removes the key (an optional field left empty)."""


SWEEP_PATH: KeyPath = ("sweep", "parameters")
"""The swept parameters: edited in a table of their own (:mod:`omphys_gui.model.sweep_edit`)."""


@dataclass(frozen=True, slots=True)
class DocumentEdit:
    """An edit an editor makes on the document itself, so the comments around it survive.

    Parameters
    ----------
    run : callable
        Makes the edit; the editor shows its outcome itself.
    reshapes : bool, optional
        Whether other fields of the form change with it, so that it has to be built again.
    changes : tuple of KeyPath, optional
        The other fields of the form that show what it changes.
    """

    run: Callable[[ModelDocument], None]
    reshapes: bool = False
    changes: tuple[KeyPath, ...] = ()


@dataclass(frozen=True, slots=True)
class EntryButton:
    """A button of a group that adds or removes an entry.

    Parameters
    ----------
    text : str
        What it says.
    name : str
        What it does, with the entry or the group it is about, for its help.
    path : KeyPath
        The field, or the group, that has the keyboard afterwards.
    edit : DocumentEdit
        The change.
    """

    text: str
    name: str
    path: KeyPath
    edit: DocumentEdit


class FieldKind(StrEnum):
    """How a field is edited."""

    TEXT = "text"
    NUMBER = "number"
    INTEGER = "integer"
    BOOLEAN = "boolean"
    CHOICE = "choice"
    SUGGESTION = "suggestion"
    NAMES = "names"
    LIST = "list"
    DIRECTION = "direction"
    QUANTITY = "quantity"
    GROUP = "group"
    SWEEP = "sweep"
    OUTLINE = "outline"
    SIDES = "sides"
    INTERFACES = "interfaces"
    REFINEMENTS = "refinements"
    YAML = "yaml"


@dataclass(frozen=True, slots=True)
class FieldSpec:
    """One field of a form.

    Parameters
    ----------
    key : str
        The key of the field in its map.
    path : KeyPath
        Where the field's value is in the model.
    kind : FieldKind
        How it is edited.
    title : str
        The label.
    description : str, optional
        Help text (tooltip).
    required : bool, optional
        Whether the model needs it.
    default : Any, optional
        The value used when the field is left out (shown as a placeholder).
    choices : tuple, optional
        The values of a choice, or those a ``SUGGESTION`` offers besides any other text.
    titles : Mapping, optional
        What a person reads for some of the choices.
    unit : str, optional
        The SI unit of a quantity (pint notation), ``""`` for dimensionless.
    dimension : str, optional
        The dimension of a quantity, as text (e.g. ``W/(m^2*K)``).
    varies_in : tuple of str, optional
        What a quantity may vary in (``space``, ``time``, ``field``): it may then be an
        expression or a table.
    picks : str, optional
        What names a ``NAMES`` field takes (``regions``, ``boundaries``...; ``sides`` of shapes).
    also : tuple of str, optional
        The other names that it takes: a temperature goes on an interface too.
    allows_number : bool, optional
        Whether a ``TEXT`` field may also hold a number (written as a number then).
    fields : tuple of FieldSpec, optional
        The fields of a ``GROUP``.
    group : str, optional
        Heading the field goes under (UI hint).
    advanced : bool, optional
        Whether the field is folded away (UI hint).
    unread : bool, optional
        Whether it is a material property that no physics of the model reads: folded away too.
    start : Any, optional
        For a ``GROUP`` that can be turned on and off, the value it starts with.
    on : bool, optional
        Whether such a group is on (its key is in the model).
    tables_only : bool, optional
        Whether what varies is given as a table, never as an expression.
    plain : bool, optional
        Whether a ``QUANTITY`` is a value with its unit and nothing else.
    shown : Any, optional
        The value of a field that is no key of the model, but says how one is written.
    holds : tuple of KeyPath, optional
        The keys of the model that such a field edits: their problems are shown at it.
    buttons : tuple of EntryButton, optional
        For a ``GROUP`` of entries, the one that adds one; for an entry, the one that removes it.
    given : str, optional
        What applies while the field is empty and comes from elsewhere: the value that a material
        has in the library.
    rename : callable, optional
        For a table of names, what gives a row another name, wherever the model has it.
    """

    key: str
    path: KeyPath
    kind: FieldKind
    title: str
    description: str = ""
    required: bool = False
    default: Any = None
    choices: tuple[Any, ...] = ()
    titles: Mapping[str, str] = field(default_factory=dict)
    unit: str = ""
    dimension: str = ""
    varies_in: tuple[str, ...] = ()
    picks: str = ""
    also: tuple[str, ...] = ()
    allows_number: bool = False
    fields: tuple[FieldSpec, ...] = ()
    group: str = ""
    advanced: bool = False
    unread: bool = False
    start: Any = None
    on: bool = True
    tables_only: bool = False
    plain: bool = False
    shown: Any = None
    holds: tuple[KeyPath, ...] = ()
    buttons: tuple[EntryButton, ...] = ()
    given: str = ""
    rename: Callable[[ModelDocument, Any, str], None] | None = field(default=None, compare=False)

    def say(self, choice: Any) -> str:
        """Return a choice in words."""
        return choice_text(choice, self.titles)

    @property
    def kinds(self) -> tuple[str, ...]:
        """Every kind of names that the field takes, the usual one first."""
        return (self.picks, *self.also) if self.picks else ()

    @property
    def in_file(self) -> str:
        """What the model file calls the field, where the label says it otherwise."""
        return self.key if self.path[-1:] == (self.key,) and self.key != self.title else ""

    @property
    def is_variant(self) -> bool:
        """Whether changing this field changes the shape of the form (a ``type``)."""
        return self.kind is FieldKind.CHOICE and self.key in ("type", "primitive")


@dataclass(frozen=True, slots=True)
class FormSpec:
    """The form of a node of the model.

    Parameters
    ----------
    path : KeyPath
        Where the edited map is in the model.
    title : str
        Heading of the form.
    description : str
        Help on what is edited.
    fields : tuple of FieldSpec
        The fields, in the schema's order, then keys the schema does not know.
    """

    path: KeyPath
    title: str
    description: str = ""
    fields: tuple[FieldSpec, ...] = field(default_factory=tuple)

    def walk(self) -> tuple[FieldSpec, ...]:
        """Return every field, those inside groups included, depth first."""
        found: list[FieldSpec] = []
        pending = list(reversed(self.fields))
        while pending:
            spec = pending.pop()
            found.append(spec)
            pending.extend(reversed(spec.fields))
        return tuple(found)

    def find(self, path: KeyPath) -> FieldSpec | None:
        """Return the field whose path is the longest start of ``path`` (where a problem shows).

        Of a group and a field in it that holds the same place, it is the field.
        """
        best: FieldSpec | None = None
        longest = -1
        for spec in self.walk():
            for place in (spec.path, *spec.holds):
                if path[: len(place)] == place and len(place) >= longest:
                    best, longest = spec, len(place)
        return best


def form_at(
    index: SchemaIndex, data: Any, path: KeyPath, report: DocumentReport | None = None
) -> FormSpec:
    """Build the form of the map at ``path`` of the model.

    Parameters
    ----------
    index : SchemaIndex
        The complete model schema.
    data : Any
        The model read as maps and lists (``ModelDocument.data``).
    path : KeyPath
        A node of the tree: ``()`` for the model, a section, an entry or a list item.
    report : DocumentReport, optional
        What the FreeCAD document of the geometry offers, once it has been read.

    Returns
    -------
    FormSpec
        The fields of that map. Nodes shown elsewhere are left out: the sections (in the
        tree) from the model's form, a physics' conditions and sources and a study's steps.
    """
    if path[:-1] in (REGIONS, BOUNDARIES):
        return _part(path)
    if path[:1] == ("parameters",) and len(path) == 2:
        whole = form_at(index, data, path[:1])
        return replace(whole, path=path, fields=tuple(s for s in whole.fields if s.path == path))
    raw, value = index.raw_at(data, path)
    schema = index.resolve(raw, value)
    variants = index.variants(raw)
    hidden = _hidden(path)
    title = str(schema.get("title") or (path[-1] if path else tr("Model")))
    if variants:
        title = index.type_title(data, path) or title
    specs = _fields(index, schema, value, path, hidden, _kinds_in(data))
    if path == ("geometry",) and _from_freecad(value):
        specs = tuple(
            replace(spec, fields=_document_fields(spec.fields, value, report))
            if spec.path == freecad.SOURCE
            else spec
            for spec in specs
        )
    if path == ("geometry",):
        specs = tuple(
            _geometry_table(index, spec, value)
            for spec in specs
            if spec.path != geometry_tables.SIDES[:-1] or not _made_in_the_tree(value)
        )
    if path == ("mesh",):
        specs = tuple(_zones_table(spec, value) for spec in specs)
    if path[:-1] == SHAPES:
        kinds = _kinds_in(data)
        specs = tuple(
            _transformation(index, _fitting(spec, data), schema, value, data, kinds)
            for spec in specs
            if spec.key != "rotate" or dimension(_space(data)) > 1 or "rotate" in (value or {})
        )
        if read_table(value, data.get("parameters")) is not None:
            specs = _with_table(specs, path, turned=value.get("primitive") == "revolve")
    if path[:-1] == exchange_edit.INTERFACES:
        specs = tuple(_data(index, spec, value, data) for spec in specs)
    if variants:
        specs = tuple(
            _variant_field(spec, variants) if spec.key == "type" else spec for spec in specs
        )
        if not any(spec.key == "type" for spec in specs):
            specs = (_variant_field(_type_field(path), variants), *specs)
    if path[:1] == ("physics",) and len(path) > 2:
        specs = _in_space(specs, axes(_space(data)), value)
    if path[:1] == ("physics",) and len(path) == 2:
        rare = {"options"} if _in_time(data) else {"options", "initial"}
        specs = tuple(
            replace(spec, advanced=True) if spec.key in rare and not spec.required else spec
            for spec in specs
        )
    return FormSpec(path, title, _first_line(schema.get("description", "")), specs)


def _in_space(
    specs: tuple[FieldSpec, ...], space: Sequence[str], value: Any
) -> tuple[FieldSpec, ...]:
    """Leave out the components of a vector along axes that the model's space does not have.

    A component is a field whose name ends in an axis and that has another like it. One that is
    in the model stays, for the check says that it has no use there and it is to be removed.
    """
    present = value if isinstance(value, Mapping) else {}
    ends = {spec.key: spec.key.rpartition("_") for spec in specs}
    count = Counter(prefix for prefix, _, axis in ends.values() if axis in _COMPONENTS)

    def foreign(key: str) -> bool:
        prefix, _, axis = ends[key]
        return axis in _COMPONENTS and axis not in space and bool(prefix) and count[prefix] > 1

    return tuple(spec for spec in specs if spec.key in present or not foreign(spec.key))


def _in_time(data: Any) -> bool:
    """Whether a study of the model has a transient step, which starts from initial values."""
    studies = data.get("studies") if isinstance(data, Mapping) else None
    steps = [
        step
        for study in (studies.values() if isinstance(studies, Mapping) else ())
        for step in (study.get("steps") if isinstance(study, Mapping) else None) or ()
    ]
    return any(isinstance(step, Mapping) and step.get("type") == "transient" for step in steps)


def known_names(data: Any, picks: str) -> tuple[str, ...]:
    """Return the names a ``NAMES`` field may take, as the model declares them."""
    node: Any = data
    for key in PICK_SOURCES.get(picks, ()):
        node = node.get(key) if isinstance(node, Mapping) else None
    if isinstance(node, Mapping):
        return tuple(str(name) for name in node)
    if isinstance(node, str):
        return (node,)
    if isinstance(node, Sequence):
        return tuple(str(name) for name in node)
    return ()


def names_value(names: Sequence[str]) -> str | list[str]:
    """Write picked names as the model does: one name alone, several as a list."""
    cleaned = [name for name in dict.fromkeys(name.strip() for name in names) if name]
    return cleaned[0] if len(cleaned) == 1 else cleaned


def names_of(value: Any) -> tuple[str, ...]:
    """Read the names of a ``NAMES`` field (a name or a list of names)."""
    if isinstance(value, str):
        return tuple(name for name in split_list(value) if name)  # hole[1,2].outer is one
    if isinstance(value, Sequence):
        return tuple(str(name) for name in value)
    return ()


def _level_or_sizes(document: ModelDocument, key: str) -> tuple[str, ...]:
    """Return the keys of the mesh that ``key`` replaces: a level or sizes by hand (ADR 0075)."""
    sizes = ("max_size", "min_size")
    others = {"level": sizes, **dict.fromkeys(sizes, ("level",))}.get(key, ())
    return tuple(other for other in others if document.value(("mesh", other)) is not None)


def apply_edit(document: ModelDocument, index: SchemaIndex, path: KeyPath, value: Any) -> bool:
    """Write a form's edit into the document.

    A new ``type`` for a list item (a condition, a source, a study step) switches it to that
    variant: the keys the new variant does not know go away, the others (``boundaries``)
    stay, with their comments.

    Parameters
    ----------
    document : ModelDocument
        The model being edited.
    index : SchemaIndex
        The complete model schema.
    path : KeyPath
        The field's place.
    value : Any
        The new value, :data:`REMOVE` or a :class:`DocumentEdit`.

    Returns
    -------
    bool
        Whether the form changes shape (a new type): the caller builds it again.

    Raises
    ------
    DocumentError
        If the document cannot take the edit (a syntax error in the text).
    """
    if isinstance(value, DocumentEdit):
        value.run(document)
        return value.reshapes
    switched = path[:-2] == SHAPES and path[-1] in SWITCHED
    if path[:1] == ("co_simulation",) and _apply_exchange(document, index, path, value):
        return True
    if value is REMOVE:
        if switched and document.value(path) is not None:
            document.cut(path)  # maybe a block, with comments after it
        else:
            document.remove(path)
        return switched or _names_in_document(document, path)
    if path[:-1] == ("mesh",) and (replaced := _level_or_sizes(document, str(path[-1]))):
        for key in replaced:
            document.remove(("mesh", key))
        document.set_value(path, value)
        return True
    if path == ("geometry", "source", "primitive"):  # another shape has other fields
        document.set_value(path, value)
        return True
    if path[:-2] == SHAPES and path[-1] == "primitive":
        change_primitive(document, index, path[:-1], str(value))
        return True
    if path[: len(SHAPES)] == SHAPES and path[len(SHAPES) + 1 :][:1] == ("repeat",):
        if path[-1] == DIRECTIONS:
            change_directions(document, path[:-1], int(value))
            return True
        if path[-1] == WAY:
            change_way(document, path[:-1], str(value))
            return True
    if path and path[-1] == "type" and len(path) >= 2:
        raw, item = index.raw_at(document.data, path[:-1])
        variants = index.variants(raw)
        if str(value) in variants and isinstance(item, Mapping):
            known = set(variants[str(value)].get("properties", {}))
            for key in [key for key in item if key != "type" and key not in known]:
                document.remove((*path[:-1], str(key)))
        document.set_value(path, value)
        if path[0] == "co_simulation":
            _drop_unknown(document, index, path[:1])
        return True
    document.set_value(path, yaml_value(value))
    tables = (geometry_tables.SIDES, geometry_tables.INTERFACES, refinement_table.REFINEMENTS)
    a_table = path in tables  # maybe one now
    return switched or a_table or _names_in_document(document, path)


def _apply_exchange(
    document: ModelDocument, index: SchemaIndex, path: KeyPath, value: Any
) -> bool:
    """Write an edit of a co-simulation whose field is not written as it is shown.

    Returns
    -------
    bool
        Whether it was one, and it is written: the form is built again.
    """
    if exchange_edit.is_data(path):
        if path[-2] in (exchange_edit.DATA, exchange_edit.SENDS, exchange_edit.GIVEN):
            if value is REMOVE:
                raise DocumentError(tr("the data need the name they have in the other program"))
            declared, _ = index.raw_at(document.data, path[:-2])
            forms = tuple(declared.get(exchange_edit.FLUX_FORMS, ()))
            exchange_edit.set_field(document, path, value, forms)
            return True
        if value is False and len(path) == 6:  # a flag is written when it is on
            document.remove(path)
            return True
        return False
    block, key = path[:-1], path[-1]
    if len(path) < 2:
        return False
    word = _word_of(index, index.raw_at(document.data, block)[0])
    if not word:
        return False
    written = document.value(block)
    if value is REMOVE and key == word:  # the details are of the word
        document.remove(block)
    elif not isinstance(written, Mapping):
        whole = value if key == word else {word: written, key: value}
        if value is not REMOVE:
            document.set_value(block, yaml_value(whole))
    elif value is not REMOVE:
        document.set_value(path, yaml_value(value))
    elif set(written) <= {word, key} and _on_one_line(written):
        document.set_value(block, written.get(word))
    else:
        document.remove(path)
    return True


def _on_one_line(value: Any) -> bool:
    return isinstance(value, CommentedMap) and bool(value.fa.flow_style())


def _names_in_document(document: ModelDocument, path: KeyPath) -> bool:
    """Whether these are the names of a FreeCAD geometry, each with a field of its own."""
    kinds = [("geometry", kind) for kind in freecad.PICKS]
    return path in kinds and _from_freecad(document.value(("geometry",)))


def _drop_unknown(document: ModelDocument, index: SchemaIndex, path: KeyPath) -> None:
    """Remove the keys that the schema of a map, or of the maps inside it, has no use for."""
    schema, value = index.at(document.data, path), document.value(path)
    known = {k for k, rule in schema.get("properties", {}).items() if _usable(rule)}
    for key in list(map(str, value if isinstance(value, Mapping) else ())):
        if key not in known and schema.get("additionalProperties") is False:
            document.remove((*path, key))
        elif isinstance(value[key], Mapping):
            _drop_unknown(document, index, (*path, key))


def yaml_value(value: Any) -> Any:
    """Make a value from a form ready for the round-trip document (lists and maps in flow style).

    Names lists and expressions read best on one line, as in the examples:
    ``boundaries: [left, right]``, ``value: {expression: "..."}``.
    """
    if isinstance(value, Mapping) and not isinstance(value, CommentedMap):
        mapping = CommentedMap((str(k), yaml_value(v)) for k, v in value.items())
        if all(not isinstance(v, Mapping | list) for v in value.values()) and len(value) <= 3:
            mapping.fa.set_flow_style()
        return mapping
    if isinstance(value, list) and not isinstance(value, CommentedSeq):
        sequence = CommentedSeq(yaml_value(v) for v in value)
        sequence.fa.set_flow_style()
        return sequence
    return value


# ---------------------------------------------------------------------- building
def _hidden(path: KeyPath) -> frozenset[str]:
    if not path:
        # The versions are of the file, not of the model; omphys migrate writes the last one.
        return frozenset((*SECTION_KEYS, "schema_version", "schemas"))
    if path == ("mesh",):
        return frozenset(("level",))  # the buttons above the view choose it
    if len(path) == 1:
        return frozenset(BLOCK_GROUPS.get(str(path[0]), ()))
    if len(path) == 2 and isinstance(path[0], str):
        return frozenset(TREE_CHILDREN.get(path[0], ()))
    return frozenset()


def _part(path: KeyPath) -> FormSpec:
    """Return the form of a region (its expression) or a boundary (its sides) of shapes."""
    name = str(path[-1])
    if path[:-1] == REGIONS:
        text = tr(
            "A shape, or a union, difference or intersection of shapes, which may be nested."
        )
        spec = FieldSpec(name, path, FieldKind.YAML, tr("Expression"), text, required=True)
    else:
        text = tr("The sides of shapes whose outer faces it takes: type them, or click the faces.")
        spec = FieldSpec(
            name, path, FieldKind.NAMES, tr("Sides"), text, required=True, picks="sides"
        )
    return FormSpec(path, name, text, (spec,))


def _from_freecad(geometry: Any) -> bool:
    return isinstance(geometry, Mapping) and source_kind(geometry.get("source")) == "freecad"


def _document_fields(
    fields: Sequence[FieldSpec], geometry: Mapping[str, Any], report: DocumentReport | None
) -> tuple[FieldSpec, ...]:
    """Make the maps of a FreeCAD source groups, with a field for each name or cell."""
    made: list[FieldSpec] = []
    for spec in fields:
        written = geometry["source"].get(spec.key)
        entries = written if isinstance(written, Mapping) else {}
        inside: list[FieldSpec] = []
        if spec.key in freecad.PICKS:
            text = tr(freecad.HELP[spec.key])
            names = names_of(known_names({"geometry": geometry}, spec.key))
            for name in dict.fromkeys((*names, *map(str, entries))):
                kind = FieldKind.NAMES if freecad.named(entries.get(name)) else FieldKind.YAML
                picks = freecad.PICKS[spec.key] if kind is FieldKind.NAMES else ""
                default = None if spec.key == "interfaces" else name
                place = (*spec.path, name)
                inside.append(
                    FieldSpec(name, place, kind, name, text, default=default, picks=picks)
                )
        elif spec.path == freecad.CELLS:
            text = tr(
                "A value for the cell, or a parameter ($name); left empty, that of the file."
            )
            for name, (value, unit) in freecad.cell_values(report, entries).items():
                inside.append(
                    FieldSpec(
                        name,
                        (*spec.path, name),
                        FieldKind.QUANTITY,
                        name,
                        text,
                        default=value or None,
                        unit=unit,
                        plain=True,
                    )
                )
        else:
            made.append(spec)
            continue
        if inside:
            made.append(replace(spec, kind=FieldKind.GROUP, fields=tuple(inside)))
    return tuple(made)


def _geometry_table(index: SchemaIndex, spec: FieldSpec, geometry: Any) -> FieldSpec:
    """Make tables of the sides of a primitive and of the interfaces, where one can hold them."""
    written = geometry if isinstance(geometry, Mapping) else {}
    if spec.path == geometry_tables.INTERFACES:
        if geometry_tables.read_interfaces(written.get("interfaces")) is None:
            return spec
        text = tr(
            "The faces between two regions that have a name, for a condition or a result there. "
            "A flow counts from the first region to the second."
        )
        rename = partial(_renamed, geometry_tables.name_interface, index)
        return replace(spec, kind=FieldKind.INTERFACES, description=text, rename=rename)
    source = written.get("source")
    if spec.path != geometry_tables.SIDES[:-1] or source_kind(source) != "primitive":
        return spec
    if not isinstance(source, Mapping) or geometry_tables.read_sides(source.get("sides")) is None:
        return spec
    text = tr("Which boundary each side of the shape is. A side without a name is left alone.")
    rename = partial(_renamed, geometry_tables.name_side, index)
    return replace(
        spec,
        fields=tuple(
            replace(each, kind=FieldKind.SIDES, description=text, rename=rename)
            if each.path == geometry_tables.SIDES
            else each
            for each in spec.fields
        ),
    )


def _made_in_the_tree(geometry: Any) -> bool:
    """Whether there is no source yet, or it is of shapes, each with a form of its own."""
    source = geometry.get("source") if isinstance(geometry, Mapping) else None
    return not source or source_kind(source) == "shapes"


def _zones_table(spec: FieldSpec, mesh: Any) -> FieldSpec:
    """Make a table of the zones with smaller cells, where one can hold them."""
    written = mesh.get("refinements") if isinstance(mesh, Mapping) else None
    if spec.path != refinement_table.REFINEMENTS:
        return spec
    if refinement_table.read_refinements(written) is None:
        return spec
    text = tr("Where the cells are smaller than in the rest of the geometry, and how much.")
    return replace(spec, kind=FieldKind.REFINEMENTS, description=text)


def _renamed(
    run: Callable[[ModelDocument, SchemaIndex, Any, str], None],
    index: SchemaIndex,
    document: ModelDocument,
    row: Any,
    name: str,
) -> None:
    run(document, index, row, name)


def _space(data: Any) -> Any:
    geometry = data.get("geometry") if isinstance(data, Mapping) else None
    return geometry.get("space") if isinstance(geometry, Mapping) else None


def _fitting(spec: FieldSpec, data: Any) -> FieldSpec:
    """Offer only the primitives that fit the model's space, and the one there is."""
    if spec.key != "primitive":
        return spec
    fitting = shapes_for(_space(data))
    return replace(spec, choices=tuple(c for c in spec.choices if c in fitting))


def _with_table(
    specs: tuple[FieldSpec, ...], path: KeyPath, *, turned: bool
) -> tuple[FieldSpec, ...]:
    """Put the table of corners in the place of the fields that hold an outline."""
    text = tr(
        "The corners in order, and the line or arc from each to the "
        "next; the last goes back to the first."
    )
    if turned:
        text += " " + tr("It is given as (r, z), and turns about the z axis.")
    held = tuple((*path, key) for key in OUTLINE_KEYS)
    table = FieldSpec(
        OUTLINE,
        (*path, OUTLINE),
        FieldKind.OUTLINE,
        tr("Outline"),
        text,
        required=True,
        holds=held,
    )
    place = next(i for i, spec in enumerate(specs) if spec.key in OUTLINE_KEYS)
    others = (spec for spec in specs[place:] if spec.key not in OUTLINE_KEYS)
    return (*specs[:place], table, *others)


_TRANSFORMATION_HELP: Mapping[str, str] = {
    "angle": later(
        "The angle with its unit. In 2D a positive one is counter-clockwise; in 3D it "
        "follows the right-hand rule about the axis. For copies, from one to the next."
    ),
    "axis": later("The axis it turns about: x, y, z, or a vector such as 1, 1, 0."),
    "normal": later("The direction across the mirror: an axis, or a vector such as 1, 1, 0."),
    "center": later("The point it turns about, one length per axis."),
    "point": later("A point of the mirror, one length per axis."),
    "step": later("From one copy to the next, one length per axis."),
    "count": later("How many there are in all, the shape itself being the first."),
}


def _transformation(
    index: SchemaIndex,
    spec: FieldSpec,
    shape: Schema,
    value: Any,
    data: Any,
    kinds: frozenset[str],
) -> FieldSpec:
    """Make the field of a transformation a group turned on and off; leave the others."""
    if spec.key not in SWITCHED:
        return spec
    space = _space(data)
    written = value.get(spec.key) if isinstance(value, Mapping) else None
    spec = replace(spec, start=starting(spec.key, space), kind=FieldKind.GROUP)
    if written is None:
        return replace(spec, on=False, fields=())
    if spec.key != "repeat":
        if not isinstance(written, Mapping):
            return replace(spec, start=None, kind=FieldKind.YAML, fields=())
        fields = (_motion_field(f, space) for f in spec.fields)
        kept = (f for f in fields if f.key in written or applies(f.key, AROUND, space))
        return replace(spec, fields=tuple(kept))
    items = repeats(written)
    if items is None:
        return replace(spec, start=None, kind=FieldKind.YAML, fields=())
    choice = FieldSpec(
        DIRECTIONS,
        (*spec.path, DIRECTIONS),
        FieldKind.CHOICE,
        tr("Directions"),
        tr(
            "One makes a line or a ring; two make a grid, whose copies "
            "have two numbers: hole[1,2]."
        ),
        required=True,
        choices=tuple(range(1, max(dimension(space), len(items)) + 1)),
        shown=len(items),
    )
    options = (index.deref(a) for a in shape["properties"]["repeat"].get("anyOf", ()))
    schema = next((option for option in options if is_object(option)), {})
    if isinstance(written, Mapping):
        fields_here = _copies(index, schema, written, spec.path, space, kinds)
        return replace(spec, fields=(choice, *fields_here))
    groups = tuple(
        FieldSpec(
            str(place + 1),
            (*spec.path, place),
            FieldKind.GROUP,
            tr("Direction {0}").format(place + 1),
            fields=_copies(index, schema, item, (*spec.path, place), space, kinds),
        )
        for place, item in enumerate(items)
    )
    return replace(spec, fields=(choice, *groups))


def _copies(
    index: SchemaIndex,
    schema: Schema,
    repeat: Mapping[str, Any],
    path: KeyPath,
    space: Any,
    kinds: frozenset[str],
) -> tuple[FieldSpec, ...]:
    """Return the fields of one direction of a ``repeat``."""
    way = way_of(repeat)
    text = tr("Whether each copy is moved from the one before, or turned about a centre.")
    ways = {way: tr(way) for way in WAYS}
    choice = FieldSpec(
        WAY,
        (*path, WAY),
        FieldKind.CHOICE,
        tr("Copies"),
        text,
        True,
        choices=WAYS,
        titles=ways,
        shown=way,
    )
    fields = (
        _motion_field(f, space) for f in _fields(index, schema, repeat, path, frozenset(), kinds)
    )
    kept = tuple(f for f in fields if f.key in repeat or applies(f.key, way, space))
    return kept if dimension(space) == 1 and way != AROUND else (choice, *kept)


def _motion_field(spec: FieldSpec, space: Any) -> FieldSpec:
    """Say how a field of a transformation is edited: the schema tells only its types."""
    text = spec.description or tr(_TRANSFORMATION_HELP.get(spec.key, ""))
    spec = replace(spec, description=text)
    if spec.key == "angle":
        return replace(spec, kind=FieldKind.QUANTITY, unit="deg", plain=True, required=True)
    if spec.key in ("axis", "normal"):
        axes = ("x", "y", "z")[: dimension(space)]
        default = "z" if spec.key == "axis" else None
        return replace(spec, kind=FieldKind.DIRECTION, choices=axes, default=default)
    if spec.key in ("center", "point", "step"):
        needed = spec.key == "step"
        default = None if needed else ", ".join(["0 m"] * dimension(space))
        return replace(spec, kind=FieldKind.LIST, default=default, required=needed)
    if spec.key == "count":  # a text, so that it takes a parameter
        return replace(spec, kind=FieldKind.TEXT, allows_number=True)
    return spec


def _fields(
    index: SchemaIndex,
    schema: Schema,
    value: Any,
    path: KeyPath,
    hidden: frozenset[str],
    kinds: frozenset[str],
) -> tuple[FieldSpec, ...]:
    properties: Mapping[str, Any] = schema.get("properties", {})
    required = set(schema.get("required", ()))
    present = value if isinstance(value, Mapping) else {}

    def need(key: str, rule: Mapping[str, Any]) -> bool:
        takes = rule.get(PRIMITIVES_KEY, {})
        return key in required or takes.get(present.get("primitive")) == "required"

    specs = [
        replace(
            _field(
                index, str(key), rule, present.get(key), (*path, str(key)), need(key, rule), kinds
            ),
            unread=key not in present and not _read(rule, kinds),
        )
        for key, rule in properties.items()
        if key not in hidden and (key in present or (_usable(rule) and _takes(rule, present)))
    ]
    extra = schema.get("additionalProperties")
    for key in present:
        if key in properties or key in hidden:
            continue
        rule = extra if isinstance(extra, Mapping) else {}
        # Not a key the schema names, so one the user gave: it is shown as it is.
        spec = _field(index, str(key), rule, present[key], (*path, str(key)), False, kinds)
        specs.append(replace(spec, title=str(key)))
    return tuple(specs)


def _field(
    index: SchemaIndex,
    key: str,
    rule: Mapping[str, Any],
    value: Any,
    path: KeyPath,
    required: bool,
    kinds: frozenset[str],
) -> FieldSpec:
    schema = _written_form(index, index.resolve(rule, value), value)
    primitives = schema.get(PRIMITIVES_KEY)
    common: dict[str, Any] = {
        "key": key,
        "path": path,
        "title": field_title(key, schema),
        "description": str(schema.get("description", "")),
        "required": required,
        "default": schema.get("default"),
        "group": str(schema.get("x-omphys-group", "")),
        "advanced": bool(schema.get("x-omphys-advanced", False)) and not required,
    }
    if path == SWEEP_PATH:
        return FieldSpec(kind=FieldKind.SWEEP, **common)
    if path[:1] == ("co_simulation",) and (word := _word_of(index, rule)):
        whole = FieldSpec(kind=FieldKind.GROUP, **common)
        return _with_details(index, whole, index.deref(rule), word, value)
    if schema.get("x-omphys-kind") == "quantity" or "x-omphys-unit" in schema:
        return FieldSpec(
            kind=FieldKind.QUANTITY,
            unit=str(schema.get("x-omphys-unit", "")),
            dimension=str(schema.get("x-omphys-dimension", "")),
            varies_in=tuple(schema.get("x-omphys-varies-in", ())),
            tables_only=_tables_only(index, schema),
            **common,
        )
    picks = schema.get("x-omphys-picks")
    if picks:
        first, *others = map(str, picks)
        return FieldSpec(kind=FieldKind.NAMES, picks=first, also=tuple(others), **common)
    types = _types(index, schema)
    if primitives and types == {"array"}:
        if key in ("points", "segments"):  # lists of lists, which a line cannot hold
            return FieldSpec(kind=FieldKind.YAML, **common)
        return FieldSpec(kind=FieldKind.LIST, **common)
    choices = _choices(index, schema)
    if choices:
        return FieldSpec(
            kind=FieldKind.CHOICE, choices=choices, titles=schema.get(TITLES, {}), **common
        )
    if types == {"array"} and _plain_items(index, schema):
        return FieldSpec(kind=FieldKind.LIST, **common)
    if types == {"string", "array"} and _string_items(index, schema):
        return FieldSpec(kind=FieldKind.NAMES, **common)
    if types == {"boolean"}:
        return FieldSpec(kind=FieldKind.BOOLEAN, **common)
    if types == {"integer"}:
        return FieldSpec(kind=FieldKind.INTEGER, **common)
    if types <= {"number", "integer"} and types:
        return FieldSpec(kind=FieldKind.NUMBER, **common)
    if "string" in types and types <= {"string", "number", "integer"}:
        allows_number = bool(types & {"number", "integer"})
        return FieldSpec(kind=FieldKind.TEXT, allows_number=allows_number, **common)
    if is_object(schema) and schema.get("properties") and not _has_choice(schema):
        group = _fields(index, schema, value, path, frozenset(), kinds)
        return FieldSpec(kind=FieldKind.GROUP, fields=group, **common)
    return FieldSpec(kind=FieldKind.YAML, **common)


def _word_of(index: SchemaIndex, rule: Mapping[str, Any]) -> str:
    """Return the key of a map of details that holds what may be written alone, if it is one."""
    options = [index.deref(option) for option in index.deref(rule).get("anyOf", ())]
    words = next((o["enum"] for o in options if "enum" in o), None)
    maps = [option for option in options if is_object(option)]
    if words is None or len(maps) != 1 or len(options) != 2:
        return ""
    found = (
        str(key)
        for key, each in maps[0].get("properties", {}).items()
        if index.deref(each).get("enum") == words
    )
    return next(found, "")


def _with_details(
    index: SchemaIndex, spec: FieldSpec, schema: Schema, word: str, value: Any
) -> FieldSpec:
    """Return a word and its details as a group, however they are written."""
    options = [index.deref(option) for option in schema["anyOf"]]
    details = next(option for option in options if is_object(option))
    written = value if isinstance(value, Mapping) else {word: value}
    chosen = written.get(word)
    fields = []
    for each in _fields(index, details, written, spec.path, frozenset(), frozenset()):
        if each.key == word:
            text = each.description or spec.description
            fields.append(
                replace(
                    each,
                    description=text,
                    required=False,
                    default=schema.get("default"),
                    shown=chosen,
                    holds=(spec.path,),
                )
            )
        elif each.key in written or chosen not in (None, schema.get("default")):
            fields.append(each)
    return replace(spec, kind=FieldKind.GROUP, default=None, fields=tuple(fields))


# ---------------------------------------------------------------------- co-simulation
_DATA_HELP: Mapping[str, str] = {
    exchange_edit.READ: later(
        "What the other program gives. A value of the model reads it by its name, "
        "as an expression."
    ),
    exchange_edit.WRITE: later("What is given to the other program."),
    exchange_edit.DATA: later("The name the data have in the other program."),
    exchange_edit.SENDS: later(
        "field: the values of the field that the physics solves. flux: a flow "
        "through the boundaries, positive outwards."
    ),
    exchange_edit.FIELD: later("The field that the physics of the interface solves."),
    exchange_edit.FLUX: later(
        "A flow that the physics reports for its boundaries, such as heat_flow, "
        "or reaction_force for the force of a solid."
    ),
    "name": later("The name that the expressions of the model read."),
    "unit": later(
        "The unit of the values, for the check of the expressions; what is exchanged is in SI."
    ),
    "vector": later("One field for each coordinate: t gives t_x, t_y (and t_z)."),
}


def _data(index: SchemaIndex, spec: FieldSpec, interface: Any, model: Any) -> FieldSpec:
    """Return the ``read`` or the ``write`` of an interface as a group of its entries."""
    if spec.key not in (exchange_edit.READ, exchange_edit.WRITE):
        return spec
    declared, _ = index.raw_at(model, spec.path)
    flags = declared.get(exchange_edit.READ_FLAGS, {})
    forms = declared.get(exchange_edit.FLUX_FORMS, {})
    written = interface.get(spec.key) if isinstance(interface, Mapping) else None
    readable = written is None or isinstance(written, Mapping)
    if not readable or (spec.key == exchange_edit.WRITE and not forms):
        return spec
    solved, flows = _solved(index, model, interface), _flows(index, model, interface)
    path, only = spec.path, solved[0] if len(solved) == 1 else ""
    groups = []
    for place, (name, entry) in enumerate((written or {}).items()):
        if spec.key == exchange_edit.READ:
            told = declared.get(TITLES, {})
            fields = _read_fields(index, spec, str(name), entry, interface, flags, told)
        else:
            offered = {exchange_edit.FIELD: solved, exchange_edit.FLUX: flows}
            fields = _write_fields(index, (*path, str(name)), place, entry, offered, forms)
        title = FieldSpec(
            exchange_edit.DATA,
            (*path, exchange_edit.DATA, place),
            FieldKind.TEXT,
            tr("Name") if exchange_edit.is_short(entry, interface) else tr("Data"),
            tr(
                _DATA_HELP[
                    "name" if exchange_edit.is_short(entry, interface) else exchange_edit.DATA
                ]
            ),
            required=True,
            shown=str(name),
        )
        if not any((*path, str(name)) in (f.path, *f.holds) for f in fields):
            title = replace(title, holds=((*path, str(name)),))
        away = DocumentEdit(partial(exchange_edit.remove_entry, block=path, name=str(name)), True)
        button = EntryButton(
            tr("Remove"), tr("Remove {0} from {1}").format(name, spec.key), path, away
        )
        groups.append(
            FieldSpec(
                str(name),
                (*path, str(name)),
                FieldKind.GROUP,
                str(name),
                tr(_DATA_HELP[spec.key]),
                fields=(title, *fields),
                buttons=(button,),
            )
        )
    more = DocumentEdit(partial(exchange_edit.add_entry, block=path, field=only), True)
    last = (*path, exchange_edit.DATA, len(groups))
    button = EntryButton(tr("Add"), tr("Add data to {0}").format(spec.key), last, more)
    return replace(
        spec,
        kind=FieldKind.GROUP,
        description=tr(_DATA_HELP[spec.key]),
        fields=tuple(groups),
        buttons=(button,),
    )


def _read_fields(
    index: SchemaIndex,
    block: FieldSpec,
    name: str,
    entry: Any,
    interface: Any,
    flags: Mapping[str, str],
    titles: Mapping[str, str],
) -> tuple[FieldSpec, ...]:
    path = (*block.path, name)
    unit = FieldSpec(
        "unit",
        path,
        FieldKind.SUGGESTION,
        tr("Unit"),
        tr(_DATA_HELP["unit"]),
        required=True,
        choices=COMMON_UNITS,
    )
    if exchange_edit.is_short(entry, interface):
        return (unit,)
    if not isinstance(entry, Mapping):
        return (FieldSpec(name, path, FieldKind.YAML, tr("Value"), tr(_DATA_HELP["name"])),)
    schema = _entry_schema(index, block.path)
    fields = []
    for spec in _fields(index, schema, entry, path, frozenset(), frozenset()):
        if spec.key == "vector" and spec.key not in entry and exchange_edit.on_regions(interface):
            continue
        if spec.key in flags:
            continue
        spec = replace(spec, description=tr(_DATA_HELP.get(spec.key, spec.description)))
        fields.append(replace(unit, path=spec.path) if spec.key == "unit" else spec)
    for key, text in flags.items():
        title = titles.get(key) or in_words(key)
        fields.append(FieldSpec(key, (*path, key), FieldKind.BOOLEAN, title, text, default=False))
    return tuple(fields)


def _entry_schema(index: SchemaIndex, block: KeyPath) -> Schema:
    """Return the schema of an entry of ``read`` that is a map."""
    model: Any = {
        "co_simulation": {"interfaces": {str(block[2]): {exchange_edit.READ: {"n": {}}}}}
    }
    raw, _ = index.raw_at(model, (*block, "n"))
    options = [index.deref(option) for option in raw.get("anyOf", (raw,))]
    return next((option for option in options if is_object(option)), {})


def _write_fields(
    index: SchemaIndex,
    path: KeyPath,
    place: int,
    entry: Any,
    names: Mapping[str, tuple[str, ...]],
    forms: Mapping[str, str],
) -> tuple[FieldSpec, ...]:
    """Return the fields of an entry of ``write``, or its YAML where it is something else."""
    keys: Mapping[str, Any] = {} if entry is None else entry
    readable = isinstance(keys, Mapping)
    sources = [key for key in exchange_edit.SOURCES if readable and key in keys]
    if not readable or len(sources) > 1:
        text = tr(_DATA_HELP[exchange_edit.WRITE])
        return (FieldSpec(str(path[-1]), path, FieldKind.YAML, tr("Value"), text),)
    source = sources[0] if sources else None
    given = [form for form in forms if keys.get(form)]
    lacking = "" if source is None or keys.get(source) else source
    if source == exchange_edit.FLUX and len(given) != 1:
        lacking = exchange_edit.GIVEN
    block = path[:-1]
    told = " ".join(f"{form}: {text}." for form, text in forms.items() if text)

    def choice(key: str, title: str, choices: tuple[str, ...], shown: Any) -> FieldSpec:
        """Return a field that says how the entry is written, not a key of it."""
        held = [(*path, form) for form in forms if key == exchange_edit.GIVEN]
        if lacking == key or (source is None and key == exchange_edit.SENDS):
            held.append(path)
        return FieldSpec(
            key,
            (*block, key, place),
            FieldKind.CHOICE,
            title,
            tr(_DATA_HELP.get(key, told)),
            required=True,
            choices=choices,
            shown=shown,
            holds=tuple(held),
        )

    fields = [choice(exchange_edit.SENDS, tr("Sends"), exchange_edit.SOURCES, source)]
    if source is not None:
        offered = names[source]
        fields.append(
            FieldSpec(
                source,
                (*path, source),
                FieldKind.SUGGESTION if offered else FieldKind.TEXT,
                tr("Field") if source == exchange_edit.FIELD else tr("Flux"),
                tr(_DATA_HELP[source]),
                required=True,
                choices=offered,
                holds=(path,) if lacking == source else (),
            )
        )
    if source == exchange_edit.FLUX:
        shown = given[0] if len(given) == 1 else None
        fields.append(choice(exchange_edit.GIVEN, tr("Given as"), tuple(forms), shown))
    known = {*exchange_edit.SOURCES, *(forms if source == exchange_edit.FLUX else ())}
    rest = {key: value for key, value in keys.items() if key not in known}
    fields.extend(_fields(index, {}, rest, path, frozenset(), frozenset()))
    return tuple(fields)


def _solved(index: SchemaIndex, model: Any, interface: Any) -> tuple[str, ...]:
    """Return the fields that the physics of an interface solves, as the schema names them."""
    physics = interface.get("physics") if isinstance(interface, Mapping) else None
    if physics not in known_names(model, "physics"):
        return ()
    schema = index.at(model, ("physics", str(physics), "initial"))
    return tuple(map(str, schema.get("properties", ())))


def _flows(index: SchemaIndex, model: Any, interface: Any) -> tuple[str, ...]:
    """Return the boundary flows that the physics of an interface declares, if it does."""
    physics = interface.get("physics") if isinstance(interface, Mapping) else None
    if physics not in known_names(model, "physics"):
        return ()
    schema = index.at(model, ("physics", str(physics)))
    return tuple(map(str, schema.get(exchange_edit.BOUNDARY_FLOWS, ())))


def _written_form(index: SchemaIndex, schema: Schema, value: Any) -> Schema:
    """Return the form a value has, where it is a choice or a map with its details."""
    options = [index.deref(option) for option in schema.get("anyOf", ())]
    maps = [option for option in options if is_object(option)]
    if len(options) != 2 or len(maps) != 1 or not any("enum" in option for option in options):
        return schema
    chosen = next(o for o in options if is_object(o) == isinstance(value, Mapping))
    rest = {key: item for key, item in schema.items() if key != "anyOf"}
    return {**chosen, **(rest if chosen not in maps else {**rest, "default": None})}


def _tables_only(index: SchemaIndex, schema: Schema) -> bool:
    keys = {key for a in schema.get("anyOf", ()) for key in index.deref(a).get("properties", ())}
    return "table" in keys and "expression" not in keys


def _kinds_in(data: Any) -> frozenset[str]:
    """Return the physics and coupling types the model uses."""
    found: set[str] = set()
    model = data if isinstance(data, Mapping) else {}
    for section in ("physics", "couplings"):
        entries = model.get(section)
        for entry in entries.values() if isinstance(entries, Mapping) else ():
            if isinstance(entry, Mapping) and isinstance(entry.get("type"), str):
                found.add(entry["type"])
    return frozenset(found)


def _usable(rule: Mapping[str, Any]) -> bool:
    """Whether a field may hold anything.

    Not a block that must be empty: ``bodies`` of a physics that reports nothing per body,
    ``options`` of one that offers none, ``boundaries`` of a co-simulation through regions.
    """
    if rule.get("maxProperties") == 0 or rule.get("maxItems") == 0:
        return False
    return bool(rule.get("properties", True)) or rule.get("additionalProperties") is not False


def _read(rule: Mapping[str, Any], kinds: frozenset[str]) -> bool:
    """Whether a physics or a coupling of the model reads a material property."""
    needed_by = rule.get("x-omphys-needed-by")
    return not isinstance(needed_by, Mapping) or bool(kinds & set(needed_by))


def _takes(rule: Mapping[str, Any], shape: Mapping[str, Any]) -> bool:
    """Whether a shape's primitive takes a field (all, while it has none)."""
    primitives = rule.get(PRIMITIVES_KEY)
    kind = shape.get("primitive")
    return not isinstance(primitives, Mapping) or not kind or kind in primitives


def _types(index: SchemaIndex, schema: Schema) -> set[str]:
    options = [index.deref(a) for key in ("anyOf", "oneOf") for a in schema.get(key, ())]
    kinds: set[str] = set()
    for option in options or [schema]:
        kind = option.get("type")
        if isinstance(kind, list):
            kinds.update(str(k) for k in kind)
        else:
            kinds.add(str(kind) if isinstance(kind, str) else "unknown")
    kinds.discard("null")
    return kinds


def _plain_items(index: SchemaIndex, schema: Schema) -> bool:
    """Whether a list holds only texts and numbers (coordinates, instants): it fits in a line."""
    options = [index.deref(a) for a in schema.get("anyOf", (schema,))]
    items = [index.deref(o.get("items", {})) for o in options if o.get("type") == "array"]
    return all(_types(index, item) <= {"string", "number", "integer"} for item in items)


def _string_items(index: SchemaIndex, schema: Schema) -> bool:
    options = [index.deref(a) for key in ("anyOf", "oneOf") for a in schema.get(key, ())]
    arrays = [o for o in options if o.get("type") == "array"]
    return all(index.deref(o.get("items", {})).get("type") == "string" for o in arrays)


def _choices(index: SchemaIndex, schema: Schema) -> tuple[Any, ...]:
    if "enum" in schema:
        values = tuple(schema["enum"])  # a flag listed plain and quoted is one choice
        return tuple(v for v in values if not (v in ("true", "false") and (v == "true") in values))
    if "const" in schema:
        return (schema["const"],)
    for key in ("anyOf", "oneOf"):
        options = [index.deref(a) for a in schema.get(key, ())]
        options = [o for o in options if o.get("type") != "null"]
        if len(options) == 1 and "enum" in options[0]:
            return tuple(options[0]["enum"])
    return ()


def _has_choice(schema: Schema) -> bool:
    return any(key in schema for key in ("anyOf", "oneOf"))


def _type_field(path: KeyPath) -> FieldSpec:
    return FieldSpec("type", (*path, "type"), FieldKind.CHOICE, tr("Type"), required=True)


def _variant_field(spec: FieldSpec, variants: Mapping[str, Schema]) -> FieldSpec:
    return FieldSpec(
        key=spec.key,
        path=spec.path,
        kind=FieldKind.CHOICE,
        title=spec.title,
        description=spec.description
        or tr("The kind of this item; changing it changes its fields."),
        required=True,
        choices=tuple(variants),
        titles={k: str(rule[TITLE]) for k, rule in variants.items() if TITLE in rule},
    )


def _first_line(text: Any) -> str:
    return str(text).strip().split("\n\n", 1)[0].replace("\n", " ")
