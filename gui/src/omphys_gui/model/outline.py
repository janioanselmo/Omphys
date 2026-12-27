"""The model tree of the GUI: the sections of a model file and what each one holds.

Built from the document's data alone (no schema, no Qt): a node per section, per named
entry (a material, a physics, a study) and per list item (a boundary condition, a source,
a study step), each with the key path the forms, the problems and the YAML tab share. A
geometry built from shapes shows its shapes, regions and boundaries (ADR 0066).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from omphys_gui.model.builder import BOUNDARIES, REGIONS, SHAPES, describe, side_names
from omphys_gui.model.document import KeyPath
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
    """

    label: str
    path: KeyPath
    kind: NodeKind
    children: tuple[OutlineNode, ...] = ()
    detail: str = ""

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
    _Section("parameters", "Parameters", always=False, named=True),
    _Section("geometry", "Geometry", always=True, named=False),
    _Section("mesh", "Mesh", always=True, named=False),
    _Section("constraints", "Constraints", always=False, named=True),
    _Section("materials", "Materials", always=True, named=True),
    _Section(
        "physics",
        "Physics",
        always=True,
        named=True,
        groups=(("boundary_conditions", "Boundary conditions"), ("sources", "Sources")),
    ),
    _Section("couplings", "Couplings", always=False, named=True),
    _Section("studies", "Studies", always=True, named=True, groups=(("steps", "Steps"),)),
    _Section("probes", "Probes", always=False, named=True),
    _Section("state_variables", "State variables", always=False, named=True),
    _Section("global_variables", "Global variables", always=False, named=True),
    _Section("events", "Events", always=False, named=True),
    _Section(
        "co_simulation",
        "Co-simulation",
        always=False,
        named=False,
        groups=(("interfaces", "Interfaces"),),
    ),
    _Section("sweep", "Sweep", always=True, named=False),
    _Section(
        "output",
        "Output",
        always=False,
        named=False,
        groups=(("region_integrals", "Region integrals"),),
    ),
    _Section("verification", "Verification", always=False, named=False),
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


def outline(data: Any) -> tuple[OutlineNode, ...]:
    """Build the model tree of a document's data (``ModelDocument.data``).

    Parameters
    ----------
    data : Any
        The model read as maps and lists; anything else gives the empty sections.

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
    ('heat', 'heat_transfer')
    """
    model = data if isinstance(data, Mapping) else {}
    name = model.get("name")
    nodes = [OutlineNode(str(name) if name else "Model", (), NodeKind.MODEL)]
    for section in _SECTIONS:
        if section.key not in model and not section.always:
            continue
        nodes.append(_section(section, model.get(section.key)))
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


def _section(section: _Section, value: Any) -> OutlineNode:
    path: KeyPath = (section.key,)
    if section.key == "geometry":
        return OutlineNode(section.label, path, NodeKind.SECTION, _shapes(value))
    if not isinstance(value, Mapping):
        return OutlineNode(section.label, path, NodeKind.SECTION)
    if not section.named:
        groups = tuple(
            _named_group((*path, key), label, value[key])
            for key, label in section.groups
            if isinstance(value.get(key), Mapping)
        )
        return OutlineNode(section.label, path, NodeKind.SECTION, groups)
    entries = tuple(
        _entry(section, str(name), entry) for name, entry in value.items() if name is not None
    )
    return OutlineNode(section.label, path, NodeKind.SECTION, entries)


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
    for path, label in ((SHAPES, "Shapes"), (REGIONS, "Regions"), (BOUNDARIES, "Boundaries")):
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
        return f"{value.get('primitive', '')}{copies}"
    return describe(value) if block == REGIONS else ", ".join(side_names(value))


def _entry(section: _Section, name: str, value: Any) -> OutlineNode:
    path: KeyPath = (section.key, name)
    if section.key == "parameters":
        return OutlineNode(name, path, NodeKind.ENTRY, (), "" if value is None else str(value))
    entry = value if isinstance(value, Mapping) else {}
    groups = tuple(
        _group(path, key, label, entry[key])
        for key, label in section.groups
        if isinstance(entry.get(key), Sequence) and not isinstance(entry.get(key), str)
    )
    return OutlineNode(name, path, NodeKind.ENTRY, groups, _entry_detail(entry))


def _group(parent: KeyPath, key: str, label: str, items: Sequence[Any]) -> OutlineNode:
    path: KeyPath = (*parent, key)
    children = tuple(
        OutlineNode(_item_label(index, item), (*path, index), NodeKind.ITEM, (), _where(item))
        for index, item in enumerate(items)
    )
    return OutlineNode(label, path, NodeKind.GROUP, children)


def _entry_detail(entry: Mapping[str, Any]) -> str:
    for key in ("type", "library"):
        if isinstance(entry.get(key), str):
            return str(entry[key])
    return _where(entry)


def _item_label(index: int, item: Any) -> str:
    kind = item.get("type") if isinstance(item, Mapping) else None
    name = item.get("name") if isinstance(item, Mapping) else None
    text = str(name or kind or "item")
    return f"{index + 1}. {text}"


def _where(item: Any) -> str:
    if not isinstance(item, Mapping):
        return ""
    for key in ("boundaries", "regions", "interfaces"):
        names = item.get(key)
        if isinstance(names, str):
            return names
        if isinstance(names, Sequence) and names:
            return ", ".join(str(name) for name in names)
    return ""
