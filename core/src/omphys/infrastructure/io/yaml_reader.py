"""``DocumentReader`` adapter for YAML files, keeping the line of every value."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from omphys.application.ports.documents import DocumentError, Location, SourceDocument


class YamlDocumentReader:
    """Read YAML files or texts safely, recording lines and rejecting repeated keys."""

    def read(self, path: Path) -> SourceDocument:
        """Read and parse a YAML file.

        Raises
        ------
        DocumentError
            If the file cannot be read, is not valid YAML or repeats a key.
        """
        origin = str(path)
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as error:
            raise DocumentError(f"cannot read file: {error.strerror or error}", origin) from error
        except UnicodeDecodeError as error:
            raise _not_utf8(error, origin) from error
        return self.parse(text, origin)

    def parse(self, text: str, origin: str) -> SourceDocument:
        """Parse a YAML text, such as an editor's buffer (ADR 0036).

        Parameters
        ----------
        text : str
            The YAML text.
        origin : str
            Name of the document in messages (a file name or ``<editor>``).

        Raises
        ------
        DocumentError
            If the text is not valid YAML (with its line and column) or repeats
            a key (with the key's location), or is empty; also if it nests too
            deeply or repeats too much with aliases.
        """
        import yaml

        from omphys.infrastructure.io.yaml_loader import PlacedLoader

        lines: dict[Location, int] = {}
        data: Any = None
        repeated: DocumentError | None = None
        try:
            loader = PlacedLoader(text)
            try:
                try:
                    root = loader.get_single_node()
                except (ValueError, OverflowError) as error:  # as \UFFFFFFFF between quotes
                    place = loader.get_mark()
                    message = "invalid YAML: an escape that is no character"
                    raise DocumentError(
                        message, origin, place.line + 1, column=place.column + 1
                    ) from error
                if root is not None:
                    # Before the values: building them rewrites the nodes of merge keys (<<).
                    try:
                        _index(root, (), lines, origin)
                    except DocumentError as error:
                        repeated = error
                    data = loader.construct_document(root)
            finally:
                loader.dispose()
        except yaml.MarkedYAMLError as error:
            mark = error.problem_mark
            line = mark.line + 1 if mark else None
            column = mark.column + 1 if mark else None
            raise DocumentError(
                f"invalid YAML: {error.problem}", origin, line, column=column
            ) from error
        except yaml.reader.ReaderError as error:
            raise _not_allowed(text, error.position, origin) from error
        except yaml.YAMLError as error:
            raise DocumentError(f"invalid YAML: {error}", origin) from error
        if root is None:
            raise DocumentError("the file is empty", origin, 1, column=1)
        if repeated is not None:
            raise repeated
        return SourceDocument(data, origin, lines)


def _not_utf8(error: UnicodeDecodeError, origin: str) -> DocumentError:
    raw: bytes = error.object
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        message, line = "the file is UTF-16 text", 1
    else:
        message = f"the file is not UTF-8 text (byte 0x{raw[error.start]:02x})"
        line = raw.count(b"\n", 0, error.start) + 1
    return DocumentError(f"{message}; save it again as UTF-8", origin, line)


def _not_allowed(text: str, position: int, origin: str) -> DocumentError:
    """Locate a character that YAML does not allow, such as one of control."""
    return DocumentError(
        f"invalid YAML: the character U+{ord(text[position]):04X} is not allowed; remove it",
        origin,
        text.count("\n", 0, position) + 1,
        column=position - text.rfind("\n", 0, position),
    )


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
                raise DocumentError(
                    msg,
                    origin,
                    line,
                    column=key_node.start_mark.column + 1,
                    location=(*location, key),
                )
            seen[key] = line
            _index(value_node, (*location, key), lines, origin)
            lines[(*location, key)] = line
    elif isinstance(node, yaml.SequenceNode):
        for index, item in enumerate(node.value):
            _index(item, (*location, index), lines, origin)


class YamlMappingReader:
    """Read a YAML file holding one mapping (benchmark declarations, reference values)."""

    def read(self, path: Path) -> dict[str, Any] | None:
        """Return the mapping, or ``None`` if the file is missing, invalid or not a mapping."""
        try:
            data = YamlDocumentReader().read(path).data
        except DocumentError:
            return None
        return data if isinstance(data, dict) else None
