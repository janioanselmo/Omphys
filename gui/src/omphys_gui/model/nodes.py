"""Add, rename, move and remove what a model is made of: materials, physics, studies, probes...

What can be added comes from the model schema: the types a physics declares, where a condition
goes (``x-omphys-placement``), the types of a study step and the entries of the other sections.
The blocks of fixed keys (``output``, ``verification``, ``co_simulation``) are added by parts:
the block itself, one of its keys or an entry of a map inside it.
What the schema cannot tell, whether a type has a place in the model's space, a physics can be
solved in a kind of step or have a role of a coupling, is asked of the check of Omphys on a small
model of its own (:class:`Catalog`), so no rule of a physics or a coupling is repeated here.

A new node has the keys it needs and the defaults of the schema, with their units. A value
without a default is left out: the check says that it is missing.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import reduce
from itertools import islice, permutations
from typing import Any

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from omphys_gui.model import views
from omphys_gui.model.builder import refer, replace_names
from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.geometry import declared, flow, unused_name
from omphys_gui.model.language import later, tr
from omphys_gui.model.names import SECTIONS as READ_BY_NAME
from omphys_gui.model.names import rename as rename_read
from omphys_gui.model.outline import BLOCK_GROUPS, entry_label
from omphys_gui.model.schema import Schema, SchemaIndex, type_constant
from omphys_gui.model.sweep_edit import declare
from omphys_gui.model.symbols import symbol_of
from omphys_gui.model.titles import AREAS, SYNONYMS, TITLE, TITLES, choice_text

MATERIALS: KeyPath = ("materials",)
PHYSICS: KeyPath = ("physics",)
STUDIES: KeyPath = ("studies",)

CONDITIONS = "boundary_conditions"
SOURCES = "sources"
STEPS = "steps"
PROBES = "probes"

ENTRIES = ("couplings", "constraints", "probes", "state_variables", "global_variables", "events")
"""The sections whose entries are added by :func:`add_entry`, as the schema describes them."""

_ONE = {"event": later("Event")}
"""An entry whose name is in no other text of the window, for the translations to have it."""

PARAMETERS = "parameters"

OUTPUT = "output"
VERIFICATION = "verification"
CO_SIMULATION = "co_simulation"

BLOCKS = (OUTPUT, VERIFICATION, CO_SIMULATION)
"""The optional sections of fixed keys, whose parts are added by :func:`add_part`."""

INTEGRALS: tuple[KeyPath, ...] = tuple((OUTPUT, key) for key in BLOCK_GROUPS[OUTPUT])
INTERFACES: KeyPath = (CO_SIMULATION, *BLOCK_GROUPS[CO_SIMULATION])

SHARED_STEP = "transient"
"""The type of step that a co-simulation shares with the other program (ADR 0053)."""

MOST_BINDINGS = 200
"""How many ways to give the physics of a model to the roles of a coupling are checked."""

RENAMED = (
    *(MATERIALS, PHYSICS, STUDIES, ("couplings",), ("constraints",), ("events",)),
    *(*INTEGRALS, INTERFACES, (views.VIEWS,)),
    *((section,) for section in READ_BY_NAME),
)
"""The sections whose entries can have another name: nothing in a model names a coupling, a
constraint, an event, an integral or an interface of a co-simulation, and
:mod:`~omphys_gui.model.names` follows what expressions read."""

NAMED = (
    "parameters",
    "constraints",
    "materials",
    "physics",
    "couplings",
    "studies",
    "probes",
    "state_variables",
    "global_variables",
    "events",
    views.VIEWS,
)
"""The sections that hold entries by name: any of these can be removed."""

_LISTS: Mapping[str, tuple[str, ...]] = {"physics": (CONDITIONS, SOURCES), "studies": (STEPS,)}
_ALSO_NAMED: Mapping[KeyPath, tuple[KeyPath, ...]] = {
    PHYSICS: (("verification", "physics"),),
    STUDIES: (("co_simulation", "study"),),
}
"""Places that hold a name of these sections and that the schema does not mark as such."""

_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*")
_ASKED = re.compile(r"needs '(\w+)'")
"""How the check names a key that a type of co-simulation cannot be without: used only for a type
that does not declare its keys, which the schema then lacks. A key not found so is only not
offered; the check still asks for it."""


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
        Keys it must have that the schema does not ask for (the parameters of a physics
        configured by the model, or the one chosen of several): they are written empty.
    place : KeyPath, optional
        The map that gets it, for a key of a co-simulation that exists.
    written : bool, optional
        Whether ``name`` is a word of the model file, not only what this is called here.
    label : str, optional
        The title its module gives it.
    synonyms : tuple of str, optional
        Other words of its module that find it.
    placement : str, optional
        For a condition: ``outer``, ``interface`` or ``any``, where it may be.
    symbol : str, optional
        For a condition: the symbol that a drawing shows (:mod:`~omphys_gui.model.symbols`).
    """

    name: str
    description: str = ""
    needs: tuple[str, ...] = ()
    place: KeyPath = ()
    written: bool = True
    label: str = ""
    synonyms: tuple[str, ...] = ()
    placement: str = ""
    symbol: str = ""

    @property
    def title(self) -> str:
        """What the menus call it."""
        return self.label or choice_text(self.name)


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
    def entry_label(self, data: Any, path: KeyPath) -> str:
        """Return what to call an entry of a section, as the tree does."""
        title = self._index.type_title(data, path)
        return entry_label(str(path[-1]), _entry(data, path[:-1], str(path[-1])), title)

    def physics(self, data: Any) -> tuple[Offer, ...]:
        """Return the physics of the installed modules that fit the model's space."""
        space = _space(data)
        return tuple(o for o in self._all_physics() if self._fits(space, self._setup(o.name)))

    def _all_physics(self) -> tuple[Offer, ...]:
        rule = self._index.at({"physics": {"x": {}}}, (*PHYSICS, "x", "type"))
        titles, plain = rule.get(TITLES, {}), self._about_physics("")
        found = []
        for name in map(str, rule.get("enum", ())):
            about = self._about_physics(name)
            text, words = about if about != plain else "", _words(rule, name)
            found.append(Offer(name, text, label=titles.get(name, ""), synonyms=words))
        return tuple(found)

    def _about_physics(self, kind: str) -> str:
        return _line(self._index.at({"physics": {"x": {"type": kind}}}, (*PHYSICS, "x")))

    def areas(self) -> dict[str, str]:
        """Return the area of science of each type of physics that says it."""
        rule = self._index.at({"physics": {"x": {}}}, (*PHYSICS, "x", "type"))
        return dict(rule.get(AREAS, {}))

    @staticmethod
    def type_of(data: Any, physics: str) -> str:
        """Return the type of a physics of the model."""
        return str(_entry(data, PHYSICS, physics).get("type", ""))

    def items_of(self, kind: str, block: str) -> tuple[Offer, ...]:
        """Return the conditions or sources that a type of physics declares, for any model."""
        return tuple(
            Offer(name, _line(schema), label=_label(schema), synonyms=_words(schema))
            for name, schema in self._variants(kind, block).items()
        )

    def refused(self, data: Any, block: str, physics: str = "") -> tuple[tuple[Offer, str], ...]:
        """Return what the menus do not offer for a model as it is, each with the reason.

        Parameters
        ----------
        data : Any
            The model.
        block : str
            ``physics``, :data:`CONDITIONS`, :data:`SOURCES`, :data:`STEPS`, or a section of
            :data:`ENTRIES` or :data:`BLOCKS`.
        physics : str, optional
            The physics of the model that would get a condition or a source.
        """
        if block == PHYSICS[0]:
            return tuple(
                (offer, self._only_in(self._setup(offer.name)))
                for offer in _without(self._all_physics(), self.physics(data))
            )
        if block in (CONDITIONS, SOURCES):
            return self._refused_items(data, physics, block)
        if block == STEPS:
            every = tuple(
                Offer(name, _line(schema), label=_label(schema), synonyms=_words(schema))
                for name, schema in self._step_schemas().items()
            )
            why = tr("solves no physics of the model as it is")
            return tuple((offer, why) for offer in _without(every, self.steps(data)))
        if block in ENTRIES:
            return self._refused_entries(data, block)
        return self._refused_parts(data, block)

    def _refused_items(self, data: Any, physics: str, block: str) -> tuple[tuple[Offer, str], ...]:
        kind = self.type_of(data, physics)
        interfaces = bool(_part(_part(data, "geometry"), "interfaces"))
        schemas = self._variants(kind, block)
        found = []
        for offer in _without(self.items_of(kind, block), self.items(data, physics, block)):
            schema = schemas[offer.name]
            if schema.get("x-omphys-placement") == "interface" and not interfaces:
                why = tr("needs an interface between two regions, in Geometry")
            else:
                why = self._only_in({**self._setup(kind), block: [self._sample(schema)]})
            found.append((offer, why))
        return tuple(found)

    def _refused_entries(self, data: Any, section: str) -> tuple[tuple[Offer, str], ...]:
        kind = self._entry_schema(section).get("properties", {}).get("type", {})
        titles = kind.get(TITLES, {})
        schemas = {
            name: self._entry_schema(section, name) for name in map(str, kind.get("enum", ()))
        }
        every = tuple(
            Offer(name, _line(schema), label=titles.get(name, ""), synonyms=_words(kind, name))
            for name, schema in schemas.items()
        )
        return tuple(
            (offer, self._lacking(data, schemas[offer.name]))
            for offer in _without(every, self.entries(data, section))
        )

    def _lacking(self, data: Any, schema: Schema) -> str:
        """Say which physics the model lacks for the roles of a coupling."""
        roles = self._roles(schema)
        present = {self.type_of(data, name) for name in _names(data, PHYSICS)}
        titles = {offer.name: offer.title for offer in self._all_physics()}
        needed = []
        for role in schema.get("properties", {}).get("physics", {}).get("required", ()):
            rule = roles.get(role, {})
            several = rule.get("additionalProperties")
            types = (several if isinstance(several, Mapping) else rule).get(
                "x-omphys-physics-types", ()
            )
            if types and not present & set(types):
                needed.append(_any_of([titles.get(each, choice_text(each)) for each in types]))
        if needed:
            every = reduce(lambda a, b: tr("{0} and {1}").format(a, b), dict.fromkeys(needed))
            return tr("needs {0} in the model").format(every)
        parts = ", ".join(_label(rule) or choice_text(role) for role, rule in roles.items())
        return tr("needs physics that go together for its parts: {0}").format(parts)

    def _refused_parts(self, data: Any, block: str) -> tuple[tuple[Offer, str], ...]:
        there = tr("it is already in the model")
        if block == CO_SIMULATION:
            if _written_in(data, CO_SIMULATION):
                return ()
            rule = self._shared_schema("").get("properties", {}).get("type", {})
            titles = rule.get(TITLES, {})
            every = tuple(
                Offer(kind, self._about(kind), label=titles.get(kind, ""))
                for kind in map(str, rule.get("enum", ()))
            )
            why = tr("needs a physics that it can take, solved in a transient step")
            return tuple((offer, why) for offer in _without(every, self.parts(data, block)))
        schema = self._index.at({block: {}}, (block,))
        if block == VERIFICATION:
            why = there if _written_in(data, block) else tr("needs a physics in the model")
            new = self.parts(data, block)
            return (
                ()
                if new
                else (
                    (Offer(block, _line(schema), label=tr("Compare with an expected value")), why),
                )
            )
        every = tuple(
            Offer(key, _sentence(schema, key), label=_label(rule))
            for key, rule in schema.get("properties", {}).items()
        )
        return tuple((offer, there) for offer in _without(every, self.parts(data, block)))

    def _only_in(self, physics: Mapping[str, Any]) -> str:
        """Say in which spaces the check accepts a physics, or a condition in it."""
        spaces = self._fitting(physics)
        return tr("only in {0}").format(_any_of([tr(choice_text(space)) for space in spaces]))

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
            Offer(
                name,
                _line(schema),
                label=_label(schema),
                synonyms=_words(schema),
                placement=str(schema.get("x-omphys-placement", "")),
                symbol=symbol_of(schema) if block == CONDITIONS else "",
            )
            for name, schema in found.items()
            if (interfaces or schema.get("x-omphys-placement") != "interface")
            and self._fits(space, {**self._setup(kind), block: [self._sample(schema)]})
        )

    def steps(self, data: Any) -> tuple[Offer, ...]:
        """Return the types of step that at least one physics of the model can be solved in."""
        entries = _names(data, PHYSICS)
        return tuple(
            Offer(name, _line(schema), label=_label(schema), synonyms=_words(schema))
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

    def entries(self, data: Any, section: str) -> tuple[Offer, ...]:
        """Return what a section of :data:`ENTRIES` can take.

        They are the types it has; for a coupling, those whose roles the physics of the model
        can have. Where the entries have no type but need one of some keys (a probe is a point
        or a line), there is an offer for each key.
        """
        schema = self._entry_schema(section)
        kind = schema.get("properties", {}).get("type", {})
        types = [
            str(name) for name in kind.get("enum", [kind["const"]] if "const" in kind else ())
        ]
        if types:
            found = [(name, self._entry_schema(section, name)) for name in types]
            titles = schema["properties"]["type"].get(TITLES, {})
            return tuple(
                Offer(
                    name,
                    _line(each),
                    label=titles.get(name) or _label(each) or _label(each["properties"]["type"]),
                    synonyms=_words(kind, name),
                )
                for name, each in found
                if not self._roles(each) or self._bindings(data, section, each)
            )
        sample = self._sample(schema)
        plain = (_named(section, schema),)
        if self._complete(data, section, sample):
            return plain
        chosen = tuple(
            Offer(key, _line(rule), (key,), label=_label(rule))
            for key, rule in schema.get("properties", {}).items()
            if key not in sample
            and rule.get("default") is None
            and self._complete(data, section, {**sample, key: self._value(rule)})
        )
        return chosen or plain

    def new_entry(self, data: Any, section: str, offer: Offer) -> CommentedMap:
        """Return a new entry of a section: the defaults, and the physics where only one fits."""
        schema = self._entry_schema(section, offer.name)
        rules = schema.get("properties", {})
        typed = "type" in rules
        entry = CommentedMap({"type": offer.name} if typed else {})
        required = schema.get("required", ())
        for key, rule in rules.items():
            if key == "type":
                continue
            if self._roles(schema) and key == "physics":
                entry[key] = self._bound(data, section, schema)
            elif key in required and rule.get("x-omphys-picks") == ["physics"]:
                names = _names(data, PHYSICS)
                if len(names) == 1:
                    entry[key] = names[0]
            elif key in required and rule.get("x-omphys-picks"):
                entry[key] = flow([])
            elif key in offer.needs:
                entry[key] = self._empty(rule)
            elif rule.get("default") is not None:
                entry[key] = rule["default"]
        for key in self._refused(data, section, schema, entry, offer):
            del entry[key]
        return entry

    # ------------------------------------------------------------------ blocks of fixed keys
    def parts(self, data: Any, block: str) -> tuple[Offer, ...]:
        """Return what a block of :data:`BLOCKS` can take in the model as it is.

        For ``output``, the keys it does not have and an entry of its map of integrals; for
        ``verification``, the block, once; for ``co_simulation``, the types of the installed
        modules that the model can have or, once it has one, an interface and the keys of its
        type that are not there.
        """
        if block == CO_SIMULATION:
            return self._co_simulation_parts(data)
        schema = self._index.at({block: {}}, (block,))
        if block == VERIFICATION:
            needs = tuple(schema.get("required", ()))
            new = _part(data, "physics") and not _written_in(data, block)
            return (
                (Offer(block, _line(schema), needs, label=tr("Compare with an expected value")),)
                if new
                else ()
            )
        present = _part(data, block)
        return tuple(
            Offer(
                key,
                _sentence(schema, key),
                () if key in BLOCK_GROUPS[block] else (key,),
                label=_label(rule),
            )
            for key, rule in schema.get("properties", {}).items()
            if key in BLOCK_GROUPS[block] or key not in present
        )

    def new_part(self, block: str, key: str) -> Any:
        """Return the value of a key added to a block: a flag turned on, or empty."""
        rule = self._index.at({block: {}}, (block, key))
        return True if rule.get("type") == "boolean" else None

    def new_map(self, place: KeyPath, needs: Sequence[str] = ()) -> CommentedMap:
        """Return a new block, or an entry of a map in one: what it needs, empty, and defaults."""
        schema = self._index.at({}, place)
        entry = CommentedMap()
        for key, rule in schema.get("properties", {}).items():
            if key in schema.get("required", ()) or key in needs:
                entry[key] = flow([]) if _picks_several(rule) else None
            elif rule.get("default") is not None:
                entry[key] = rule["default"]
        entry.update({key: None for key in needs if key not in entry})
        return entry

    def new_interface(self, kind: str) -> CommentedMap:
        """Return a new interface of a type of co-simulation, with what it needs, empty."""
        rules = self._shared_schema(kind, "n").get("properties", {})
        needs = ("physics", *self.shared_needs(kind)[1])
        return CommentedMap(
            (key, flow([]) if _picks_several(rules.get(key, {})) else None) for key in needs
        )

    def shared_steps(self, data: Any, physics: str = "") -> tuple[tuple[str, int], ...]:
        """Return the steps (study, number from 1) that a co-simulation can share.

        Parameters
        ----------
        data : Any
            The model.
        physics : str, optional
            Only the steps that solve this physics.
        """
        found = []
        for study in _names(data, STUDIES):
            steps = _entry(data, STUDIES, study).get(STEPS)
            for number, step in enumerate(steps if isinstance(steps, Sequence) else (), 1):
                if not isinstance(step, Mapping) or step.get("type") != SHARED_STEP:
                    continue
                solved = tuple(_listed(step.get("physics")))
                if not physics or not solved or physics in solved:
                    found.append((study, number))
        return tuple(found)

    def shared_physics(self, data: Any, kind: str) -> tuple[str, ...]:
        """Return the physics of the model that a type of co-simulation can take."""
        usual = self._usual_problems(kind)
        sweep = {"sweep": data["sweep"]} if _written_in(data, "sweep") else {}
        found = []
        for name in _names(data, PHYSICS):
            if not self.shared_steps(data, name):
                continue
            model = self._entry_model(data, CO_SIMULATION, {}) | sweep
            sample = self._shared_sample(kind, name)[0]
            if self._shared_problems(model, sample) <= usual:
                found.append(name)
        return tuple(found)

    def shared_needs(self, kind: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Return what a type of co-simulation asks for: keys of the block, and of an interface.

        The place of an interface, boundaries or regions, is among the latter.
        """
        if not self._declares(kind):
            _, block, interface = self._shared_sample(kind, "x")
            return block, interface
        rules = self._shared_schema(kind, "n").get("properties", {})
        side = next(key for key, rule in rules.items() if _picks_several(rule))

        def required(*interface: str) -> tuple[str, ...]:
            needed = self._shared_schema(kind, *interface).get("required", ())
            return tuple(key for key in self._own_keys(kind, *interface) if key in needed)

        return required(), (side, *required("n"))

    def _shared_schema(self, kind: str, *interface: str) -> Schema:
        """Return the schema of a co-simulation of a type, or of one of its interfaces."""
        path = (*INTERFACES, *interface) if interface else (CO_SIMULATION,)
        return self._index.at({CO_SIMULATION: {"type": kind}}, path)

    def _declares(self, kind: str) -> bool:
        """Whether a type declares its keys, so that the schema has them all."""
        return self._shared_schema(kind).get("additionalProperties") is False

    def _own_keys(self, kind: str, *interface: str) -> dict[str, Schema]:
        """Return the keys that only this type has, in the block or in an interface."""
        common = self._shared_schema("", *interface).get("properties", {})
        rules = self._shared_schema(kind, *interface).get("properties", {})
        return {key: rule for key, rule in rules.items() if key not in common}

    def _co_simulation_parts(self, data: Any) -> tuple[Offer, ...]:
        if not _written_in(data, CO_SIMULATION):
            rule = self._shared_schema("").get("properties", {}).get("type", {})
            kinds, titles = rule.get("enum", ()), rule.get(TITLES, {})
            return tuple(
                Offer(kind, self._about(kind), (*block, *interface), label=titles.get(kind, ""))
                for kind in map(str, kinds)
                if self.shared_physics(data, kind)
                for block, interface in (self.shared_needs(kind),)
            )
        schema = self._index.at({}, (*INTERFACES, "n"))
        kind = str(_part(data, CO_SIMULATION).get("type"))
        needs = ("physics", *self.shared_needs(kind)[1])
        offers = [_named(str(INTERFACES[-1]), schema, needs)]
        if not self._declares(kind):
            for problem in self._check(data, keep=False).problems:
                offers.extend(
                    Offer(key, problem.message, (key,), place)
                    for place, key in self._asked(data, problem)
                )
            return tuple(offers)
        for place in ((CO_SIMULATION,), *((*INTERFACES, n) for n in _names(data, INTERFACES))):
            offers.extend(
                Offer(key, _line(rule), (key,), place, label=_label(rule))
                for key, rule in self._own_keys(kind, *map(str, place[2:])).items()
                if key not in _section(data, place)
            )
        return tuple(offers)

    def _about(self, kind: str) -> str:
        """Return what a type declares about itself."""
        text = _line(self._shared_schema(kind))
        return "" if text == _line(self._shared_schema("")) else text

    @staticmethod
    def _asked(data: Any, problem: Any) -> list[tuple[KeyPath, str]]:
        """Return the key that a problem of the co-simulation asks for, and the map it goes in."""
        place = tuple(problem.location)
        if place[:1] != (CO_SIMULATION,):
            return []
        holder = data
        for part in place:
            holder = _part(holder, str(part))
        return [(place, key) for key in _ASKED.findall(problem.message) if key not in holder]

    def _shared_sample(
        self, kind: str, physics: str
    ) -> tuple[dict[str, Any], tuple[str, ...], tuple[str, ...]]:
        """Return a co-simulation as complete as can be, with its needs.

        They come from the schema or, for a type that declares nothing, from what the check says.
        """
        if self._declares(kind):
            of_block, of_interface = self.shared_needs(kind)
            own, inner = self._shared_schema(kind), self._shared_schema(kind, "n")
            exchange = {key: self._value(inner["properties"][key]) for key in of_interface}
            read = {"n": {"name": "n", "unit": "1"}}
            shared = {
                "type": kind,
                "study": "s",
                "step": 1,
                **{key: self._value(own["properties"][key]) for key in of_block},
                "interfaces": {"n": {"physics": physics, "read": read, **exchange}},
            }
            return shared, of_block, of_interface
        rules = self._index.at({}, (*INTERFACES, "n")).get("properties", {})
        sides = [key for key, rule in rules.items() if _picks_several(rule)]
        block: dict[str, Any] = {}
        needs: dict[KeyPath, list[str]] = {}
        reference = self._reference_models()[0]
        for side in sides:
            entry = {
                "physics": "x",
                side: self._value(rules[side]),
                "read": {"n": {"name": "n", "unit": "1"}},
            }
            block = {"type": kind, "study": "s", "step": 1, "interfaces": {"n": entry}}
            needs = {(CO_SIMULATION,): [], (*INTERFACES, "n"): [side]}
            asked = True
            while asked:
                model = {**reference, CO_SIMULATION: block}
                problems = self._check(model).problems
                asked = False
                for place, key in (a for p in problems for a in self._asked(model, p)):
                    if place in needs and key not in needs[place]:
                        (block if len(place) == 1 else entry)[key] = "x"
                        needs[place].append(key)
                        asked = True
            if not any(p.location == (*INTERFACES, "n", side) for p in problems):
                break  # else it is another side that this type exchanges through
        block["interfaces"]["n"]["physics"] = physics
        return block, tuple(needs[(CO_SIMULATION,)]), tuple(needs[(*INTERFACES, "n")])

    def _shared_problems(self, model: Mapping[str, Any], block: Mapping[str, Any]) -> set[Any]:
        """Return the places of the problems of a co-simulation in a small model."""
        shared = {**model, CO_SIMULATION: block}
        shared["studies"] = {"s": {"steps": [self._sample(self._step_schemas()[SHARED_STEP])]}}
        problems = self._check(shared).problems
        return {p.location for p in problems if p.location[:1] == (CO_SIMULATION,)}

    def _usual_problems(self, kind: str) -> set[Any]:
        """Return the problems that the sample of a type has with every physics: what it lacks."""
        block = self._shared_sample(kind, "x")[0]
        return set.intersection(
            *(self._shared_problems(model, block) for model in self._reference_models())
        )

    def _reference_models(self) -> list[dict[str, Any]]:
        """Return a small model in space of each installed physics."""
        rule = self._index.at({"physics": {"x": {}}}, (*PHYSICS, "x", "type"))
        step = self._sample(self._step_schemas()[SHARED_STEP])
        kinds = rule.get("enum") or ("",)  # no physics installed: a model that is only refused
        return [_sample_model("3d", self._setup(str(kind)), [step]) for kind in kinds]

    def _refused(
        self, data: Any, section: str, schema: Schema, entry: Mapping[str, Any], offer: Offer
    ) -> list[str]:
        """Return the defaults that do not go with the key chosen (a maximum has no scheme)."""
        rules = schema.get("properties", {})
        filled = {**self._sample(schema), **{k: v for k, v in entry.items() if v is not None}}
        names = _names(data, PHYSICS)
        if names and rules.get("physics", {}).get("x-omphys-picks") and "physics" not in entry:
            filled["physics"] = names[0]
        for key in offer.needs:
            value = self._value(rules[key])
            filled[key] = "1" if isinstance(value, str) else value
        problems = self._check(self._entry_model(data, section, filled)).problems
        places = [p.location for p in problems if p.location[:2] == (section, "n")]
        found = {place[2] for place in places if len(place) == 3}
        optional = set(entry) - set(schema.get("required", ())) - set(offer.needs)
        return [key for key in entry if key in optional and key in found]

    # ------------------------------------------------------------------ roles of a coupling
    @staticmethod
    def _roles(schema: Schema) -> dict[str, Schema]:
        """Return the roles that the physics of the model have in an entry, if it has any."""
        return dict(schema.get("properties", {}).get("physics", {}).get("properties", {}))

    def _bindings(self, data: Any, section: str, schema: Schema) -> list[dict[str, Any]]:
        """Return the ways to fill the required roles that the check accepts."""
        roles = self._roles(schema)
        required = [r for r in schema["properties"]["physics"].get("required", ()) if r in roles]
        kinds = {name: _entry(data, PHYSICS, name).get("type") for name in _names(data, PHYSICS)}

        def able(rule: Mapping[str, Any]) -> list[str]:
            types = rule.get("x-omphys-physics-types")
            return [name for name, kind in kinds.items() if types is None or kind in types]

        several = {
            role: able(rule)
            for role in required
            if isinstance(rule := roles[role].get("additionalProperties"), Mapping)
        }
        single = [role for role in required if role not in several]
        allowed = {role: able(roles[role]) for role in single}
        found = []
        for names in islice(permutations(kinds, len(single)), MOST_BINDINGS):
            binding: dict[str, Any] = dict(zip(single, names, strict=True))
            if any(name not in allowed[role] for role, name in binding.items()):
                continue
            for role, fitting in several.items():
                binding[role] = {name: name for name in fitting if name not in names}
            if all(binding.values()) and self._accepts(data, section, schema, binding):
                found.append(binding)
        return found

    def _accepts(
        self, data: Any, section: str, schema: Schema, binding: Mapping[str, Any]
    ) -> bool:
        place = (section, "n", "physics")
        model = self._entry_model(data, section, {**self._sample(schema), "physics": binding})
        return not any(p.location[:3] == place for p in self._check(model).problems)

    def _bound(self, data: Any, section: str, schema: Schema) -> CommentedMap:
        """Return the physics of each required role; a role that several could have is empty."""
        found = self._bindings(data, section, schema)
        bound = CommentedMap()
        for role in schema["properties"]["physics"].get("required", ()):
            values = [binding[role] for binding in found]
            same = values and all(value == values[0] for value in values)
            bound[role] = _written(values[0]) if same else None
        return bound

    # ------------------------------------------------------------------ schema
    def _entry_schema(self, section: str, kind: str = "") -> Schema:
        value = {"type": kind} if kind else {}
        return self._index.at({section: {"n": value}}, (section, "n"))

    def _empty(self, rule: Schema) -> Any:
        """Return the empty value of a key: a map or a list to fill in, or nothing."""
        shapes = [self._index.deref(each) for each in rule.get("anyOf", (rule,))]
        kinds = {each.get("type") for each in shapes}
        if "object" in kinds:
            return CommentedMap()
        return flow([]) if "array" in kinds else None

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
        shapes = [self._index.deref(each) for each in rule.get("anyOf", (rule,))]
        shape = next((each for each in shapes if each.get("type") != "null"), {})
        if "enum" in shape:
            return shape["enum"][0]
        if {each.get("type") for each in shapes} <= {"integer", "number", "null"}:
            return 1
        if shape.get("type") == "array":
            return ["1 s"]
        if "properties" in shape:
            return self._sample(shape)
        return "n" if rule.get("x-omphys-kind") == "identifier" else "1 s"

    # ------------------------------------------------------------------ the check
    def _complete(self, data: Any, section: str, entry: Mapping[str, Any]) -> bool:
        """Whether the check asks for no other key of an entry."""
        problems = self._check(self._entry_model(data, section, entry)).problems
        return not any(p.location == (section, "n") for p in problems)

    def _entry_model(self, data: Any, section: str, entry: Mapping[str, Any]) -> dict[str, Any]:
        """Return a small model with an entry of a section and the physics of the model."""
        kept = ("equation", "options", "dynamics")
        every = {}
        for name in _names(data, PHYSICS):
            of_model = _entry(data, PHYSICS, name)
            if isinstance(of_model.get("type"), str):
                every[name] = {
                    **self._setup(of_model["type"]),
                    **{key: of_model[key] for key in kept if key in of_model},
                }
        model = _sample_model(_space(data) or "3d", {}, [{"type": "stationary"}])
        if not every:
            rule = self._index.at({"physics": {"x": {}}}, (*PHYSICS, "x", "type"))
            every = {"x": self._setup(str(next(iter(rule.get("enum", ())), "")))}
        model["physics"] = every
        model["parameters"] = _part(data, "parameters")
        model[section] = {"n": dict(entry)}
        return model

    def _fits(self, space: str, physics: Mapping[str, Any]) -> bool:
        """Whether the check finds in this space only what it finds in every space.

        What the sample lacks (a material, a closed enclosure) is missing in all of them.
        """
        if space not in self._spaces:
            return True
        fitting = self._fitting(physics)
        return space in fitting or not fitting

    def _fitting(self, physics: Mapping[str, Any]) -> list[str]:
        """Return the spaces where the check finds only what it finds in all of them."""
        found = {}
        for each in self._spaces:
            report = self._check(_sample_model(each, physics, [{"type": "stationary"}]))
            found[each] = {p.message for p in report.problems if p.location[:1] == PHYSICS}
        common = set.intersection(*found.values())
        return [each for each in self._spaces if found[each] <= common]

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
                label=each.title,
                synonyms=each.synonyms,
                placement=each.placement.value if block == CONDITIONS else "",
            )
            for each in types
            if interfaces or block == SOURCES or each.placement.value != "interface"
        )

    def _check(self, model: Mapping[str, Any], *, keep: bool = True) -> Any:
        """Check a model with Omphys, each only once if its answer is kept."""
        from omphys.interfaces.api import validate_text

        text = json.dumps(model, default=str)
        if not keep:
            return validate_text(text, origin="<catalog>")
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


def give_material(document: ModelDocument, library: str, region: str) -> KeyPath:
    """Make a region of a material of the library, which other regions may be of already."""
    for name in _names(document.data, MATERIALS):
        entry = _entry(document.data, MATERIALS, name)
        if entry.get("library") == library:
            path: KeyPath = (*MATERIALS, name)
            document.set_value((*path, "regions"), flow([*_listed(entry.get("regions")), region]))
            return path
    entry = CommentedMap({"library": library, "regions": region})
    return _add(document, MATERIALS, library.rsplit("/", 1)[-1], entry)


def materials_by_region(data: Any) -> dict[str, str]:
    """Return the material of the model that each region is of, by its name there.

    Examples
    --------
    >>> materials_by_region({"materials": {"copper": {"regions": ["core", "wire"]}}})
    {'core': 'copper', 'wire': 'copper'}
    """
    found: dict[str, str] = {}
    for name in _names(data, MATERIALS):
        for region in _listed(_entry(data, MATERIALS, name).get("regions")):
            found.setdefault(str(region), name)
    return found


def move_region(
    document: ModelDocument, region: str, name: str = "", library: str = ""
) -> tuple[KeyPath, str]:
    """Make a region of another material, and no longer of the one that it was of.

    Parameters
    ----------
    document : ModelDocument
        The model.
    region : str
        The region.
    name : str, optional
        A material of the model.
    library : str, optional
        One of the library, where no ``name`` is given: the one of the model that is made of it,
        or a new one. Without either, a new one with properties to fill in.

    Returns
    -------
    tuple of KeyPath and str
        The place of its material now; and the name of the one before, where it had no other
        region and went away (a material of no region is an error).
    """
    before = materials_by_region(document.data).get(region, "")
    made_of = _entry(document.data, MATERIALS, before).get("library") if before else None
    if not name and library and made_of == library:
        name = before
    if before and name == before:
        return (*MATERIALS, before), ""
    gone = ""
    if before:
        place = (*MATERIALS, before, "regions")
        left = [each for each in _listed(document.value(place)) if each != region]
        if left:
            document.set_value(place, flow(left))
        else:
            document.cut(place[:-1])
            gone = before
    if name:
        place = (*MATERIALS, name, "regions")
        document.set_value(place, flow([*_listed(document.value(place)), region]))
        return place[:-1], gone
    if library:
        return give_material(document, library, region), gone
    entry = CommentedMap({"regions": region, "properties": CommentedMap()})
    return _add(document, MATERIALS, "material", entry), gone


def change_material(document: ModelDocument, path: KeyPath, library: str) -> KeyPath:
    """Make a material of the model another one of the library; return its place.

    Its regions stay, and the name that the user gave it. What was typed over the values of the
    other material goes: it was about that one.
    """
    old, name = str(document.value((*path, "library")) or ""), str(path[-1])
    document.set_value((*path, "library"), library)
    if document.value((*path, "properties")) is not None:
        document.cut((*path, "properties"))
    if re.fullmatch(re.escape(old.rsplit("/", 1)[-1]) + r"(_\d+)?", name) is None:
        return path
    others = [each for each in _names(document.data, MATERIALS) if each != name]
    new = unused_name(others, library.rsplit("/", 1)[-1])
    if new != name:
        document.rename(path, new)
    return (*path[:-1], new)


def add_physics(document: ModelDocument, kind: str) -> KeyPath:
    """Add a physics, named after its type, on every region.

    A solid gets elements of degree 2, written in the model: those of degree 1, the default of
    the file, are too stiff where it bends (ADR 0075).
    """
    entry = CommentedMap({"type": kind})
    if kind.startswith("solid_mechanics"):
        entry["discretization"] = CommentedMap({"degree": 2})
    return _add(document, PHYSICS, kind, entry)


def add_item(
    document: ModelDocument,
    catalog: Catalog,
    physics: str,
    block: str,
    offer: Offer,
    place: str = "",
) -> KeyPath:
    """Add a boundary condition or a source to a physics, in a place of the geometry if given.

    Raises
    ------
    DocumentError
        If the model has no such physics.
    """
    kind = _entry(document.data, PHYSICS, physics).get("type")
    if not isinstance(kind, str):
        raise DocumentError(f"the model has no physics {physics} with a type")
    item = catalog.new_item(kind, block, offer)
    if place:
        key = "boundaries" if block == CONDITIONS else "regions"
        item.pop(key, None)
        item.insert(1, key, flow([place]))  # after its type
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


def add_entry(document: ModelDocument, catalog: Catalog, section: str, offer: Offer) -> KeyPath:
    """Add an entry to a section of :data:`ENTRIES`, named after its type or its section."""
    entry = catalog.new_entry(document.data, section, offer)
    base = offer.name if "type" in entry else _one_of(section)
    return _add(document, (section,), base, entry)


def add_part(
    document: ModelDocument, catalog: Catalog, block: str, offer: Offer, physics: str = ""
) -> KeyPath:
    """Add what :meth:`Catalog.parts` offers to a block; return the node to show.

    Parameters
    ----------
    document : ModelDocument
        The model.
    catalog : Catalog
        What can be added.
    block : str
        One of :data:`BLOCKS`.
    offer : Offer
        What to add.
    physics : str, optional
        The physics it is about, where one is named (see :func:`owner`).
    """
    if offer.place:  # a key of a co-simulation that is there
        document.set_value((*offer.place, offer.name), None)
        return offer.place
    if block == CO_SIMULATION:
        return _add_exchange(document, catalog, offer, physics)
    several = len(_names(document.data, PHYSICS)) > 1
    if offer.name in BLOCK_GROUPS.get(block, ()):
        section = (block, offer.name)
        entry = catalog.new_map((*section, "n"))
        if several and physics:
            entry["physics"] = physics
        return _add(document, section, _one_of(offer.name).rsplit("_", 1)[-1], entry)
    if block == VERIFICATION:
        entry = catalog.new_map((block,), offer.needs)
        if several:
            entry["physics"] = physics or None
        document.set_value((block,), entry)
        return (block,)
    value = catalog.new_part(block, offer.name)
    if document.value((block,)):
        document.set_value((block, offer.name), value)
    else:
        document.set_value((block,), CommentedMap({offer.name: value}))
    return (block,)


def _add_exchange(
    document: ModelDocument, catalog: Catalog, offer: Offer, physics: str
) -> KeyPath:
    """Add a co-simulation with an interface, or an interface to the one there is."""
    data = document.data
    new = not _written_in(data, CO_SIMULATION)
    kind = offer.name if new else str(_part(data, CO_SIMULATION).get("type"))
    fitting = catalog.shared_physics(data, kind)
    if physics not in fitting:
        physics = fitting[0] if len(fitting) == 1 else ""
    entry = catalog.new_interface(kind)
    entry["physics"] = physics or None
    if not new:
        return _add(document, INTERFACES, _one_of(str(INTERFACES[-1])), entry)
    steps = catalog.shared_steps(data, physics)
    studies = {study for study, _ in steps}
    block = CommentedMap({"type": kind, "study": steps[0][0] if len(studies) == 1 else None})
    if len(steps) == 1:
        block["step"] = steps[0][1]
    block.update({key: None for key in catalog.shared_needs(kind)[0]})
    block[str(INTERFACES[-1])] = CommentedMap({_one_of(str(INTERFACES[-1])): entry})
    document.set_value((CO_SIMULATION,), block)
    left = any(value is None for value in block.values())
    return (CO_SIMULATION,) if left else (*INTERFACES, _one_of(str(INTERFACES[-1])))


def add_probe(document: ModelDocument, point: Sequence[str]) -> KeyPath:
    """Add a probe at a point, or return the one that is there already."""
    for name in _names(document.data, (PROBES,)):
        if document.value((PROBES, name, "point")) == list(point):
            return (PROBES, name)
    entry = CommentedMap({"point": flow(list(point))})
    return _add(document, (PROBES,), _one_of(PROBES), entry)


def add_parameter(document: ModelDocument, text: str) -> KeyPath:
    """Declare a parameter written ``name = value unit``.

    Raises
    ------
    DocumentError
        If the text is not one, or the name is taken.
    """
    return (PARAMETERS, declare(document, text))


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
    if len(section) > 1 and not document.value(section[:1]):  # ``output:`` alone
        document.set_value(section[:1], CommentedMap())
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


# ---------------------------------------------------------------------- renaming, moving, removing
def can_rename(path: KeyPath) -> bool:
    """Whether a node is an entry of a section of :data:`RENAMED`."""
    return path[:-1] in RENAMED


def can_remove(path: KeyPath) -> bool:
    """Whether a node can be removed.

    It is an entry of a section of names, a condition, source or step, a block of
    :data:`BLOCKS` or an entry of the maps inside them.
    """
    if len(path) == 1:
        return path[0] in BLOCKS
    if len(path) == 2:
        return path[0] in NAMED
    if len(path) == 3:
        return path[:-1] in (*INTEGRALS, INTERFACES)
    return len(path) == 4 and path[2] in _LISTS.get(str(path[0]), ())


def can_duplicate(path: KeyPath) -> bool:
    """Whether another node like this one can be made: any that has a name or is in a list."""
    return can_remove(path) and len(path) > 1 and path[:-1] != INTERFACES


def duplicate(document: ModelDocument, path: KeyPath) -> KeyPath:
    """Write a copy of a node beside it; return its place.

    The copy of a condition, a source or a material has no place in the geometry yet: two on
    the same one would be a mistake, and another place is what a copy is for.
    """
    if views.is_view(path):
        return views.duplicate(document, path)
    copy = _copied(document.value(path))
    if isinstance(copy, CommentedMap) and (path[:1] == MATERIALS or path[2:3] in _PLACED):
        for key in ("boundaries", "regions"):
            if key in copy:
                copy[key] = flow([])
    if not isinstance(path[-1], int):
        return _add(document, path[:-1], str(path[-1]), copy)
    new = _append(document, path[:-1], copy)
    document.move(new, path[-1] + 1 - int(new[-1]))
    return (*path[:-1], path[-1] + 1)


_PLACED = ((CONDITIONS,), (SOURCES,))


def _copied(value: Any) -> Any:
    """Return a copy without its comments, which speak of the original, in the same layout."""
    if isinstance(value, Mapping):
        new: Any = CommentedMap((key, _copied(item)) for key, item in value.items())
    elif isinstance(value, Sequence) and not isinstance(value, str):
        new = CommentedSeq(_copied(item) for item in value)
    else:
        return value
    if isinstance(value, CommentedMap | CommentedSeq) and value.fa.flow_style():
        new.fa.set_flow_style()
    return new


def can_move(data: Any, path: KeyPath, offset: int) -> bool:
    """Whether a condition, a source, a step or a view has a place that far down (or up)."""
    if views.is_view(path):
        order = views.names(data)
        return path[1] in order and 0 <= order.index(str(path[1])) + offset < len(order)
    if len(path) != 4 or not can_remove(path) or not isinstance(path[3], int):
        return False
    items = _entry(data, path[:1], str(path[1])).get(str(path[2]))
    return isinstance(items, Sequence) and 0 <= path[3] + offset < len(items)


def move(document: ModelDocument, path: KeyPath, offset: int) -> KeyPath:
    """Move a condition, a source, a step or a view among the others; return its new place."""
    if not can_move(document.data, path, offset) or not document.move(path, offset):
        return path
    if views.is_view(path):  # it is known by its name
        return path
    return (*path[:-1], int(path[-1]) + offset)


def _any_of(names: Sequence[str]) -> str:
    return reduce(lambda a, b: tr("{0} or {1}").format(a, b), names) if names else ""


def rename(document: ModelDocument, index: SchemaIndex, path: KeyPath, name: str) -> KeyPath:
    """Rename an entry of a section of :data:`RENAMED`, and what in the model names it.

    Raises
    ------
    DocumentError
        If the name is taken or is not one the model file takes.
    """
    name, old, section = name.strip(), str(path[-1]), path[:-1]
    if name == old:
        return path
    if views.is_view(path):
        return views.rename(document, path, name)
    if section[0] in READ_BY_NAME:
        renamed = rename_read(document, path, name)
        if section[0] == "probes":
            views.follow(document, "probe", old, name)
        return renamed
    if not _NAME.fullmatch(name):
        raise DocumentError(
            tr("a name has letters, digits, _, - and ., and starts with a letter: {0!r}").format(
                name
            )
        )
    if name in _names(document.data, section):
        raise DocumentError(tr("the name {0} is taken").format(name))
    if section == INTERFACES and not any(
        document.value((*path, side)) for side in ("boundaries", "regions")
    ):  # its name was that of its boundary
        document.set_value((*path, "boundaries"), old)
    document.rename(path, name)
    if section == PHYSICS:
        refer(document, index, "physics", old, name)
    if section == STUDIES:
        views.follow(document, "study", old, name)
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


def names_in(data: Any, section: KeyPath) -> tuple[str, ...]:
    """Return the names of the entries of a section of the model."""
    return _names(data, section)


def _without(every: Iterable[Offer], offered: Iterable[Offer]) -> tuple[Offer, ...]:
    names = {offer.name for offer in offered}
    return tuple(offer for offer in every if offer.name not in names)


def _one_of(section: str) -> str:
    """Return the name of one entry of a section: ``probe`` of ``probes``."""
    return section.removesuffix("s")


def _named(section: str, schema: Schema, needs: tuple[str, ...] = ()) -> Offer:
    """Return the offer of an entry without a type: ``probe``, of ``probes``."""
    one = _one_of(section)
    return Offer(
        one, _line(schema), needs, written=False, label=tr(_ONE.get(one, choice_text(one)))
    )


def _written(value: Any) -> Any:
    return CommentedMap(value) if isinstance(value, Mapping) else value


def _part(value: Any, key: str) -> Mapping[str, Any]:
    part = value.get(key) if isinstance(value, Mapping) else None
    return part if isinstance(part, Mapping) else {}


def _written_in(data: Any, key: str) -> bool:
    return isinstance(data, Mapping) and data.get(key) is not None


def _section(data: Any, section: KeyPath) -> Mapping[str, Any]:
    for key in section:
        data = _part(data, str(key))
    return data if isinstance(data, Mapping) else {}


def _names(data: Any, section: KeyPath) -> tuple[str, ...]:
    return tuple(str(name) for name in _section(data, section))


def _entry(data: Any, section: KeyPath, name: str) -> Mapping[str, Any]:
    return _part(_section(data, section), name)


def _space(data: Any) -> str:
    return str(_part(data, "geometry").get("space", ""))


def _listed(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        return (value,)
    return tuple(map(str, value)) if isinstance(value, Sequence) else ()


def _picks_several(rule: Mapping[str, Any]) -> bool:
    """Whether a key takes several names of the geometry."""
    lists = any(each.get("type") == "array" for each in rule.get("anyOf", ()))
    return lists and bool(rule.get("x-omphys-picks"))


def _sentence(schema: Mapping[str, Any], key: str) -> str:
    """Return what the description of a map says of one of its keys."""
    text = " ".join(str(schema.get("description", "")).split())
    parts = re.split(r"(?<=[.;]) ", text)
    return next((part.rstrip(";") for part in parts if f"``{key}" in part), "")


def _label(schema: Mapping[str, Any]) -> str:
    return str(schema.get(TITLE, ""))


def _words(schema: Mapping[str, Any], kind: str = "") -> tuple[str, ...]:
    """Return the synonyms of a type: its own, or those a list of types has for it."""
    found = schema.get(SYNONYMS, {} if kind else ())
    return tuple(found.get(kind, ()) if kind else found)


def _line(schema: Mapping[str, Any]) -> str:
    return _first_line(schema.get("description", ""))


def _first_line(text: Any) -> str:
    return " ".join(str(text).split("\n\n", 1)[0].split())
