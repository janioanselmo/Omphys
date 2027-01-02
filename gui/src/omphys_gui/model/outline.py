"""The model tree of the GUI: the sections of a model file and what each one holds.

Built from the document's data alone (no schema, no Qt): a node per section, per named
entry (a material, a physics, a study) and per list item (a boundary condition, a source,
a study step), each with the key path the forms, the problems and the YAML tab share. A
geometry built from shapes shows its shapes, regions and boundaries (ADR 0066).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from omphys_gui.model.builder import BOUNDARIES, REGIONS, SHAPES, describe, side_names
from omphys_gui.model.document import KeyPath
from omphys_gui.model.geometry import shape_title
from omphys_gui.model.language import later, tr
from omphys_gui.model.titles import choice_text
from omphys_gui.model.transforms import repeats


class NodeKind(StrEnum):
    """What a node of the tree stands for."""

    MODEL = "model"
    """The model as a whole (name, description, schema version)."""
    SECTION = "section"
    """A top-level section of the file (``geometry``, ``materials``...)."""
    ENTRY = "entry"
    """A named entry of a section (a material, a physics, a study)."""
    GROUP = "group"
    """A list inside an entry (a physics' boundary conditions, a study's steps)."""
    ITEM = "item"
    """One item of such a list."""


Titles = Callable[[KeyPath], str]
"""Gives the title of the type of the entry or item at a key path, empty without a type."""


@dataclass(frozen=True, slots=True)
class OutlineNode:
    """A node of the model tree.

    Parameters
    ----------
    label : str
        What the tree shows.
    path : KeyPath
        Where the node's value is in the model.
    kind : NodeKind
        What the node stands for.
    children : tuple of OutlineNode, optional
        The nodes under it.
    detail : str, optional
        A short description (the type of a physics, the boundaries of a condition).
    in_file : str, optional
        The name in the model file of what the label or the detail says in words.
    place : str, optional
        Where a condition, a source or a material is, shortened: ``hot + 2``.
    """

    label: str
    path: KeyPath
    kind: NodeKind
    children: tuple[OutlineNode, ...] = ()
    detail: str = ""
    in_file: str = ""
    place: str = ""

    @property
    def type_beside(self) -> str:
        """The type of an entry that the user named, to show beside the name.

        Of a shape, a region or a boundary it is what it is made of; of a condition, a source or
        a material, where it is.
        """
        if self.place:
            return self.place
        if self.path[:-1] in (SHAPES, REGIONS, BOUNDARIES):
            return self.detail if self.label != self.detail else ""
        named = self.kind is NodeKind.ENTRY and self.in_file and self.label != self.detail
        return self.detail if named else ""

    def walk(self) -> tuple[OutlineNode, ...]:
        """Return this node and every node under it, depth first."""
        nodes: list[OutlineNode] = [self]
        for child in self.children:
            nodes.extend(child.walk())
        return tuple(nodes)


@dataclass(frozen=True, slots=True)
class _Section:
    key: str
    label: str
    always: bool
    named: bool
    groups: tuple[tuple[str, str], ...] = ()


_SECTIONS = (
    _Section("parameters", later("Parameters"), always=False, named=True),
    _Section("geometry", later("Geometry"), always=True, named=False),
    _Section("mesh", later("Mesh"), always=True, named=False),
    _Section("constraints", later("Constraints"), always=False, named=True),
    _Section("materials", later("Materials"), always=True, named=True),
    _Section(
        "physics",
        later("Physics"),
        always=True,
        named=True,
        groups=(
            ("boundary_conditions", later("Boundary conditions")),
            ("sources", later("Sources")),
        ),
    ),
    _Section("couplings", later("Couplings"), always=False, named=True),
    _Section(
        "studies", later("Studies"), always=True, named=True, groups=(("steps", later("Steps")),)
    ),
    _Section("probes", later("Probes"), always=False, named=True),
    _Section("state_variables", later("State variables"), always=False, named=True),
    _Section("global_variables", later("Global variables"), always=False, named=True),
    _Section("events", later("Events"), always=False, named=True),
    _Section(
        "co_simulation",
        later("Co-simulation"),
        always=False,
        named=False,
        groups=(("interfaces", later("Interfaces")),),
    ),
    _Section("sweep", later("Sweep"), always=True, named=False),
    _Section(
        "output",
        later("Output"),
        always=False,
        named=False,
        groups=(
            ("region_integrals", later("Region integrals")),
            ("boundary_integrals", later("Boundary integrals")),
        ),
    ),
    _Section("verification", later("Expected value"), always=False, named=False),
    _Section("views", later("Saved views"), always=False, named=True),
)
"""The sections in the order of a model file; ``always``: shown even when the file has none."""

SECTION_KEYS = tuple(section.key for section in _SECTIONS)
"""The top-level keys the tree knows, in its order."""

BLOCK_GROUPS = {
    section.key: tuple(key for key, _ in section.groups)
    for section in _SECTIONS
    if section.groups and not section.named
}
"""The maps of named entries that a section of fixed keys holds: nodes, not fields of its form."""


def outline(data: Any, titles: Titles | None = None) -> tuple[OutlineNode, ...]:
    """Build the model tree of a document's data (``ModelDocument.data``).

    Parameters
    ----------
    data : Any
        The model read as maps and lists; anything else gives the empty sections.
    titles : callable, optional
        Gives the title of the type of the entry or item at a key path
        (:meth:`~omphys_gui.model.schema.SchemaIndex.type_title`); made from the type without it.

    Returns
    -------
    tuple of OutlineNode
        The model node, then a node per section, in the order of a model file.

    Examples
    --------
    >>> tree = outline({"name": "slab", "physics": {"heat": {"type": "heat_transfer"}}})
    >>> [node.label for node in tree][:3]
    ['slab', 'Geometry', 'Mesh']
    >>> tree[4].children[0].label, tree[4].children[0].detail
    ('heat', 'Heat transfer')
    """
    model = data if isinstance(data, Mapping) else {}
    name = model.get("name")
    nodes = [OutlineNode(str(name) if name else tr("Model"), (), NodeKind.MODEL)]
    for section in _SECTIONS:
        if section.key not in model and not section.always:
            continue
        nodes.append(_section(section, model.get(section.key), titles or _from_type(model)))
    return tuple(nodes)


def find(nodes: Sequence[OutlineNode], path: KeyPath) -> OutlineNode | None:
    """Return the deepest node whose path starts ``path`` (where a problem there shows)."""
    best: OutlineNode | None = None
    for root in nodes:
        for node in root.walk():
            if path[: len(node.path)] == node.path and (
                best is None or len(node.path) > len(best.path)
            ):
                best = node
    return best


def words_of(nodes: Sequence[OutlineNode], path: KeyPath, field: Callable[[KeyPath], str]) -> str:
    """Return a key path in words: the nodes of the tree that hold it, then its fields.

    Parameters
    ----------
    nodes : sequence of OutlineNode
        The tree.
    path : KeyPath
        Where, in the model.
    field : callable
        Gives the label of the key at a path that has no node of its own.

    Examples
    --------
    >>> tree = outline({"physics": {"heat": {"type": "heat_transfer"}}})
    >>> words_of(tree, ("physics", "heat", "region"), lambda path: "Region").split()[::2]
    ['Physics', 'heat', 'Region']
    """
    if not path:
        return tr("Model")
    named = {node.path: node.label for root in nodes for node in root.walk()}
    words = []
    for end in range(1, len(path) + 1):
        here = path[:end]
        if here in named:
            words.append(named[here])
        elif isinstance(here[-1], int):
            words.append(str(here[-1] + 1))
        else:
            words.append(field(here))
    return " \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK} ".join(words)


def _section(section: _Section, value: Any, titles: Titles) -> OutlineNode:
    path: KeyPath = (section.key,)
    if section.key == "geometry":
        return OutlineNode(tr(section.label), path, NodeKind.SECTION, _shapes(value))
    if not isinstance(value, Mapping):
        return OutlineNode(tr(section.label), path, NodeKind.SECTION)
    if not section.named:
        groups = tuple(
            _named_group((*path, key), tr(label), value[key])
            for key, label in section.groups
            if isinstance(value.get(key), Mapping)
        )
        return OutlineNode(tr(section.label), path, NodeKind.SECTION, groups)
    entries = tuple(
        _entry(section, str(name), entry, titles)
        for name, entry in value.items()
        if name is not None
    )
    return OutlineNode(tr(section.label), path, NodeKind.SECTION, entries)


def _named_group(path: KeyPath, label: str, entries: Mapping[Any, Any]) -> OutlineNode:
    children = []
    for name, value in entries.items():
        entry = value if isinstance(value, Mapping) else {}
        detail = str(entry.get("expression") or _entry_detail(entry))
        children.append(OutlineNode(str(name), (*path, str(name)), NodeKind.ENTRY, (), detail))
    return OutlineNode(label, path, NodeKind.GROUP, tuple(children))


def _shapes(geometry: Any) -> tuple[OutlineNode, ...]:
    """Return the shapes, regions and boundaries of a geometry built from shapes."""
    source = geometry.get("source") if isinstance(geometry, Mapping) else None
    if not isinstance(source, Mapping) or "shapes" not in source:
        return ()
    groups = []
    for path, label in (
        (SHAPES, tr("Shapes")),
        (REGIONS, tr("Regions")),
        (BOUNDARIES, tr("Boundaries")),
    ):
        block = source.get(path[-1])
        entries = tuple(
            OutlineNode(str(name), (*path, str(name)), NodeKind.ENTRY, (), _made_of(path, value))
            for name, value in (block.items() if isinstance(block, Mapping) else ())
        )
        groups.append(OutlineNode(label, path, NodeKind.GROUP, entries))
    return tuple(groups)


def _made_of(block: KeyPath, value: Any) -> str:
    """Say what a shape, region or boundary is: its primitive, expression or sides."""
    if block == SHAPES:
        if not isinstance(value, Mapping):
            return ""
        copies = "".join(
            f" \N{MULTIPLICATION SIGN}{item.get('count', '?')}"
            for item in repeats(value.get("repeat")) or ()
        )
        return f"{shape_title(value.get('primitive'))}{copies}"
    return describe(value) if block == REGIONS else ", ".join(side_names(value))


def _entry(section: _Section, name: str, value: Any, titles: Titles) -> OutlineNode:
    path: KeyPath = (section.key, name)
    if section.key == "parameters":
        return OutlineNode(name, path, NodeKind.ENTRY, (), "" if value is None else str(value))
    entry = value if isinstance(value, Mapping) else {}
    groups = tuple(
        _group(path, key, tr(label), entry[key], titles)
        for key, label in section.groups
        if isinstance(entry.get(key), Sequence) and not isinstance(entry.get(key), str)
    )
    if section.key == "views":  # its icon says of which kind it is
        return OutlineNode(name, path, NodeKind.ENTRY)
    title = titles(path)
    label = entry_label(name, entry, title)
    detail = title or _entry_detail(entry)
    place = _first(entry) if section.key == "materials" else ""
    return OutlineNode(label, path, NodeKind.ENTRY, groups, detail, _kind(entry), place)


def entry_label(name: str, entry: Any, title: str = "") -> str:
    """Return what to call an entry: its name, or its type in words if it has no other name."""
    return (title or choice_text(name)) if name == _kind(entry) else name


def _from_type(model: Any) -> Titles:
    """Return titles made from the types alone, while there is no schema."""

    def title(path: KeyPath) -> str:
        value = model
        for key in path:
            if isinstance(value, Mapping):  # the tree has every name as a text, also 1 and true
                value = next((inside for name, inside in value.items() if str(name) == key), None)
            else:
                value = value[key]
        return choice_text(_kind(value))

    return title


def _group(
    parent: KeyPath, key: str, label: str, items: Sequence[Any], titles: Titles
) -> OutlineNode:
    path: KeyPath = (*parent, key)
    children = tuple(
        OutlineNode(
            _item_label(index, item, titles((*path, index))),
            (*path, index),
            NodeKind.ITEM,
            (),
            _where(item),
            _kind(item),
            _first(item),
        )
        for index, item in enumerate(items)
    )
    return OutlineNode(label, path, NodeKind.GROUP, children)


def _entry_detail(entry: Mapping[str, Any]) -> str:
    library = entry.get("library")
    return library if isinstance(library, str) else _where(entry)


def _kind(entry: Any) -> str:
    """Return the type of an entry or an item, as the file writes it."""
    kind = entry.get("type") if isinstance(entry, Mapping) else None
    return kind if isinstance(kind, str) else ""


def _item_label(index: int, item: Any, title: str) -> str:
    name = item.get("name") if isinstance(item, Mapping) else None
    text = str(name or title or "item")
    return f"{index + 1}. {text}"


def _where(item: Any) -> str:
    return ", ".join(_places(item))


def _first(item: Any) -> str:
    """Return the first place of an item and how many more it has."""
    first, *others = _places(item) or ("",)
    return f"{first} + {len(others)}" if others else first


def _places(item: Any) -> tuple[str, ...]:
    if not isinstance(item, Mapping):
        return ()
    for key in ("boundaries", "regions", "interfaces"):
        names = item.get(key)
        if isinstance(names, str):
            return (names,)
        if isinstance(names, Sequence) and names:
            return tuple(map(str, names))
    return ()
