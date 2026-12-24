"""``omphys uq``: sensitivity studies (ADR 0058)."""

from __future__ import annotations

import sys
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from omphys.application.ports.sensitivity import SensitivityIndex
from omphys.application.ports.sweep import PointOutcome
from omphys.interfaces.api import _mpi_rank, progress_stream
from omphys.interfaces.uq import sensitivity


class _ProgressFormat(StrEnum):
    JSONL = "jsonl"


def uq_command(
    study: Annotated[Path, typer.Argument(help="Study file (YAML); it names the model file.")],
    output: Annotated[
        Path | None,
        typer.Option(
            "--output", "-o", help="Study folder (default: results/<study file name> by the file)."
        ),
    ] = None,
    materials: Annotated[
        list[Path] | None,
        typer.Option("--materials", "-m", help="Material library folder; repeat for more."),
    ] = None,
    jobs: Annotated[
        int,
        typer.Option(
            "--jobs",
            "-j",
            min=1,
            help="Samples solved at once, each a serial process with one core: keep it below "
            "the free cores (default 1: one after another).",
        ),
    ] = 1,
    restart: Annotated[
        bool, typer.Option("--restart", help="Solve every sample again, even finished ones.")
    ] = False,
    progress: Annotated[
        _ProgressFormat | None,
        typer.Option(
            "--progress",
            help="Also write progress events to standard error, one JSON object per line "
            "(jsonl), for a GUI or script; see the progress events reference.",
        ),
    ] = None,
) -> None:
    r"""Rank uncertain parameters by their effect on the results: Sobol or Morris (ADR 0058).

    The study file gives distributions to parameters of a model; every sample is
    solved as a point of omphys sweep (sweep.csv, sweep.json, one folder per
    point) and the sensitivity indices, with confidence intervals, go to uq.csv
    and uq.json. Finished samples are not solved again. Needs SALib: pip install
    "omphys\[uq]".
    """
    quiet = _mpi_rank() != 0

    def echo_point(outcome: PointOutcome) -> None:
        if quiet:
            return
        flag = "ok " if outcome.ok else "ERR"
        total = outcome.task.points
        typer.echo(f"{flag} {outcome.task.folder.name} of {total}: {outcome.status}")
        for problem in outcome.problems:
            typer.echo("  " + problem.replace("\n", "\n  "), err=True)

    report = sensitivity(
        study,
        output,
        materials or (),
        jobs=jobs,
        restart=restart,
        on_point=echo_point,
        progress=progress_stream(sys.stderr) if progress is not None else None,
    )
    if quiet:
        raise typer.Exit(code=0 if report.ok else 1)
    for warning in report.warnings:
        typer.echo(f"    warning: {warning}", err=True)
    if not report.ok:
        typer.echo(f"ERR {report.origin}: {len(report.problems)} problem(s)", err=True)
        for problem in report.problems:
            typer.echo("  " + str(problem).replace("\n", "\n  "), err=True)
        raise typer.Exit(code=1)
    for name, indices in report.indices.items():
        unit = report.summary["results"][name]["unit"]
        typer.echo(f"{name} [{unit}]" if unit else name)
        for index in indices:
            typer.echo(f"    {_line(index)}")
    typer.echo(f"ok  {report.origin}: {report.summary['runs']['size']} samples")
    typer.echo(f"    indices in {report.output_dir}: uq.csv, uq.json")


def _line(index: SensitivityIndex) -> str:
    """One index, e.g. ``S1 k: 0.61 +/- 0.05``."""
    names = f"{index.parameter} x {index.other}" if index.other else index.parameter
    spread = "" if index.half_width is None else f" +/- {index.half_width:.2g}"
    return f"{index.name:<8} {names}: {index.value:.4g}{spread}"
