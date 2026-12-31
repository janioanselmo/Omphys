"""A safe YAML loader that says where a value is wrong, whatever the text has.

``yaml.SafeLoader`` runs no code, but some texts end in an error of Python without a place
(a date that does not exist, a list inside itself, deep nesting) or fill the memory: a few lines
of aliases of aliases stand for millions of values. Here each one is a ``MarkedYAMLError``.
"""

from __future__ import annotations

import re
from typing import Any

import yaml

MOST_LEVELS = 100
"""Lists and maps inside one another; a model needs about ten."""

MOST_REPEATED = 100_000
"""Values that the aliases of a file may repeat, all together."""

_KINDS = {
    "int": "a number",
    "float": "a number",
    "timestamp": "a date",
    "bool": "true or false",
}
_MOST_BITS = 1023
"""Of a whole number that is also a real one."""

_SURROGATE = re.compile("[\ud800-\udfff]")


class PlacedLoader(yaml.SafeLoader):
    """``SafeLoader`` with a place for every error, and limits to nesting and aliases."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self._level = 0
        self._values = 0  # those of the aliases included, each time
        self._repeated = 0
        self._sizes: dict[str, int] = {}  # of each anchor whose value was read to its end

    def compose_node(self, parent: yaml.Node | None, index: int) -> yaml.Node | None:
        """Read a value, and what is inside it."""
        event: Any = self.peek_event()  # type: ignore[no-untyped-call]
        if isinstance(event, yaml.AliasEvent):
            self._repeat(event)
            return super().compose_node(parent, index)
        if self._level > MOST_LEVELS:
            raise _error(
                f"more than {MOST_LEVELS} lists or maps inside one another; "
                "look for a bracket too many",
                event.start_mark,
            )
        before = self._values
        self._values += 1
        self._level += 1
        node = super().compose_node(parent, index)
        self._level -= 1
        if event.anchor is not None:
            self._sizes[event.anchor] = self._values - before
        return node

    def _repeat(self, event: Any) -> None:
        name = event.anchor
        if name not in self.anchors:
            return  # an unknown alias, which has its own message
        if name not in self._sizes:
            raise _error(
                f"the alias *{name} is inside the value that &{name} names, which would have "
                "no end; write the value instead",
                event.start_mark,
            )
        self._values += self._sizes[name]
        self._repeated += self._sizes[name]
        if self._repeated > MOST_REPEATED:
            raise _error(
                f"the aliases of the file repeat more than {MOST_REPEATED} values; "
                "use fewer aliases of values that have aliases",
                event.start_mark,
            )

    def construct_object(self, node: yaml.Node, deep: bool = False) -> Any:
        """Build a value from its text."""
        try:
            value = super().construct_object(node, deep)
        except yaml.YAMLError:
            raise
        except (ArithmeticError, AttributeError, LookupError, TypeError, ValueError) as error:
            raise _unreadable(node) from error
        if isinstance(value, int) and value.bit_length() > _MOST_BITS:
            raise _error("the number is too large; the largest is 1.8e308", node.start_mark)
        if isinstance(value, str) and (wrong := _SURROGATE.search(value)):
            raise _error(
                f"the escape \\u{ord(wrong[0]):04x} is half of a character; "
                "write the character itself",
                node.start_mark,
            )
        return value

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        """Build a map; a list or a map cannot be one of its keys."""
        try:
            return super().construct_mapping(node, deep)
        except yaml.MarkedYAMLError as error:
            if error.problem != "found unhashable key" or error.problem_mark is None:
                raise
            message = "a list or a map is written where the name of a key goes"
            raise _error(message, error.problem_mark) from error


def _unreadable(node: yaml.Node) -> yaml.MarkedYAMLError:
    kind = node.tag.rpartition(":")[2]
    written = str(node.value) if isinstance(node, yaml.ScalarNode) else "this value"
    if len(written) > 40:
        written = f"{written[:40]}..."
    return _error(
        f"cannot read {written!r} as {_KINDS.get(kind, node.tag)}; correct it, or write it "
        "between quotes if it is a text",
        node.start_mark,
    )


def _error(message: str, mark: yaml.Mark) -> yaml.MarkedYAMLError:
    return yaml.MarkedYAMLError(problem=message, problem_mark=mark)
