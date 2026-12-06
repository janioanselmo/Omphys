"""``omphys`` command."""

from __future__ import annotations

from typing import Annotated

import typer

from omphys import __version__
from omphys.application.use_cases.list_modules import ModuleStatus
from omphys.interfaces.api import installed_modules

app = typer.Typer(
    name="omphys",
    help="Open, modular multiphysics simulation for STEM.",
    no_args_is_help=True,
    add_completion=False,
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"omphys {__version__}")
        raise typer.Exit


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_version_callback,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
) -> None:
    """Open, modular multiphysics simulation for STEM."""


def _format_status(status: ModuleStatus) -> str:
    flag = "ok " if status.ok else "ERR"
    manifest = status.manifest
    if manifest is None:
        return f"{flag} {status.origin}"
    columns = f"{manifest.name:<14} {manifest.version:<10} {manifest.kind.value:<12}"
    return f"{flag} {columns} {manifest.summary}"


@app.command()
def modules() -> None:
    """List installed modules and check their dependencies and compatibility."""
    report = installed_modules()
    if not report.statuses:
        typer.echo("No modules installed. Install one, e.g. `uv sync` in the repository root.")
        return
    for status in report.statuses:
        typer.echo(_format_status(status))
        for problem in status.problems:
            typer.echo(f"      - {problem}")
    if not report.ok:
        raise typer.Exit(code=1)
