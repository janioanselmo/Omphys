"""Port for reading structured documents (model and material files)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, MutableMapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:  # the dto package imports this module
    from omphys.application.dto.migration import MigrationResult

Location = tuple[str | int, ...]
"""Path to a value inside a document, e.g. ``("physics", "heat", "boundary_conditions", 0)``."""


def dotted(location: Location) -> str:
    """Return a location as a dotted path, e.g. ``physics.heat.boundary_conditions[0]``."""
    text = ""
    for part in location:
        text += f"[{part}]" if isinstance(part, int) else f".{part}"
    return text.lstrip(".")


class DocumentError(Exception):
    """Raised when a document cannot be read or parsed.

    Parameters
    ----------
    message : str
        What went wrong.
    origin : str
        File or other source of the document.
    line : int or None, optional
        1-based line of the problem, when known.
    column : int or None, optional
        1-based column of the problem in that line, when known.
    location : Location, optional
        Path to the value at fault (e.g. a repeated key), when known.
    """

    def __init__(
        self,
        message: str,
        origin: str,
        line: int | None = None,
        *,
        column: int | None = None,
        location: Location = (),
    ) -> None:
        self.message = message
        self.origin = origin
        self.line = line
        self.column = column
        self.location = location
        where = f"{origin}:{line}" if line is not None else origin
        super().__init__(f"{where}: {message}")


@dataclass(frozen=True, slots=True)
class SourceDocument:
    """A parsed document and where each of its values came from.

    Parameters
    ----------
    data : Any
        Parsed content (mappings, lists, strings and numbers).
    origin : str
        File or other source, for messages.
    lines : Mapping of Location to int, optional
        1-based line of each value, by location, in the file as written.
    migrations : tuple of MigrationResult, optional
        Schema versions read and used (ADR 0056), when the reader migrates.
    """

    data: Any
    origin: str
    lines: Mapping[Location, int] = field(default_factory=dict)
    migrations: tuple[MigrationResult, ...] = ()

    def line_of(self, location: Location) -> int | None:
        """Return the line of a location, or of its closest known parent."""
        for end in range(len(location), -1, -1):
            line = self.lines.get(location[:end])
            if line is not None:
                return line
        return None


class DocumentReader(Protocol):
    """Something that reads a document from a path."""

    def read(self, path: Path) -> SourceDocument:
        """Read and parse a document.

        Raises
        ------
        DocumentError
            If the file is missing or malformed.
        """
        ...


class DocumentParser(Protocol):
    """Something that parses a document from its text (e.g. an editor's buffer, ADR 0036)."""

    def parse(self, text: str, origin: str) -> SourceDocument:
        """Parse a document; ``origin`` names it in messages.

        Raises
        ------
        DocumentError
            If the text is malformed.
        """
        ...


class DocumentRewriter(Protocol):
    """Something that changes a document's text, keeping its comments and layout."""

    def rewrite(
        self,
        text: str,
        change: Callable[[MutableMapping[str, Any]], object],
        *,
        apart: bool = False,
    ) -> str:
        """Apply ``change`` to the parsed mapping and return the new text.

        With ``apart``, a map that takes keys from another with ``<<`` first has them written in
        it, so that a change of one is not a change of the other.

        Raises
        ------
        DocumentError
            If the text cannot be parsed or is not a mapping.
        """
        ...


class TextStore(Protocol):
    """Files read and replaced as text, with their line ends and byte order mark as they are."""

    def read(self, path: Path) -> str:
        """Read a UTF-8 file.

        Raises
        ------
        DocumentError
            If it cannot be read.
        """
        ...

    def write(self, path: Path, text: str, backup: Path | None = None) -> None:
        """Write the whole file or nothing, first copying the old one to ``backup``.

        Raises
        ------
        DocumentError
            If ``backup`` exists or the file cannot be written; ``path`` is unchanged.
        """
        ...
