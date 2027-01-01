"""Use cases: rewrite a model or material file in the current schema version (ADR 0056 §4)."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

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
    DocumentRewriter,
    TextStore,
)
from omphys.application.use_cases.migrating_reader import migration_problem

BACKUP_SUFFIX = ".bak"
"""Added to the file's name for the copy of the original."""

_COMMENT = re.compile(r"(?:^|\s)(#.*?)\s*$", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class MigrationReport:
    """Result of :func:`migrate_file`.

    Parameters
    ----------
    origin : str
        The file.
    results : tuple of MigrationResult, optional
        Versions found and reached, one per scope; empty when the file was refused.
    problems : tuple of Problem, optional
        Why the file cannot be migrated or written. Those of the migrated model have
        the lines of ``after``.
    before, after : str, optional
        The text read and the migrated one (the same when nothing changes).
    written, backup : Path or None, optional
        The file written, and the copy of the original.
    lost_comments : tuple of str, optional
        Comments of ``before`` that are not in ``after``: those of removed keys.
    """

    origin: str
    results: tuple[MigrationResult, ...] = ()
    problems: tuple[Problem, ...] = ()
    before: str = ""
    after: str = ""
    written: Path | None = None
    backup: Path | None = None
    lost_comments: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        """Whether the file is, or can be brought, at the current version."""
        return not self.problems

    @property
    def needed(self) -> bool:
        """Whether the file is of an older version."""
        return any(result.migrated for result in self.results)


def migrate_text(
    before: str,
    origin: str,
    *,
    parser: DocumentParser,
    rewriter: DocumentRewriter,
    migrations: SchemaMigrations,
) -> MigrationReport:
    """Migrate the text of a file, keeping its comments; the model in it is not checked.

    Parameters
    ----------
    before : str
        The text.
    origin : str
        What to call it in the problems.
    parser : DocumentParser
        Parses a text without migrating it.
    rewriter : DocumentRewriter
        Changes a text, keeping its comments.
    migrations : SchemaMigrations
        The chains.
    """
    report = MigrationReport(origin, before=before, after=before)
    try:
        document = parser.parse(before, origin)
        data = document.data
        if not isinstance(data, dict) or not is_version(data.get(VERSION_KEY)):
            message = f"not a model or material file: it needs {VERSION_KEY}, an integer from 1"
            raise DocumentError(message, origin)
        try:
            report = replace(report, results=migrations.upgrade(data))
            if not report.needed:
                return report
            after = rewriter.rewrite(before, migrations.upgrade)
        except MigrationError as error:
            raise migration_problem(error, document) from error
        report = replace(report, after=after, lost_comments=_lost_comments(before, after))
        rewritten = parser.parse(after, origin).data
        if rewritten != data and repr(rewritten) != repr(data):  # .nan differs from itself
            message = (
                "the rewritten file would not have the values of the migrated one, so it was "
                "not written; please report it"
            )
            raise DocumentError(message, origin)
    except DocumentError as error:
        return _refused(report, error)
    return report


def migrate_file(
    path: Path,
    *,
    store: TextStore,
    parser: DocumentParser,
    rewriter: DocumentRewriter,
    migrations: SchemaMigrations,
    check: Callable[[str], tuple[Problem, ...]],
    write: bool = True,
    output: Path | None = None,
    keep_backup: bool = True,
) -> MigrationReport:
    """Migrate a file, keeping its comments, and write it only if the result validates.

    A file already at the current versions is not touched, whatever the options.

    Parameters
    ----------
    path : Path
        The model or material file.
    store : TextStore
        Reads and writes the files.
    parser : DocumentParser
        Parses a text without migrating it.
    rewriter : DocumentRewriter
        Changes a text, keeping its comments.
    migrations : SchemaMigrations
        The chains.
    check : callable
        Validates the migrated text; returns its problems.
    write : bool, optional
        ``False`` computes the new text only.
    output : Path, optional
        Write there; the original stays as it is.
    keep_backup : bool, optional
        Copy the original to ``<path>.bak`` when it is rewritten in place.
    """
    origin = str(path)
    report = MigrationReport(origin)
    try:
        if output is not None and output.resolve() == path.resolve():
            raise DocumentError("the output is the input file; leave it out", origin)
        before = store.read(path)
        report = migrate_text(
            before, origin, parser=parser, rewriter=rewriter, migrations=migrations
        )
        if not report.ok or not report.needed:
            return report
        after = report.after
        problems = check(after)
        if problems or not write:
            return replace(report, problems=problems)
        target = path if output is None else output
        backup = None
        if keep_backup and output is None:
            backup = path.with_name(path.name + BACKUP_SUFFIX)
        store.write(target, after, backup)
    except DocumentError as error:
        return _refused(report, error)
    return replace(report, written=target, backup=backup)


def _refused(report: MigrationReport, error: DocumentError) -> MigrationReport:
    problem = Problem(
        error.message, error.location, error.line, report.origin, column=error.column
    )
    return replace(report, problems=(problem,))


def _lost_comments(before: str, after: str) -> tuple[str, ...]:
    """Comments that the rewrite dropped (a value with `` #`` counts too, and stays)."""
    return tuple((Counter(_COMMENT.findall(before)) - Counter(_COMMENT.findall(after))).elements())
