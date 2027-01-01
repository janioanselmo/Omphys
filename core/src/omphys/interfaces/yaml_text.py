"""The YAML text of a model file, for the GUI, which edits it in place with ``ruamel.yaml``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from omphys.application.ports.documents import DocumentError as TextProblem
from omphys.infrastructure.io.anchor_comments import Notes, cut_lines, follow, put, take, without

__all__ = [
    "Notes",
    "TextProblem",
    "cut_lines",
    "early_problem",
    "file_problem",
    "follow",
    "problem",
    "put",
    "readable",
    "take",
    "without",
]


def problem(text: str) -> TextProblem | None:
    """Return why a model text cannot be read, with its place, or ``None`` if it can."""
    from omphys.infrastructure.io.yaml_reader import YamlDocumentReader

    try:
        YamlDocumentReader().parse(text, "<text>")
    except TextProblem as error:
        return error
    return None


def file_problem(path: Path) -> TextProblem | None:
    """Return why a model file cannot be read, as one that is not UTF-8, or ``None``."""
    from omphys.infrastructure.io.yaml_reader import YamlDocumentReader

    try:
        YamlDocumentReader().read(path)
    except TextProblem as error:
        return error
    return None


def early_problem(text: str) -> TextProblem | None:
    """Return why a text is not one to give to another reader, or ``None`` if it is.

    Its lists and maps are too deep, its aliases stand for too many values or the quick scanner
    stops at it. Quick: a good text is only counted, with the scanner in C; the values that cannot
    be built are left to :func:`problem`.
    """
    import yaml

    from omphys.infrastructure.io.yaml_loader import MOST_LEVELS, MOST_REPEATED

    values = repeated = 0
    inside: list[tuple[str | None, int]] = []  # the anchor of each list or map, the values before
    sizes: dict[str | None, int] = {}
    event: Any
    try:
        for event in yaml.parse(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
            if isinstance(event, yaml.CollectionEndEvent):
                anchor, before = inside.pop()
                sizes[anchor] = values - before
            elif isinstance(event, yaml.NodeEvent) and len(inside) > MOST_LEVELS:
                return problem(text)
            elif isinstance(event, yaml.AliasEvent):
                size = sizes.get(event.anchor, MOST_REPEATED + 1)  # unknown, or inside itself
                values += size
                repeated += size
                if repeated > MOST_REPEATED:
                    return problem(text)
            elif isinstance(event, yaml.CollectionStartEvent):
                inside.append((event.anchor, values))
                values += 1
            elif isinstance(event, yaml.ScalarEvent):
                values += 1
                sizes[event.anchor] = 1
    except (yaml.YAMLError, ValueError):  # the latter for half of a character
        return problem(text)
    return None


def readable(text: str) -> bool:
    """Whether a text is YAML that can be read. Quick: it does not build the values."""
    import yaml

    try:
        yaml.compose(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    except (yaml.YAMLError, ValueError):  # the latter for half of a character
        return False
    return True
