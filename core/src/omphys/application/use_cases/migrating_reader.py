"""Reading files of older schema versions: migrated in memory, with a warning (ADR 0056 §3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Protocol

from omphys.application.dto.convert import Problem
from omphys.application.dto.migration import (
    VERSION_KEY,
    MigrationError,
    MigrationResult,
    SchemaMigrations,
    is_version,
)
from omphys.application.ports.documents import (
    DocumentError,
    DocumentParser,
    DocumentReader,
    SourceDocument,
)


class ReaderAndParser(DocumentReader, DocumentParser, Protocol):
    """Something that reads files and parses texts."""


class MigratingReader:
    """A document reader that brings what it reads to the current schema versions.

    The use cases read through it, so none of them knows about old versions. The lines
    stay those of the file as written: a value that a migrator moved is located at its
    closest parent. A document without a valid ``schema_version`` (a study of
    ``omphys uq``, or a mistake for the shape check to report) passes unchanged.

    Parameters
    ----------
    inner : DocumentReader and DocumentParser
        Reads and parses.
    migrations : SchemaMigrations
        The chains of this installation.
    strict : bool, optional
        Refuse a file that needs migration (``omphys run --strict``).
    """

    def __init__(
        self, inner: ReaderAndParser, migrations: SchemaMigrations, *, strict: bool = False
    ) -> None:
        self._inner = inner
        self._migrations = migrations
        self._strict = strict

    def read(self, path: Path) -> SourceDocument:
        """Read, parse and migrate a file.

        Raises
        ------
        DocumentError
            If it is missing or malformed, was written by a newer version, or needs
            migration in strict mode.
        """
        return self._migrated(self._inner.read(path))

    def parse(self, text: str, origin: str) -> SourceDocument:
        """Parse and migrate a text; as :meth:`read`."""
        return self._migrated(self._inner.parse(text, origin))

    def _migrated(self, document: SourceDocument) -> SourceDocument:
        data = document.data
        if not isinstance(data, dict) or not is_version(data.get(VERSION_KEY)):
            return document
        try:
            results = self._migrations.upgrade(data)
        except MigrationError as error:
            raise migration_problem(error, document) from error
        document = replace(document, migrations=results)
        old = [r for r in results if r.migrated]
        if self._strict and old:
            message = (
                f"{_versions(old[0])}, and --strict refuses a file that needs migration; "
                f"run `omphys migrate {document.origin}`"
            )
            location = _known(old[0], document)
            raise DocumentError(
                message, document.origin, document.line_of(location), location=location
            )
        return document


def migration_problem(error: MigrationError, document: SourceDocument) -> DocumentError:
    """Locate a refused migration in its document."""
    location = error.location
    if location not in document.lines:
        location = (VERSION_KEY,)
    return DocumentError(
        str(error), document.origin, document.line_of(location), location=location
    )


def migration_warnings(document: SourceDocument) -> tuple[Problem, ...]:
    """One warning for each scope of the document that was migrated, with its notes."""
    return tuple(
        Problem(
            f"{_versions(result)}; run `omphys migrate {document.origin}` to update it "
            f"({'; '.join(result.notes)})",
            location := _known(result, document),
            document.line_of(location),
            document.origin,
        )
        for result in document.migrations
        if result.migrated
    )


def _versions(result: MigrationResult) -> str:
    return f"written for schema version {result.read}{result.of}, read as version {result.current}"


def _known(result: MigrationResult, document: SourceDocument) -> tuple[str, ...]:
    """Key of the version in the file as written; a module at 1 is not named there."""
    lines: Mapping[tuple[str | int, ...], int] = document.lines
    return result.location if result.location in lines else (VERSION_KEY,)
