"""``DocumentReader`` adapter for YAML files, keeping the line of every value."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from omphys.application.ports.documents import DocumentError, Location, SourceDocument


class YamlDocumentReader:
    """Read YAML files safely, recording lines and rejecting repeated keys."""

    def read(self, path: Path) -> SourceDocument:
        """Read and parse a YAML file.

        Raises
        ------
        DocumentError
            If the file cannot be read, is not valid YAML or repeats a key.
        """
        import yaml

        origin = str(path)
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as error:
            raise DocumentError(f"cannot read file: {error.strerror or error}", origin) from error
        try:
            root = yaml.compose(text, Loader=yaml.SafeLoader)
            data = yaml.load(text, Loader=yaml.SafeLoader)
        except yaml.MarkedYAMLError as error:
            line = error.problem_mark.line + 1 if error.problem_mark else None
            raise DocumentError(f"invalid YAML: {error.problem}", origin, line) from error
        except yaml.YAMLError as error:
            raise DocumentError(f"invalid YAML: {error}", origin) from error
        if root is None:
            raise DocumentError("the file is empty", origin)
        lines: dict[Location, int] = {}
        _index(root, (), lines, origin)
        data = yaml.load(text, Loader=yaml.SafeLoader)
        return SourceDocument(data, origin, lines)


def _index(node: Any, location: Location, lines: dict[Location, int], origin: str) -> None:
    import yaml

    lines[location] = node.start_mark.line + 1
    if isinstance(node, yaml.MappingNode):
        seen: dict[str, int] = {}
        for key_node, value_node in node.value:
            key = str(key_node.value)
            line = key_node.start_mark.line + 1
            if key in seen:
                msg = f"key {key!r} appears twice (lines {seen[key]} and {line})"
                raise DocumentError(msg, origin, line)
            seen[key] = line
            _index(value_node, (*location, key), lines, origin)
            lines[(*location, key)] = line
    elif isinstance(node, yaml.SequenceNode):
        for index, item in enumerate(node.value):
            _index(item, (*location, index), lines, origin)
