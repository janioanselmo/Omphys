"""Maps of ``ruamel.yaml`` that can be changed when another map takes their keys with ``<<``.

In ruamel.yaml 0.19 removing a key of a map that is merged into another raises ``KeyError``, and a
changed key is not seen in the other. Imported late: it needs ``ruamel.yaml``.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterator
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, merge_attrib
from ruamel.yaml.constructor import RoundTripConstructor
from ruamel.yaml.representer import RoundTripRepresenter


class MergingMap(CommentedMap):  # type: ignore[misc,unused-ignore]
    """A round-trip map that follows the maps it takes keys from."""

    @property
    def own_keys(self) -> list[Any]:
        """The keys written in the map itself, not those taken with ``<<``."""
        return [key for key, _ in self.non_merged_items()]

    def add_referent(self, cm: Any) -> None:
        """Note a map that takes keys from this one: each of them, also when two are equal."""
        if all(known is not cm for known in self._ref):
            self._ref.append(cm)

    def __setitem__(self, key: Any, value: Any) -> None:
        """Set a key, and show it in the maps that take it from this one."""
        super().__setitem__(key, value)
        self._tell(key)

    def __delitem__(self, key: Any) -> None:
        """Remove a key, also from the maps that take it from this one."""
        referents, self._ref = self._ref, []
        try:
            super().__delitem__(key)
        finally:
            self._ref = referents
        self.update_key_value(key)  # its own is gone: that of a merged map shows again
        self._tell(key)

    def update_key_value(self, key: Any) -> None:
        """Take a key again from the merged maps, unless the map has its own."""
        if key in self._ok:
            return
        for merged in self.merge:
            if key in merged:
                OrderedDict.__setitem__(self, key, merged[key])
                break
        else:
            if key not in self:
                return
            OrderedDict.__delitem__(self, key)
        self._tell(key)

    def _tell(self, key: Any) -> None:
        for referent in self._ref:
            referent.update_key_value(key)

    def stand_alone(self) -> None:
        """Write in the map the keys that it takes with ``<<``, and take them no more."""
        if self.merge:
            for key in list(self):
                self._ok.add(key)
            setattr(self, merge_attrib, [])

    def rename_key(self, old: Any, new: Any) -> None:
        """Rename a key in its place, with its comments; one taken with ``<<`` where it is."""
        if old not in self._ok:
            for merged in self.merge:
                if old in merged:
                    merged.rename_key(old, new)
                    return
            raise KeyError(old)
        own = self.own_keys
        merge = self.merge
        place = getattr(merge, "merge_pos", None)
        self[new] = self.pop(old)
        for key in own[own.index(old) + 1 :]:
            self[key] = self.pop(key)
        if place is not None:
            merge.merge_pos = place
        if old in self.ca.items:
            self.ca.items[new] = self.ca.items.pop(old)


class _Constructor(RoundTripConstructor):  # type: ignore[misc,unused-ignore]
    def construct_yaml_map(self, node: Any) -> Iterator[CommentedMap]:
        data = MergingMap()
        data._yaml_set_line_col(node.start_mark.line, node.start_mark.column)
        yield data
        self.construct_mapping(node, data, deep=True)
        self.set_collection_style(data, node)


class _Representer(RoundTripRepresenter):  # type: ignore[misc,unused-ignore]
    pass


_Constructor.add_constructor("tag:yaml.org,2002:map", _Constructor.construct_yaml_map)
_Representer.add_representer(MergingMap, _Representer.represent_dict)


def set_apart(node: Any, seen: set[int] | None = None) -> None:
    """Make every map in a document stand alone (:meth:`MergingMap.stand_alone`)."""
    seen = set() if seen is None else seen
    if id(node) in seen or not isinstance(node, MergingMap | list):
        return
    seen.add(id(node))
    for value in list(node.values() if isinstance(node, MergingMap) else node):
        set_apart(value, seen)
    if isinstance(node, MergingMap):
        node.stand_alone()


def round_trip_yaml() -> YAML:
    """Return a reader and writer that keeps comments and quotes and never folds a long line."""
    yaml = YAML(typ="rt")
    yaml.Constructor = _Constructor
    yaml.Representer = _Representer
    yaml.preserve_quotes = True
    yaml.width = 1 << 20
    yaml.brace_single_entry_mapping_in_flow_sequence = True
    return yaml
