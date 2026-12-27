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
- anything else (a list of points, a table, a PDE's ``equation``, a section read by code):
  a YAML text, checked like the rest of the model.

UI hints (ADR 0036 §3), optional: ``x-omphys-group`` (a heading) and ``x-omphys-advanced``
(folded) on a property; a missing hint never blocks a form.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from omphys_gui.model import freecad
from omphys_gui.model.builder import (
    BOUNDARIES,
    PRIMITIVES_KEY,
    REGIONS,
    SHAPES,
    split_list,
)
from omphys_gui.model.document import KeyPath, ModelDocument
from omphys_gui.model.geometry import OUTLINE_KEYS, shapes_for, source_kind
from omphys_gui.model.outline import BLOCK_GROUPS, SECTION_KEYS
from omphys_gui.model.outline_edit import OUTLINE, change_primitive, read_table
from omphys_gui.model.schema import Schema, SchemaIndex, is_object
from omphys_gui.model.transforms import (
    AROUND,
    DIRECTIONS,
    SWITCHED,
    WAY,
    WAYS,
    applies,
    change_directions,
    change_way,
    dimension,
    repeats,
    starting,
    way_of,
)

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
    """

    run: Callable[[ModelDocument], None]
    reshapes: bool = False


class FieldKind(StrEnum):
    """How a field is edited."""

    TEXT = "text"
    NUMBER = "number"
    INTEGER = "integer"
    BOOLEAN = "boolean"
    CHOICE = "choice"
    NAMES = "names"
    LIST = "list"
    DIRECTION = "direction"
    QUANTITY = "quantity"
    GROUP = "group"
    SWEEP = "sweep"
    OUTLINE = "outline"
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
        The values of a choice.
    unit : str, optional
        The SI unit of a quantity (pint notation), ``""`` for dimensionless.
    dimension : str, optional
        The dimension of a quantity, as text (e.g. ``W/(m^2*K)``).
    varies_in : tuple of str, optional
        What a quantity may vary in (``space``, ``time``, ``field``): it may then be an
        expression or a table.
    picks : str, optional
        What names a ``NAMES`` field takes (``regions``, ``boundaries``...; ``sides`` of shapes).
    allows_number : bool, optional
        Whether a ``TEXT`` field may also hold a number (written as a number then).
    fields : tuple of FieldSpec, optional
        The fields of a ``GROUP``.
    group : str, optional
        Heading the field goes under (UI hint).
    advanced : bool, optional
        Whether the field is folded away (UI hint).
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
    """

    key: str
    path: KeyPath
    kind: FieldKind
    title: str
    description: str = ""
    required: bool = False
    default: Any = None
    choices: tuple[Any, ...] = ()
    unit: str = ""
    dimension: str = ""
    varies_in: tuple[str, ...] = ()
    picks: str = ""
    allows_number: bool = False
    fields: tuple[FieldSpec, ...] = ()
    group: str = ""
    advanced: bool = False
    start: Any = None
    on: bool = True
    tables_only: bool = False
    plain: bool = False
    shown: Any = None
    holds: tuple[KeyPath, ...] = ()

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
        """Return the field whose path is the longest start of ``path`` (where a problem shows)."""
        best: FieldSpec | None = None
        for spec in self.walk():
            here = any(path[: len(place)] == place for place in (spec.path, *spec.holds))
            if here and (best is None or len(spec.path) > len(best.path)):
                best = spec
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
    title = str(schema.get("title") or (path[-1] if path else "Model"))
    if variants:
        title = str(value.get("type") if isinstance(value, Mapping) else "") or title
    specs = _fields(index, schema, value, path, hidden, _kinds_in(data))
    if path == ("geometry",) and _from_freecad(value):
        specs = tuple(
            replace(spec, fields=_document_fields(spec.fields, value, report))
            if spec.path == freecad.SOURCE
            else spec
            for spec in specs
        )
    if path[:-1] == SHAPES:
        kinds = _kinds_in(data)
        specs = tuple(
            _transformation(index, _fitting(spec, data), schema, value, data, kinds)
            for spec in specs
            if spec.key != "rotate" or dimension(_space(data)) > 1 or "rotate" in (value or {})
        )
        if read_table(value, data.get("parameters")) is not None:
            specs = _with_table(specs, path, turned=value.get("primitive") == "revolve")
    if variants:
        specs = tuple(
            _variant_field(spec, tuple(variants)) if spec.key == "type" else spec for spec in specs
        )
        if not any(spec.key == "type" for spec in specs):
            specs = (_variant_field(_type_field(path), tuple(variants)), *specs)
    return FormSpec(path, title, _first_line(schema.get("description", "")), specs)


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
    if value is REMOVE:
        if switched and document.value(path) is not None:
            document.cut(path)  # maybe a block, with comments after it
        else:
            document.remove(path)
        return switched or _names_in_document(document, path)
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
    return switched or _names_in_document(document, path)


def _names_in_document(document: ModelDocument, path: KeyPath) -> bool:
    """Whether these are the names of a FreeCAD geometry, each with a field of its own."""
    kinds = [("geometry", kind) for kind in freecad.PICKS]
    return path in kinds and _from_freecad(document.value(("geometry",)))


def _drop_unknown(document: ModelDocument, index: SchemaIndex, path: KeyPath) -> None:
    """Remove the keys that the schema of a map, or of the maps inside it, has no use for."""
    schema, value = index.at(document.data, path), document.value(path)
    known = {k for k, rule in schema.get("properties", {}).items() if _needed(rule, frozenset())}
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
        return frozenset((*SECTION_KEYS, "schemas"))  # omphys migrate writes the latter
    if len(path) == 1:
        return frozenset(BLOCK_GROUPS.get(str(path[0]), ()))
    if len(path) == 2 and isinstance(path[0], str):
        return frozenset(TREE_CHILDREN.get(path[0], ()))
    return frozenset()


def _part(path: KeyPath) -> FormSpec:
    """Return the form of a region (its expression) or a boundary (its sides) of shapes."""
    name = str(path[-1])
    if path[:-1] == REGIONS:
        text = "A shape, or a union, difference or intersection of shapes, which may be nested."
        spec = FieldSpec(name, path, FieldKind.YAML, "Expression", text, required=True)
    else:
        text = "The sides of shapes whose outer faces it takes: type them, or click the faces."
        spec = FieldSpec(name, path, FieldKind.NAMES, "Sides", text, required=True, picks="sides")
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
            text = freecad.HELP[spec.key]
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
            text = "A value for the cell, or a parameter ($name); left empty, that of the file."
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
    text = (
        "The corners in order, and the line or arc from each to the next; the last goes back to "
        "the first."
    )
    if turned:
        text += " It is given as (r, z), and turns about the z axis."
    held = tuple((*path, key) for key in OUTLINE_KEYS)
    table = FieldSpec(
        OUTLINE, (*path, OUTLINE), FieldKind.OUTLINE, "Outline", text, required=True, holds=held
    )
    place = next(i for i, spec in enumerate(specs) if spec.key in OUTLINE_KEYS)
    others = (spec for spec in specs[place:] if spec.key not in OUTLINE_KEYS)
    return (*specs[:place], table, *others)


_TRANSFORMATION_HELP: Mapping[str, str] = {
    "angle": "The angle with its unit. In 2D a positive one is counter-clockwise; in 3D it "
    "follows the right-hand rule about the axis. For copies, from one to the next.",
    "axis": "The axis it turns about: x, y, z, or a vector such as 1, 1, 0.",
    "normal": "The direction across the mirror: an axis, or a vector such as 1, 1, 0.",
    "center": "The point it turns about, one length per axis.",
    "point": "A point of the mirror, one length per axis.",
    "step": "From one copy to the next, one length per axis.",
    "count": "How many there are in all, the shape itself being the first.",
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
        "Directions",
        "One makes a line or a ring; two make a grid, whose copies have two numbers: hole[1,2].",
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
            f"Direction {place + 1}",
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
    text = "Whether each copy is moved from the one before, or turned about a centre."
    choice = FieldSpec(
        WAY, (*path, WAY), FieldKind.CHOICE, "Copies", text, True, choices=WAYS, shown=way
    )
    fields = (
        _motion_field(f, space) for f in _fields(index, schema, repeat, path, frozenset(), kinds)
    )
    kept = tuple(f for f in fields if f.key in repeat or applies(f.key, way, space))
    return kept if dimension(space) == 1 and way != AROUND else (choice, *kept)


def _motion_field(spec: FieldSpec, space: Any) -> FieldSpec:
    """Say how a field of a transformation is edited: the schema tells only its types."""
    text = spec.description or _TRANSFORMATION_HELP.get(spec.key, "")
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
        _field(index, str(key), rule, present.get(key), (*path, str(key)), need(key, rule), kinds)
        for key, rule in properties.items()
        if key not in hidden
        and (key in present or (_needed(rule, kinds) and _takes(rule, present)))
    ]
    extra = schema.get("additionalProperties")
    for key in present:
        if key in properties or key in hidden:
            continue
        rule = extra if isinstance(extra, Mapping) else {}
        specs.append(_field(index, str(key), rule, present[key], (*path, str(key)), False, kinds))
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
        "title": _title(key, schema),
        "description": str(schema.get("description", "")),
        "required": required,
        "default": schema.get("default"),
        "group": str(schema.get("x-omphys-group", "")),
        "advanced": bool(schema.get("x-omphys-advanced", False)),
    }
    if path == SWEEP_PATH:
        return FieldSpec(kind=FieldKind.SWEEP, **common)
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
        return FieldSpec(kind=FieldKind.NAMES, picks=str(next(iter(picks))), **common)
    types = _types(index, schema)
    if primitives and types == {"array"}:
        if key in ("points", "segments"):  # lists of lists, which a line cannot hold
            return FieldSpec(kind=FieldKind.YAML, **common)
        return FieldSpec(kind=FieldKind.LIST, **common)
    choices = _choices(index, schema)
    if choices:
        return FieldSpec(kind=FieldKind.CHOICE, choices=choices, **common)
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


def _needed(rule: Mapping[str, Any], kinds: frozenset[str]) -> bool:
    """Whether a field has a use in the model.

    Not a block that must be empty (``bodies`` of a physics that reports nothing per body,
    ``boundaries`` of a co-simulation through regions),
    nor a material property that no physics of the model reads (all have, if no physics yet).
    """
    if rule.get("maxProperties") == 0 or rule.get("maxItems") == 0:
        return False
    needed_by = rule.get("x-omphys-needed-by")
    if not isinstance(needed_by, Mapping) or not kinds:
        return True
    return bool(kinds & set(needed_by))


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
    return FieldSpec("type", (*path, "type"), FieldKind.CHOICE, "Type", required=True)


def _variant_field(spec: FieldSpec, variants: tuple[str, ...]) -> FieldSpec:
    return FieldSpec(
        key=spec.key,
        path=spec.path,
        kind=FieldKind.CHOICE,
        title=spec.title,
        description=spec.description or "The kind of this item; changing it changes its fields.",
        required=True,
        choices=variants,
    )


def _title(key: str, schema: Schema) -> str:
    title = schema.get("title")
    if isinstance(title, str) and title and title != key and " " in title:
        return title
    return key.replace("_", " ").capitalize()


def _first_line(text: Any) -> str:
    return str(text).strip().split("\n\n", 1)[0].replace("\n", " ")
