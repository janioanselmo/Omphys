"""``omphys migrate``: files rewritten in the current schema version (ADR 0056)."""

from __future__ import annotations

import difflib
from pathlib import Path
from typing import Annotated

import typer

from omphys.application.use_cases.migrate_file import MigrationReport
from omphys.interfaces.api import migrate


def migrate_command(
    files: Annotated[
        list[Path], typer.Argument(help="Model or material files (YAML); give as many as wanted.")
    ],
    check: Annotated[
        bool,
        typer.Option("--check", help="Write nothing; exit with 1 if a file needs migration."),
    ] = False,
    diff: Annotated[
        bool, typer.Option("--diff", help="Write nothing; print what would change.")
    ] = False,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Write to this file instead (one input file only)."),
    ] = None,
    no_backup: Annotated[
        bool,
        typer.Option("--no-backup", help="Do not keep the original as <file>.bak."),
    ] = False,
    materials: Annotated[
        list[Path] | None,
        typer.Option("--materials", "-m", help="Material library folder; repeat for more."),
    ] = None,
) -> None:
    """Rewrite model and material files in the current schema version, keeping comments.

    A file already at the current version is not touched. The others are written only if
    the migrated file validates, and the original stays beside it as <file>.bak (an
    existing one is never overwritten). Exits with 1 if a file could not be migrated or,
    with --check, needs migration.
    """
    if output is not None and len(files) > 1:
        typer.echo("ERR -o takes one input file; without it each file is rewritten", err=True)
        raise typer.Exit(code=1)
    if output is not None and (check or diff):
        typer.echo("ERR -o writes a file and --check and --diff write none", err=True)
        raise typer.Exit(code=1)
    write = not (check or diff)
    failed = False
    for file in files:
        report = migrate(file, output, materials or (), write=write, backup=not no_backup)
        _echo(report, diff=diff)
        failed = failed or not report.ok or (check and report.needed)
    if failed:
        raise typer.Exit(code=1)


def _echo(report: MigrationReport, *, diff: bool) -> None:
    if diff and report.needed:
        old, new = report.before.splitlines(), report.after.splitlines()
        for line in difflib.unified_diff(
            old, new, report.origin, f"{report.origin} (migrated)", lineterm=""
        ):
            typer.echo(line)
    if not report.ok:
        typer.echo(f"ERR {report.origin}: not migrated, nothing written", err=True)
        for problem in report.problems:
            typer.echo("  " + str(problem).replace("\n", "\n  "), err=True)
        return
    versions = ", ".join(
        f"schema version {r.read} -> {r.current}{r.of}"
        if r.migrated
        else f"schema version {r.current}{r.of}"
        for r in report.results
        if r.migrated or not report.needed
    )
    if not report.needed:
        typer.echo(f"ok  {report.origin}: already current ({versions}), not touched")
        return
    if report.written is None:
        typer.echo(f"    {report.origin}: needs migration ({versions})")
    else:
        typer.echo(f"ok  {report.origin}: {versions}, written to {report.written}")
    if report.backup is not None:
        typer.echo(f"    original kept in {report.backup}")
    for note in (n for r in report.results for n in r.notes):
        typer.echo(f"    {note}")
    for comment in report.lost_comments:
        typer.echo(f"    comment not kept: {comment}")
