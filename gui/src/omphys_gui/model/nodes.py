"""Add, rename and remove the materials, physics, conditions, sources and studies of a model.

What can be added comes from the model schema: the types a physics declares, where a condition
goes (``x-omphys-placement``) and the types of a study step. What the schema cannot tell, whether
a type has a place in the model's space or a physics can be solved in a kind of step, is asked of
the check of Omphys on a small model of its own (:class:`Catalog`), so no rule of a physics is
repeated here.

A new node has the keys it needs and the defaults of the schema, with their units. A value
without a default is left out: the check says that it is missing.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from omphys_gui.model.builder import refer, replace_names
from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.geometry import declared, flow, unused_name
from omphys_gui.model.schema import Schema, SchemaIndex, type_constant

MATERIALS: KeyPath = ("materials",)
PHYSICS: KeyPath = ("physics",)
STUDIES: KeyPath = ("studies",)

CONDITIONS = "boundary_conditions"
SOURCES = "sources"
STEPS = "steps"

RENAMED = (MATERIALS, PHYSICS, STUDIES)
"""The sections whose entries can have another name."""

NAMED = (
    "constraints",
    "materials",
    "physics",
    "couplings",
    "studies",
    "probes",
    "state_variables",
    "global_variables",
    "events",
)
"""The sections that hold entries by name: any of these can be removed."""

_LISTS: Mapping[str, tuple[str, ...]] = {"physics": (CONDITIONS, SOURCES), "studies": (STEPS,)}
_ALSO_NAMED: Mapping[KeyPath, tuple[KeyPath, ...]] = {
    PHYSICS: (("verification", "physics"),),
    STUDIES: (("co_simulation", "study"),),
}
"""Places that hold a name of these sections and that the schema does not mark as such."""

_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*")


@dataclass(frozen=True, slots=True)
class Offer:
    """A type of node that can be added.

    Parameters
    ----------
    name : str
        The type, as the model file writes it.
    description : str, optional
        What it is, in one line.
    needs : tuple of str, optional
        Parameters it must have that the form does not show by itself (those of a physics
        configured by the model): they are written empty.
    """

    name: str
    description: str = ""
    needs: tuple[str, ...] = ()


class Catalog:
    """What can be added to a model, by the installed modules.

    Parameters
    ----------
    index : SchemaIndex
        The complete model schema.
    """

    def __init__(self, index: SchemaIndex) -> None:
        self._index = index
        self._answers: dict[str, Any] = {}
        geometry = index.child(index.root, {}, "geometry")
        space = index.child(geometry, {}, "space")
        self._spaces: tuple[str, ...] = tuple(map(str, space.get("enum", ())))

    # ------------------------------------------------------------------ public
    def physics(self, data: Any) -> tuple[Offer, ...]:
        """Return the physics of the installed modules that fit the model's space."""
        rule = self._index.at({"physics": {"x": {}}}, (*PHYSICS, "x", "type"))
        space = _space(data)
        return tuple(
            Offer(str(name))
            for name in rule.get("enum", ())
            if self._fits(space, self._setup(str(name)))
        )

    def items(self, data: Any, physics: str, block: str) -> tuple[Offer, ...]:
        """Return the conditions or sources that a physics of the model can take.

        Parameters
        ----------
        data : Any
            The model.
        physics : str
            The name of the physics in the model.
        block : str
            :data:`CONDITIONS` or :data:`SOURCES`.
        """
        entry = _entry(data, PHYSICS, physics)
        kind = entry.get("type")
        if not isinstance(kind, str):
            return ()
        interfaces = bool(_part(_part(data, "geometry"), "interfaces"))
        found = self._variants(kind, block)
        if not found:
            return self._configured(data, entry, block, interfaces=interfaces)
        space = _space(data)
        return tuple(
            Offer(name, _line(schema))
            for name, schema in found.items()
            if (interfaces or schema.get("x-omphys-placement") != "interface")
            and self._fits(space, {**self._setup(kind), block: [self._sample(schema)]})
        )

    def steps(self, data: Any) -> tuple[Offer, ...]:
        """Return the types of step that at least one physics of the model can be solved in."""
        entries = _names(data, PHYSICS)
        return tuple(
            Offer(name, _line(schema))
            for name, schema in self._step_schemas().items()
            if not entries or self.solves(data, name)
        )

    def solves(self, data: Any, step: str) -> tuple[str, ...]:
        """Return the physics of the model that a type of step solves."""
        schema = self._step_schemas().get(step, {})
        return tuple(
            name
            for name in _names(data, PHYSICS)
            if self._steps_with(data, _entry(data, PHYSICS, name), self._sample(schema))
        )

    def new_item(self, kind: str, block: str, offer: Offer) -> CommentedMap:
        """Return a new condition or source: its type, its place and the defaults."""
        schema = self._variants(kind, block).get(offer.name, {})
        item = CommentedMap({"type": offer.name})
        if block == CONDITIONS:
            item["boundaries"] = flow([])
        for key, rule in schema.get("properties", {}).items():
            if rule.get("default") is not None:
                item[key] = rule["default"]
        for key in offer.needs:
            item[key] = None
        return item

    # ------------------------------------------------------------------ schema
    def _variants(self, kind: str, block: str) -> dict[str, Schema]:
        model = {"physics": {"x": {"type": kind}}}
        schema, _ = self._index.raw_at(model, (*PHYSICS, "x", block, 0))
        return self._index.variants(schema)

    def _step_schemas(self) -> dict[str, Schema]:
        schema, _ = self._index.raw_at({}, (*STUDIES, "x", STEPS, 0))
        return self._index.variants(schema)

    def _setup(self, kind: str) -> dict[str, Any]:
        """Return a physics of a type with the parameters it cannot be without."""
        path = (*PHYSICS, "x", "parameters")
        schema = self._index.at({"physics": {"x": {"type": kind}}}, path)
        parameters = self._sample(schema)
        return {"type": kind, "parameters": parameters} if parameters else {"type": kind}

    def _sample(self, schema: Schema) -> dict[str, Any]:
        """Return a value with the required keys filled, for a model that is only checked."""
        kind = type_constant(schema)
        sample: dict[str, Any] = {} if kind is None else {"type": kind}
        for key in schema.get("required", ()):
            if key not in sample:
                sample[key] = self._value(schema.get("properties", {}).get(key, {}))
        return sample

    def _value(self, rule: Mapping[str, Any]) -> Any:
        rule = self._index.deref(rule)
        if rule.get("default") is not None:
            return rule["default"]
        picks = rule.get("x-omphys-picks")
        if picks:
            return {"interfaces": "i", "boundaries": "c", "regions": "a"}.get(picks[0], "x")
        if "properties" in rule:
            return self._sample(rule)
        if "x-omphys-unit" in rule:
            return f"0.5 {rule['x-omphys-unit']}".strip()
        return "n" if rule.get("x-omphys-kind") == "identifier" else "1 s"

    # ------------------------------------------------------------------ the check
    def _fits(self, space: str, physics: Mapping[str, Any]) -> bool:
        """Whether the check finds in this space only what it finds in every space.

        What the sample lacks (a material, a closed enclosure) is missing in all of them.
        """
        if space not in self._spaces:
            return True
        found = {}
        for each in self._spaces:
            report = self._check(_sample_model(each, physics, [{"type": "stationary"}]))
            found[each] = {p.message for p in report.problems if p.location[:1] == PHYSICS}
        common = set.intersection(*found.values())
        fitting = [each for each in self._spaces if found[each] <= common]
        return space in fitting or not fitting

    def _steps_with(self, data: Any, entry: Mapping[str, Any], step: Mapping[str, Any]) -> bool:
        """Whether a physics can be solved in a step, after a stationary one."""
        kept = ("equation", "options", "dynamics")
        physics = self._setup(str(entry.get("type")))
        physics.update({key: entry[key] for key in kept if key in entry})
        model = _sample_model(_space(data) or "3d", physics, [{"type": "stationary"}, step])
        model["parameters"] = _part(data, "parameters")
        problems = self._check(model).problems
        return not any(p.location == (*STUDIES, "s", STEPS, 1) for p in problems)

    def _configured(
        self, data: Any, entry: Mapping[str, Any], block: str, *, interfaces: bool
    ) -> tuple[Offer, ...]:
        """Return the types of a physics that the model configures: they follow its equation."""
        kept = ("type", "equation", "options", "parameters")
        physics = {key: entry[key] for key in kept if key in entry}
        model = _sample_model(_space(data), physics, [{"type": "stationary"}])
        geometry = _part(data, "geometry")
        model["geometry"] = {k: v for k, v in geometry.items() if k != "source"}
        model["parameters"] = _part(data, "parameters")
        checked = self._check(model).model
        if checked is None:
            return ()
        interface = checked.physics[0].interface
        types = (
            interface.boundary_condition_types if block == CONDITIONS else interface.source_types
        )
        return tuple(
            Offer(
                str(each.name),
                _first_line(each.description),
                tuple(str(p.name) for p in each.parameters if p.required),
            )
            for each in types
            if interfaces or block == SOURCES or each.placement.value != "interface"
        )

    def _check(self, model: Mapping[str, Any]) -> Any:
        """Check a model with Omphys, each only once."""
        from omphys.interfaces.api import validate_text

        text = json.dumps(model, default=str)
        if text not in self._answers:
            self._answers[text] = validate_text(text, origin="<catalog>")
        return self._answers[text]


def _sample_model(
    space: str, physics: Mapping[str, Any], steps: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "name": "sample",
        "geometry": {
            "space": space,
            "regions": ["a", "b"],
            "boundaries": ["c"],
            "interfaces": {"i": {"between": ["a", "b"]}},
        },
        "physics": {"x": dict(physics)},
        "studies": {"s": {"steps": list(steps)}},
    }


# ---------------------------------------------------------------------- adding
def add_material(document: ModelDocument, library: str = "") -> KeyPath:
    """Add a material: one of the library by its id, or one with properties to fill in.

    It goes to the region that has no material, when there is only one.
    """
    used = {
        region
        for name in _names(document.data, MATERIALS)
        for region in _listed(_entry(document.data, MATERIALS, name).get("regions"))
    }
    free = [region for region in declared(document, "regions") if region not in used]
    entry = CommentedMap({"library": library} if library else {})
    entry["regions"] = free[0] if len(free) == 1 else flow([])
    if not library:
        entry["properties"] = CommentedMap()
    return _add(document, MATERIALS, library.rsplit("/", 1)[-1] or "material", entry)


def add_physics(document: ModelDocument, kind: str) -> KeyPath:
    """Add a physics, named after its type, on every region."""
    return _add(document, PHYSICS, kind, CommentedMap({"type": kind}))


def add_item(
    document: ModelDocument, catalog: Catalog, physics: str, block: str, offer: Offer
) -> KeyPath:
    """Add a boundary condition or a source to a physics.

    Raises
    ------
    DocumentError
        If the model has no such physics.
    """
    kind = _entry(document.data, PHYSICS, physics).get("type")
    if not isinstance(kind, str):
        raise DocumentError(f"the model has no physics {physics} with a type")
    item = catalog.new_item(kind, block, offer)
    return _append(document, (*PHYSICS, physics, block), item)


def add_study(document: ModelDocument, catalog: Catalog, step: str) -> KeyPath:
    """Add a study with one step of a type; return the place of the step."""
    study = CommentedMap({STEPS: CommentedSeq([_new_step(document, catalog, step)])})
    return (*_add(document, STUDIES, "study", study), STEPS, 0)


def add_step(document: ModelDocument, catalog: Catalog, study: str, step: str) -> KeyPath:
    """Add a step at the end of a study."""
    if study not in _names(document.data, STUDIES):
        raise DocumentError(f"the model has no study {study}")
    return _append(document, (*STUDIES, study, STEPS), _new_step(document, catalog, step))


def _new_step(document: ModelDocument, catalog: Catalog, step: str) -> CommentedMap:
    """Return a new step, of the physics that can be solved in it when others cannot."""
    new = CommentedMap({"type": step})
    solved = catalog.solves(document.data, step)
    if solved and len(solved) < len(_names(document.data, PHYSICS)):
        new["physics"] = solved[0] if len(solved) == 1 else flow(list(solved))
    return new


def _add(document: ModelDocument, section: KeyPath, base: str, entry: CommentedMap) -> KeyPath:
    entries = document.value(section)
    name = unused_name(_names(document.data, section), base)
    if entries:
        document.set_value((*section, name), entry)
    else:
        document.set_value(section, CommentedMap({name: entry}))
    return (*section, name)


def _append(document: ModelDocument, block: KeyPath, item: CommentedMap) -> KeyPath:
    items = document.value(block)
    if items:
        place = len(items)
        document.set_value((*block, place), item)
        return (*block, place)
    document.set_value(block, CommentedSeq([item]))
    return (*block, 0)


# ---------------------------------------------------------------------- renaming, removing
def can_rename(path: KeyPath) -> bool:
    """Whether a node is a material, a physics or a study."""
    return path[:-1] in RENAMED


def can_remove(path: KeyPath) -> bool:
    """Whether a node is an entry of a section of names, or a condition, source or step."""
    if len(path) == 2:
        return path[0] in NAMED
    return len(path) == 4 and path[2] in _LISTS.get(str(path[0]), ())


def rename(document: ModelDocument, index: SchemaIndex, path: KeyPath, name: str) -> KeyPath:
    """Rename a material, a physics or a study, and what in the model names it.

    Raises
    ------
    DocumentError
        If the name is taken or is not one the model file takes.
    """
    name, old, section = name.strip(), str(path[-1]), path[:-1]
    if name == old:
        return path
    if not _NAME.fullmatch(name):
        raise DocumentError(
            f"a name has letters, digits, _, - and ., and starts with a letter: {name!r}"
        )
    if name in _names(document.data, section):
        raise DocumentError(f"the name {name} is taken")
    document.rename(path, name)
    if section == PHYSICS:
        refer(document, index, "physics", old, name)
    for place in _ALSO_NAMED.get(section, ()):
        if document.value(place) is not None:
            replace_names(document, place, lambda text: name if text == old else text)
    return (*section, name)


def remove(document: ModelDocument, path: KeyPath) -> KeyPath:
    """Remove a node; return the one above it.

    What names it (a step, a coupling) stays: the check says where.
    """
    document.cut(path)
    return path[:-1]


# ---------------------------------------------------------------------- reading
def owner(data: Any, section: KeyPath, selected: KeyPath) -> str:
    """Return the physics or study a new item goes to: the selected one, or the only one."""
    names = _names(data, section)
    if selected[:1] == section and len(selected) > 1:
        return str(selected[1]) if selected[1] in names else ""
    return names[0] if len(names) == 1 else ""


def _part(value: Any, key: str) -> Mapping[str, Any]:
    part = value.get(key) if isinstance(value, Mapping) else None
    return part if isinstance(part, Mapping) else {}


def _names(data: Any, section: KeyPath) -> tuple[str, ...]:
    return tuple(str(name) for name in _part(data, str(section[0])))


def _entry(data: Any, section: KeyPath, name: str) -> Mapping[str, Any]:
    return _part(_part(data, str(section[0])), name)


def _space(data: Any) -> str:
    return str(_part(data, "geometry").get("space", ""))


def _listed(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        return (value,)
    return tuple(map(str, value)) if isinstance(value, Sequence) else ()


def _line(schema: Mapping[str, Any]) -> str:
    return _first_line(schema.get("description", ""))


def _first_line(text: Any) -> str:
    return " ".join(str(text).split("\n\n", 1)[0].split())
