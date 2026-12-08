"""``omphys`` command."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer

from omphys import __version__
from omphys.application.use_cases.list_modules import ModuleStatus
from omphys.interfaces.api import installed_modules, model_schema, run, validate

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


@app.command(name="validate")
def validate_command(
    model: Annotated[Path, typer.Argument(help="Model file (YAML).")],
    materials: Annotated[
        list[Path] | None,
        typer.Option("--materials", "-m", help="Material library folder; repeat for more."),
    ] = None,
) -> None:
    """Check a model file completely (shape, units, names, materials) without solving it."""
    report = validate(model, materials or ())
    if report.ok and report.model is not None:
        m = report.model
        typer.echo(
            f"ok  {report.origin}: model {m.name} with {len(m.geometry.regions)} region(s), "
            f"{len(m.physics)} physics, {len(m.studies)} study(ies)"
        )
        return
    typer.echo(f"ERR {report.origin}: {len(report.problems)} problem(s)", err=True)
    for problem in report.problems:
        typer.echo(f"  {problem}", err=True)
    raise typer.Exit(code=1)


@app.command(name="run")
def run_command(
    model: Annotated[Path, typer.Argument(help="Model file (YAML).")],
    output: Annotated[
        Path | None,
        typer.Option(
            "--output", "-o", help="Results folder (default: results/<model name> by the file)."
        ),
    ] = None,
    materials: Annotated[
        list[Path] | None,
        typer.Option("--materials", "-m", help="Material library folder; repeat for more."),
    ] = None,
) -> None:
    """Validate, mesh and solve a model; write the fields (XDMF) and manifest.json.

    In parallel (``mpirun -n 4 omphys run ...``) only the first process prints.
    """
    report = run(model, output, materials or ())
    quiet = _mpi_rank() != 0
    origin = report.validation.origin
    if not report.ok or report.result is None or report.mesh is None:
        if not quiet:
            typer.echo(f"ERR {origin}: {len(report.problems)} problem(s)", err=True)
            for problem in report.problems:
                typer.echo(f"  {problem}", err=True)
        raise typer.Exit(code=1)
    if quiet:
        return
    mesh = report.mesh
    typer.echo(f"ok  {origin}: {mesh.cells} cells, {mesh.vertices} vertices")
    for f in report.result.fields:
        at = "" if f.time is None else f" at t = {f.time:g} s"
        typer.echo(f"    {f.physics}.{f.name}: {f.minimum:.6g} to {f.maximum:.6g} {f.unit}{at}")
    typer.echo(f"    results in {report.output_dir}")


def _mpi_rank() -> int:
    """Rank of this process; 0 without MPI."""
    try:
        from mpi4py import MPI
    except ImportError:
        return 0
    return int(MPI.COMM_WORLD.rank)


@app.command()
def schema(
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Write to this file instead of stdout.")
    ] = None,
) -> None:
    """Print the JSON Schema of model files, for editor autocompletion."""
    text = json.dumps(model_schema(), indent=2)
    if output is None:
        typer.echo(text)
    else:
        output.write_text(text + "\n", encoding="utf-8")
