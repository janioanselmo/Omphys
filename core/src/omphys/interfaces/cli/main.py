"""``omphys`` command."""

from __future__ import annotations

import json
import math
import sys
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

import typer

from omphys import __version__
from omphys.application.dto.convert import Problem
from omphys.application.ports.simulation import (
    BoundaryQuantity,
    ModeSummary,
    ProbeSummary,
    PropertyWarning,
    RangeWarning,
    RegionQuantity,
    SimulationError,
)
from omphys.application.ports.sweep import PointOutcome
from omphys.application.use_cases.bench_modules import (
    BenchReport,
    CaseOutcome,
    CheckOutcome,
    Verdict,
)
from omphys.application.use_cases.elements import element_lines
from omphys.application.use_cases.geometry_notes import cut_warning
from omphys.application.use_cases.list_modules import InterfaceReport, ModuleStatus
from omphys.application.use_cases.mesh_levels import level_summary, level_warning
from omphys.application.use_cases.mesh_quality import (
    quality_lines,
    quality_summary,
    quality_warning,
)
from omphys.application.use_cases.run_model import warning_said, warning_text
from omphys.domain.coupling import CouplingInterface
from omphys.domain.model import SimulationModel
from omphys.domain.physics import (
    ConfigurablePhysics,
    FieldRank,
    FieldVariable,
    PhysicsInterface,
)
from omphys.domain.shared import DomainError
from omphys.infrastructure.gmsh.meshfile import MESH_SUFFIXES
from omphys.infrastructure.io import engine_file
from omphys.interfaces.api import (
    bench,
    benchmarks,
    cad_entities,
    installed_interfaces,
    installed_modules,
    mesh_groups,
    mesh_quality,
    model_schema,
    preview,
    progress_json_schema,
    progress_stream,
    report,
    run,
    sweep,
    validate,
    verify,
)
from omphys.interfaces.cli.fluid import fluid_command
from omphys.interfaces.cli.migrate import migrate_command
from omphys.interfaces.cli.uq import uq_command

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


def _format_field(field: FieldVariable) -> str:
    """Return ``temperature [K]``, with ``vector`` for a vector field."""
    rank = ", vector" if field.rank is FieldRank.VECTOR else ""
    return f"{field.name} [{field.unit}{rank}]"


def _format_physics(physics: PhysicsInterface | ConfigurablePhysics) -> str:
    """One line per physics interface: its type and the fields it solves."""
    if isinstance(physics, ConfigurablePhysics):
        return f"    {physics.name!s:<30} configured by the model (equation block)"
    fields = ", ".join(_format_field(v) for v in physics.variables)
    return f"    {physics.name!s:<30} solves {fields}"


def _format_coupling(coupling: CouplingInterface) -> list[str]:
    """Lines of a coupling interface: its type, then one line per role it binds."""
    lines = [f"    {coupling.name!s:<30} {coupling.description}".rstrip()]
    writes = {str(r) for r in coupling.writes}
    if coupling.data_file is not None:
        file = coupling.data_file
        lines.append(f"      {file.parameter}: {file.description or 'the file it reads'}")
    for role in coupling.roles:
        fields = ", ".join(_format_field(f) for f in role.fields)
        bound = "a physics that solves " + fields
        if role.physics_types:
            bound = f"{' or '.join(map(str, role.physics_types))} ({fields})"
        reads = [str(r.field) for r in coupling.reads if r.role == role.name]
        does = []
        if reads:
            does.append(f"read: {', '.join(reads)}")
        if str(role.name) in writes:
            does.append(f"written: terms in {role.residual_unit}")
        suffix = f"; {'; '.join(does)}" if does else ""
        if role.several:
            bound = f"one or more, each {bound}"
        name = f"{role.name} (optional)" if role.optional else str(role.name)
        lines.append(f"      role {name}: {bound}{suffix}")
    return lines


def _echo_interfaces(report: InterfaceReport) -> None:
    """Print the physics and coupling interfaces of the installed modules."""
    if report.physics:
        typer.echo("Physics interfaces:")
        for physics in report.physics:
            typer.echo(_format_physics(physics))
    if report.couplings:
        typer.echo("Coupling interfaces:")
        for coupling in report.couplings:
            for line in _format_coupling(coupling):
                typer.echo(line)
    for problem in report.problems:
        typer.echo(f"ERR {problem}")


@app.command()
def modules() -> None:
    """List installed modules, their physics and coupling interfaces, and check them."""
    report = installed_modules()
    if not report.statuses:
        typer.echo("No modules installed. Install one, e.g. `uv sync` in the repository root.")
        return
    for status in report.statuses:
        typer.echo(_format_status(status))
        for problem in status.problems:
            typer.echo(f"      - {problem}")
    interfaces = installed_interfaces()
    _echo_interfaces(interfaces)
    if not report.ok or not interfaces.ok:
        raise typer.Exit(code=1)


SetOption = Annotated[
    list[str] | None,
    typer.Option(
        "--set",
        "-s",
        help="Give a model parameter another value, e.g. --set 'k=20 W/(m*K)'; repeat for more.",
    ),
]


class ProgressFormat(StrEnum):
    """Machine-readable progress formats of ``--progress``."""

    JSONL = "jsonl"


ProgressOption = Annotated[
    ProgressFormat | None,
    typer.Option(
        "--progress",
        help="Also write progress events to standard error, one JSON object per line "
        "(jsonl), for a GUI or script; see the progress events reference.",
    ),
]


def _settings(options: list[str] | None) -> dict[str, str]:
    """Read ``--set name=value`` options."""
    settings = {}
    for option in options or ():
        name, sep, value = option.partition("=")
        if not sep or not name.strip() or not value.strip():
            typer.echo(f"ERR --set {option!r}: write name=value, e.g. --set 'L=12 cm'", err=True)
            raise typer.Exit(code=1)
        settings[name.strip()] = value.strip()
    return settings


def _guarded[T](call: Callable[[], T]) -> T:
    """Run ``call``; a --set value that cannot be read ends the command with its message."""
    try:
        return call()
    except DomainError as error:
        typer.echo(f"ERR --set: {error}", err=True)
        raise typer.Exit(code=1) from error


@app.command(name="validate")
def validate_command(
    model: Annotated[Path, typer.Argument(help="Model file (YAML).")],
    materials: Annotated[
        list[Path] | None,
        typer.Option("--materials", "-m", help="Material library folder; repeat for more."),
    ] = None,
    settings: SetOption = None,
) -> None:
    """Check a model file completely (shape, units, names, materials) without solving it."""
    report = _guarded(lambda: validate(model, materials or (), parameters=_settings(settings)))
    if report.ok and report.model is not None:
        m = report.model
        typer.echo(
            f"ok  {report.origin}: model {m.name} with {len(m.geometry.regions)} region(s), "
            f"{len(m.physics)} physics, {len(m.studies)} study(ies)"
        )
        if report.parameters:
            values = ", ".join(f"{p.name} = {p.value}" for p in report.parameters)
            typer.echo(f"    parameters: {values}")
        if report.sweep is not None:
            typer.echo(f"    sweep: {report.sweep.describe()}")
        for note in report.notes:  # e.g. radiation enclosures (ADR 0022)
            typer.echo(f"    {note.message}")
        _echo_warnings(report.warnings)
        return
    typer.echo(f"ERR {report.origin}: {len(report.problems)} problem(s)", err=True)
    for problem in report.problems:
        typer.echo(_indented(problem), err=True)
    _echo_warnings(report.warnings, err=True)
    raise typer.Exit(code=1)


app.command(name="migrate")(migrate_command)


def _echo_warnings(warnings: tuple[Problem, ...], *, err: bool = False) -> None:
    """Print warnings (legal but suspicious values), one per entry."""
    for warning in warnings:
        typer.echo(_indented(warning, "warning: "), err=err)


def _indented(problem: Problem, label: str = "") -> str:
    """Return a problem indented by two spaces, including the lines of its excerpt."""
    return "  " + (label + str(problem)).replace("\n", "\n  ")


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
    settings: SetOption = None,
    progress: ProgressOption = None,
    with_report: Annotated[
        bool,
        typer.Option(
            "--report",
            help="Also write report.md from the manifest, as omphys report does (ADR 0047).",
        ),
    ] = False,
    strict: Annotated[
        bool,
        typer.Option(
            "--strict",
            help="Refuse a file of an older schema version instead of migrating it in memory "
            "with a warning (ADR 0056).",
        ),
    ] = False,
) -> None:
    """Validate, mesh and solve a model; write the fields (XDMF, VTK) and manifest.json.

    In parallel (``mpirun -n 4 omphys run ...``) only the first process prints.
    A sweep block is ignored here (omphys sweep runs it); --set changes a parameter.
    With --progress jsonl, standard error also gets one JSON event per line;
    with --report, report.md is written next to the manifest.
    """
    events = progress_stream(sys.stderr) if progress is not None else None
    report = _guarded(
        lambda: run(
            model,
            output,
            materials or (),
            parameters=_settings(settings),
            progress=events,
            strict=strict,
            on_warning=_say_now if events is None else None,
        )
    )
    quiet = _mpi_rank() != 0
    origin = report.validation.origin
    if not report.ok or report.result is None or report.mesh is None:
        if not quiet:
            typer.echo(f"ERR {origin}: {len(report.problems)} problem(s)", err=True)
            for problem in report.problems:
                typer.echo(_indented(problem), err=True)
        raise typer.Exit(code=1)
    written = report_of(report.output_dir) if with_report and report.output_dir else None
    if quiet:
        return
    mesh = report.mesh
    typer.echo(f"ok  {origin}: {mesh.cells} cells, {mesh.vertices} vertices")
    _echo_warnings(report.validation.warnings)
    if sizes := level_summary(mesh.report):
        typer.echo(f"    {sizes}")
    if useless := cut_warning(mesh.report):
        typer.echo(f"    warning: {useless}")
    if limited := level_warning(mesh.report):
        typer.echo(f"    warning: {limited}")
    if summary := quality_summary(mesh.quality):
        typer.echo(f"    {summary}")
    if poor := quality_warning(mesh.quality):
        typer.echo(f"    warning: {poor}")
    for line in _mapping_lines(mesh.report):
        typer.echo(f"    {line}")
    for line in element_lines(report.result.info.get("elements", ())):
        typer.echo(f"    {line}")
    for f in report.result.fields:
        at = "" if f.time is None else f" at t = {f.time:g} s"
        typer.echo(f"    {f.physics}.{f.name}: {f.minimum:.6g} to {f.maximum:.6g} {f.unit}{at}")
    for line in _mode_lines(report.result.modes):
        typer.echo(f"    {line}")
    for line in _boundary_lines(
        report.result.boundary_quantities, _asked(report.validation.model)
    ):
        typer.echo(f"    {line}")
    for line in _region_lines(report.result.region_quantities):
        typer.echo(f"    {line}")
    for line in _probe_lines(report.result.probes):
        typer.echo(f"    {line}")
    for line in _coupling_lines(report.result.info.get("coupling", ())):
        typer.echo(f"    {line}")
    for entry in report.result.info.get("nonlocal", ()):  # e.g. radiation enclosures, ADR 0022
        if entry.get("summary"):
            typer.echo(f"    {entry['physics']}: {entry['summary']}")
    if adaptive := report.result.info.get("adaptive"):  # ADR 0062
        first, last = adaptive["rounds"][0], adaptive["rounds"][-1]
        before, after = (r["estimated_relative_energy_error"] for r in (first, last))
        typer.echo(
            f"    adaptive mesh: {len(adaptive['rounds'])} mesh(es), {first['cells']} to "
            f"{last['cells']} cells, estimated relative error (energy norm) "
            f"{before:.3g} to {after:.3g} "
            f"(target {adaptive['target_energy_error']:g})"
        )
        if warning := adaptive.get("warning"):
            typer.echo(f"    warning: {warning}")
    for note in report.result.info.get("notes", ()):
        typer.echo(f"    note: {note}")
    for line in _range_lines(report.result.warnings):
        typer.echo(f"    warning: {line}")
    typer.echo(f"    results in {report.output_dir}")
    if written is not None:
        typer.echo(f"    report in {written}")


def _say_now(warning: str) -> None:
    """Print a warning while the run goes on, for who may want to stop it."""
    typer.echo(f"warning: {warning} (Ctrl+C stops the run)", err=True)


@app.command(name="sweep")
def sweep_command(
    model: Annotated[Path, typer.Argument(help="Model file (YAML) with a sweep block.")],
    output: Annotated[
        Path | None,
        typer.Option(
            "--output", "-o", help="Sweep folder (default: results/<model name> by the file)."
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
            help="Points solved at once, each a serial process with one core: keep it below "
            "the free cores (default 1: one after another).",
        ),
    ] = 1,
    restart: Annotated[
        bool, typer.Option("--restart", help="Solve every point again, even finished ones.")
    ] = False,
    progress: ProgressOption = None,
) -> None:
    """Solve a model at every point of its sweep block (ADR 0031).

    Every point is validated first, then solved as omphys run with the point's
    parameter values, in <output>/point_<i>; the scalar results (probes, boundary
    quantities, field ranges, modes) go to sweep.csv and sweep.json. Points
    finished by an earlier sweep of the same model are skipped, so an
    interrupted sweep resumes where it stopped. Under mpirun every point runs
    on all processes, one after another. With --progress jsonl, standard error
    also gets one JSON event per line.
    """
    quiet = _mpi_rank() != 0

    def echo_point(outcome: PointOutcome) -> None:
        if quiet:
            return
        values = ", ".join(f"{name} = {value}" for name, value in outcome.task.point.values)
        flag = "ok " if outcome.ok else "ERR"
        typer.echo(f"{flag} {outcome.task.folder.name} ({values}): {outcome.status}")
        for problem in outcome.problems:
            typer.echo("  " + problem.replace("\n", "\n  "), err=True)

    events = progress_stream(sys.stderr) if progress is not None else None
    report = sweep(
        model,
        output,
        materials or (),
        jobs=jobs,
        restart=restart,
        on_point=echo_point,
        progress=events,
    )
    if quiet:
        raise typer.Exit(code=0 if report.ok else 1)
    if report.problems:
        typer.echo(f"ERR {report.validation.origin}: {len(report.problems)} problem(s)", err=True)
        for problem in report.problems:
            typer.echo(_indented(problem), err=True)
        raise typer.Exit(code=1)
    counts = report.summary.get("counts", {})
    typer.echo(
        f"{'ok ' if report.ok else 'ERR'} {report.validation.origin}: {len(report.points)} "
        f"point(s): {counts.get('done', 0)} solved, {counts.get('skipped', 0)} finished "
        f"earlier, {counts.get('failed', 0)} failed"
    )
    for pattern in report.unmatched:
        typer.echo(f"    warning: results pattern {pattern!r} matched no result")
    for note in report.summary.get("notes", ()):
        typer.echo(f"    note: {note}")
    typer.echo(f"    summary in {report.output_dir}: sweep.csv, sweep.json")
    if not report.ok:
        raise typer.Exit(code=1)


app.command(name="uq")(uq_command)


@app.command(name="verify")
def verify_command(
    model: Annotated[Path, typer.Argument(help="Model file (YAML) with a verification block.")],
    materials: Annotated[
        list[Path] | None,
        typer.Option("--materials", "-m", help="Material library folder; repeat for more."),
    ] = None,
    per_term: Annotated[
        bool,
        typer.Option(
            "--per-term",
            help=(
                "Also verify each term of the equation alone (with diffusion) and each "
                "flux condition alone."
            ),
        ),
    ] = False,
) -> None:
    """Check the convergence rates of a physics with a manufactured solution (ADR 0026).

    Solves the physics named by the model's verification block on meshes with
    mesh.max_size halved at each level, with the source and boundary data that
    make the manufactured solution exact, and compares the L2 and H1 rates with
    p + 1 and p. With --per-term, the study is repeated for each term of the
    equation with only the diffusion beside it (the boundaries of flux
    conditions held at the manufactured solution), then for each flux
    condition with the diffusion alone, so a failure names the term or the
    condition.
    Exits with 1 when a rate falls short.
    """
    report = verify(model, materials or (), per_term=per_term)
    quiet = _mpi_rank() != 0
    origin = report.validation.origin
    if not report.solved:
        if not quiet:
            typer.echo(f"ERR {origin}: {len(report.problems)} problem(s)", err=True)
            for problem in report.problems:
                typer.echo(_indented(problem), err=True)
        raise typer.Exit(code=1)
    if quiet:
        raise typer.Exit(code=0 if report.ok else 1)
    verification = report.validation.verification
    assert verification is not None
    l2, h1 = report.expected
    flag = "ok " if report.ok else "ERR"
    typer.echo(
        f"{flag} {origin}: {verification.physics}.{verification.field}, "
        f"P{report.degree}, {len(report.levels)} meshes"
    )
    typer.echo(f"    {'max_size [m]':>12} {'unknowns':>10} {'L2 error':>12} {'H1 error':>12}")
    for level in report.levels:
        row = f"{level.max_size:>12.4g} {level.unknowns:>10d} {level.l2:>12.4e}"
        typer.echo(f"    {row} {level.h1:>12.4e}")
    typer.echo(f"    L2 rate {report.l2_rate:.2f} (expected {l2})")
    typer.echo(f"    H1 rate {report.h1_rate:.2f} (expected {h1})")
    parts = [("term", n, r) for n, r in report.terms]
    parts += [("condition", n, r) for n, r in report.conditions]
    for kind, name, part in parts:
        flag = "ok " if part.ok else "ERR"
        if part.solved:
            rates = f"L2 rate {part.l2_rate:.2f}, H1 rate {part.h1_rate:.2f}"
            typer.echo(f"{flag} {kind} {name}: {rates}")
        else:
            typer.echo(f"{flag} {kind} {name}: {'; '.join(str(p) for p in part.problems)}")
    if not report.ok:
        raise typer.Exit(code=1)


def report_of(folder: Path) -> Path | None:
    """Write the report of a results folder (``omphys run --report``); its path, if written."""
    outcome = report(folder)
    return outcome.written.path if outcome.written is not None else None


@app.command(name="report")
def report_command(
    target: Annotated[
        Path, typer.Argument(help="Results folder of omphys run, or its manifest.json.")
    ],
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            "-o",
            help="Report file; .html gives HTML (default: report.md in the results folder).",
        ),
    ] = None,
    as_html: Annotated[
        bool,
        typer.Option("--html", help="Write report.html instead of report.md (the default name)."),
    ] = False,
    plots: Annotated[
        bool,
        typer.Option(
            "--plots/--no-plots",
            help="Draw probes and region series (PNG; needs matplotlib, skipped without it).",
        ),
    ] = True,
) -> None:
    """Write a report of a run from its manifest, without solving again (ADR 0047).

    The report says what was solved and what came out: the model, versions and
    times, parameters, mesh and geometry, each physics, the solver statistics
    (Newton, time steps, coupled solves), field ranges, modes, boundary and
    region quantities, probes, warnings and notes, and the files. With
    matplotlib installed, the probe and region series are plotted: inside an HTML
    report, which is a single file, or next to a Markdown one (<report>_plots/).
    """
    outcome = report(target, output, html=as_html, plots=plots)
    if outcome.written is None:
        for problem in outcome.problems:
            typer.echo(f"ERR {problem}", err=True)
        raise typer.Exit(code=1)
    written = outcome.written
    pictures = f", {len(written.plots)} plot(s)" if written.plots else ""
    typer.echo(f"ok  {written.path}{pictures}")
    for note in written.notes:
        typer.echo(f"    note: {note}")


@app.command(name="bench")
def bench_command(
    modules: Annotated[
        list[str] | None,
        typer.Argument(help="Modules whose benchmarks to run (default: every module)."),
    ] = None,
    files: Annotated[
        list[Path] | None,
        typer.Option(
            "--file",
            help="A benchmark declaration file (e.g. benchmarks/validation/benchmarks.yaml); "
            "repeat for more.",
        ),
    ] = None,
    listing: Annotated[
        bool, typer.Option("--list", help="List the cases without running them.")
    ] = False,
    quick: Annotated[
        bool, typer.Option("--quick", help="Only the cases marked quick (seconds each).")
    ] = False,
    output: Annotated[
        Path,
        typer.Option("--output", "-o", help="Folder for the runs, <output>/<module>/<case>."),
    ] = Path("omphys-bench"),
) -> None:
    """Run the benchmarks the modules declare and check them (ADR 0047, RF-11).

    A run case is solved as omphys run and each check compares a manifest value
    (probe, boundary or region quantity, field range, mode) with its reference
    within a tolerance; a convergence case runs omphys verify and checks the
    rates. A case whose data is not distributed (a missing required or
    reference file) is skipped, never failed. Prints PASS, FAIL or SKIP per
    case, with the measured value, the reference and the tolerance of each
    check; exits with 1 when a case fails.
    """
    names = modules or []
    if listing:
        found = benchmarks(names, files=files or ())
        _echo_listing(found)
        if not found.ok:
            raise typer.Exit(code=1)
        return
    quiet = _mpi_rank() != 0

    def echo_case(outcome: CaseOutcome) -> None:
        if not quiet:
            for line in _case_lines(outcome):
                typer.echo(line)

    result = bench(names, files=files or (), output_dir=output, quick=quick, on_case=echo_case)
    if not quiet:
        for problem in result.problems:
            typer.echo(_indented(problem, "ERR "), err=True)
        typer.echo(
            f"{len(result.outcomes)} case(s): {result.count(Verdict.PASSED)} passed, "
            f"{result.count(Verdict.FAILED)} failed, {result.count(Verdict.SKIPPED)} skipped"
        )
    if not result.ok:
        raise typer.Exit(code=1)


def _echo_listing(found: BenchReport) -> None:
    """Print each suite's cases: name, kind, quick, checks and description."""
    for suite in found.suites:
        typer.echo(f"{suite.name} ({suite.file})")
        for case in suite.cases:
            quick = "quick" if case.quick else "     "
            what = f"{len(case.checks)} check(s)" if case.checks else "L2/H1 rates"
            text = f"  {case.name:<28} {case.kind.value:<11} {quick} {what:<12}"
            typer.echo(f"{text} {case.description}".rstrip())
    for problem in found.problems:
        typer.echo(_indented(problem, "ERR "), err=True)


_FLAGS = {Verdict.PASSED: "PASS", Verdict.FAILED: "FAIL", Verdict.SKIPPED: "SKIP"}


def _case_lines(outcome: CaseOutcome) -> list[str]:
    """``PASS heat/steel_wall (2.1 s)``, then one line per check."""
    flag = _FLAGS[outcome.verdict]
    head = f"{flag} {outcome.suite}/{outcome.case.name}"
    if outcome.verdict is not Verdict.SKIPPED:
        head += f" ({outcome.elapsed_s:.1f} s)"
    if outcome.reason:
        head += f": {outcome.reason}"
    return [head, *(f"     {_check_line(c)}" for c in outcome.checks)]


def _check_line(check: CheckOutcome) -> str:
    """``ok   T_face: 427.924 K, reference 427.924 K +- 1e-06 K (difference 3e-10 K)``."""
    flag = "ok  " if check.verdict is Verdict.PASSED else "ERR "
    if check.measured is None or check.expected is None or check.bound is None:
        return f"{flag}{check.name}: {check.message}"
    unit = f" {check.unit}" if check.unit else ""
    if check.name.endswith(" rate"):
        return (
            f"{flag}{check.name}: {check.measured:.3f}, expected {check.expected:g} "
            f"(at least {check.expected - check.bound:g})"
        )
    difference = check.measured - check.expected
    return (
        f"{flag}{check.name}: {check.measured:.10g}{unit}, reference {check.expected:.10g}{unit} "
        f"+- {check.bound:.3g}{unit} (difference {difference:.3g}{unit})"
    )


def _mode_lines(modes: Iterable[ModeSummary]) -> list[str]:
    """One line per eigenvalue step and physics: frequencies, decay rates or load factors."""
    groups: dict[tuple[str, int, str, str], list[ModeSummary]] = {}
    for mode in modes:
        groups.setdefault((mode.study, mode.step, mode.physics, mode.kind), []).append(mode)
    lines = []
    for (study, step, physics, kind), found in groups.items():
        if kind == "eigenfrequency" and any(m.root is not None for m in found):
            values = ", ".join(_damped(m) for m in found)
            lines.append(f"{physics}: damped modes (study {study}, step {step}): {values}")
            lines.extend(_modal_mass_lines(f"{physics}: effective mass", study, step, found))
        elif kind == "eigenfrequency":
            values = ", ".join(
                f"0 ({m.flag})"
                if m.zero
                else "unstable"
                if m.frequency is None
                else f"{m.frequency:.6g}"
                for m in found
            )
            lines.append(
                f"{physics}: natural frequencies (study {study}, step {step}): {values} Hz"
            )
            lines.extend(_modal_mass_lines(f"{physics}: effective mass", study, step, found))
        elif kind == "buckling":
            values = ", ".join(
                f"{m.eigenvalue:.6g}" + (" (reversed)" if m.flag else "") for m in found
            )
            lines.append(
                f"{physics}: buckling load factors (study {study}, step {step}): {values}"
            )
        else:
            values = ", ".join(
                "0" if m.zero else f"{m.eigenvalue:.6g}{_carried(m)}" for m in found
            )
            lines.append(f"{physics}: decay rates (study {study}, step {step}): {values} 1/s")
        lines.extend(_mode_quantity_lines(physics, study, step, found))
    return lines


def _mode_quantity_lines(
    physics: str, study: str, step: int, modes: Sequence[ModeSummary]
) -> list[str]:
    """One line per quantity the physics reports of its modes; ``-`` for a mode without it."""
    units = {q.name: q.unit for m in modes for q in m.quantities}
    lines = []
    for name, unit in units.items():
        known = [next((q.value for q in m.quantities if q.name == name), None) for m in modes]
        values = ", ".join("-" if value is None else f"{value:.6g}" for value in known)
        lines.append(f"{physics}: {name} (study {study}, step {step}): {values} {unit}".rstrip())
    return lines


def _damped(mode: ModeSummary) -> str:
    """Return the damped frequency and the damping ratio of a mode, or its rate, and its flag."""
    assert mode.root is not None
    if mode.zero:
        return f"0 ({mode.flag})"
    if mode.root.imag:
        what = f"{mode.damped_frequency:.6g} Hz (damping ratio {mode.damping_ratio:.4g}"
    else:
        what = f"no oscillation ({mode.root.real:.6g} 1/s"
    return f"{what}{f', {mode.flag}' if mode.flag else ''})"


def _carried(mode: ModeSummary) -> str:
    """Return what to add to the decay rate of a mode of a field carried by a flow."""
    what = [f"oscillates at {mode.oscillation_frequency:.4g} Hz"] if mode.imaginary else []
    if mode.flag == "sensitive":
        what.append("sensitive")
    return f" ({', '.join(what)})" if what else ""


def _modal_mass_lines(
    title: str, study: str, step: int, modes: Sequence[ModeSummary]
) -> list[str]:
    """One line per direction: each mode's effective mass, as a share of the total mass."""
    if any(m.modal_mass_note for m in modes):
        return [f"{title} (study {study}, step {step}): not available (see the note)"]
    masses = [m.modal_mass for m in modes if m.modal_mass is not None]
    if not masses or not masses[0].total:
        return []
    total, unit = masses[0].total, masses[0].unit
    lines = []
    for index, direction in enumerate(masses[0].directions):
        shares = [100 * m.effective[index] / total for m in masses]
        lines.append(
            f"{title} along {direction} (study {study}, step {step}): "
            f"{', '.join(f'{s:.2f}' for s in shares)} % of {total:.6g} {unit}; "
            f"together {math.fsum(shares):.2f} %"
        )
    return lines


def _sides(quantity: BoundaryQuantity) -> str:
    """`` (from A into B)`` for a quantity on an interface, empty on an outer boundary."""
    if quantity.sides is None:
        return ""
    leaves, enters = quantity.sides
    return f" (from {leaves} into {enters})"


def _asked(model: SimulationModel | None) -> frozenset[str]:
    """Names of the boundary integrals that the model asks for (ADR 0093)."""
    return frozenset(
        () if model is None else (str(i.name) for i in model.output.boundary_integrals)
    )


def _boundary_lines(
    quantities: Iterable[BoundaryQuantity], asked: Collection[str] = ()
) -> list[str]:
    """Lines with each quantity integrated over a boundary; the step is named when it matters.

    Those ``asked`` for by the user are on a boundary, the others flow through it.
    """
    quantities = tuple(quantities)
    steps = {(q.study, q.step) for q in quantities}
    lines = []
    for q in quantities:
        where = f" ({q.study}, step {q.step})" if len(steps) > 1 else ""
        at = "" if q.time is None else f" at t = {q.time:g} s"
        if q.boundary is None:
            place = "in total"
        else:
            place = f"{'on' if q.name in asked else 'through'} {q.boundary}{_sides(q)}"
        lines.append(f"{q.physics}.{q.name} {place}: {q.value:.6g} {q.unit}{at}{where}")
    return lines


def _region_lines(quantities: Iterable[RegionQuantity]) -> list[str]:
    """Lines with each quantity integrated over a region, or in total; the step when it matters."""
    quantities = tuple(quantities)
    steps = {(q.study, q.step) for q in quantities}
    lines = []
    for q in quantities:
        where = f" ({q.study}, step {q.step})" if len(steps) > 1 else ""
        at = "" if q.time is None else f" at t = {q.time:g} s"
        place = "in total" if q.region is None else f"in {q.region}"
        lines.append(f"{q.physics}.{q.name} {place}: {q.value:.6g} {q.unit}{at}{where}")
    return lines


def _coupling_lines(entries: Iterable[Mapping[str, Any]]) -> list[str]:
    """Lines on each coupled solve (ADR 0018): groups, settings, iterations and quantities."""
    lines = []
    for e in entries:
        groups = ", then ".join(" + ".join(group) for group in e["groups"])
        settings = f"tolerance {e['tolerance']:g}, at most {e['max_iterations']} iterations"
        if "relaxation" in e:  # segregated; monolithic is one Newton's method per group
            settings += f", relaxation {e['relaxation']:g}"
        if "acceleration" in e:
            settings += f", {e['acceleration']} acceleration"
        line = f"coupling ({e['study']}, step {e['step']}): {groups}; {e['strategy']} ({settings})"
        if e.get("iterations"):
            residuals = ", ".join(f"{k} {v:.3g}" for k, v in e.get("residuals", {}).items())
            line += (
                f": {e['iterations']} iteration(s) in {e['solves']} solve(s), at most "
                f"{e['max_iterations_per_solve']} per solve; last residuals {residuals}"
            )
        linear = e.get("linear_solver", {})
        if linear.get("type", "direct") != "direct" and linear.get("newton_iterations"):
            kind = linear["type"]
            if "fieldsplit_type" in linear:
                kind += f" {linear['fieldsplit_type']}"
            line += (
                f"; linear solver {kind}: {linear['linear_iterations']} iteration(s), "
                f"{linear['linear_iterations_per_newton']:g} per Newton iteration"
            )
        lines.append(line)
        for q in e.get("quantities", ()):
            kind = "boundary" if "boundary" in q else "region"
            where = "total" if q[kind] is None else f"{kind} {q[kind]}"
            lines.append(f"{q['coupling']}.{q['name']} ({where}): {q['value']:.6g} {q['unit']}")
    return lines


def _range_lines(warnings: Iterable[RangeWarning | PropertyWarning]) -> list[str]:
    """Lines with each range left and property below its bound; the step when it matters."""
    warnings = tuple(warnings)
    many = len({(w.study, w.step) for w in warnings}) > 1
    return [warning_text(w) if many else warning_said(w) for w in warnings]


def _probe_lines(probes: Iterable[ProbeSummary]) -> list[str]:
    """Lines with each field on each probe at the last instant; the step named when it matters.

    A vector field shows every component by name (``x 0.1, y -0.2 m``).
    """
    probes = tuple(probes)
    steps = {(p.study, p.step) for p in probes}
    lines = []
    for p in probes:
        where = f" ({p.study}, step {p.step})" if len(steps) > 1 else ""
        at = "" if p.time is None else f" at t = {p.time:g} s"
        if p.components and p.kind == "point":
            value = ", ".join(f"{name} {low:.6g}" for name, low, _ in p.components)
            value += f" {p.unit}"
        elif p.components:
            value = ", ".join(
                f"{name} {low:.6g} to {high:.6g}" for name, low, high in p.components
            )
            value += f" {p.unit} ({p.points} points)"
        elif p.kind == "point":
            value = f"{p.minimum:.6g} {p.unit}"
        else:
            value = f"{p.minimum:.6g} to {p.maximum:.6g} {p.unit} ({p.points} points)"
        lines.append(f"{p.physics}.{p.field} at probe {p.probe}: {value}{at}{where}")
    return lines


def _size(entry: Mapping[str, Any]) -> str:
    """Area or length of the facets of an entry of the mapping, if it has one."""
    for key, unit in (("area_m2", "m^2"), ("length_m", "m")):
        if key in entry:
            return f", {entry[key]:.4g} {unit}"
    return ""


def _mapping_lines(report: Mapping[str, Any]) -> list[str]:
    """Lines saying what became each region, boundary and interface (ADR 0020)."""
    lines = _mapping_lines_of_source(report)
    for name, entry in report.get("interfaces", {}).items():
        first, second = entry["between"]
        lines.append(
            f"interface {name}: {entry['facets']} facet(s){_size(entry)}, "
            f"from {first} into {second}"
        )
    return lines


def _mapping_lines_of_source(report: Mapping[str, Any]) -> list[str]:
    """Say which CAD solids and faces, or mesh groups, became each region and boundary."""
    if report.get("source") == "mesh":
        lines = [
            f"region {name}: {entry['cells']} cell(s) (groups {', '.join(entry['groups'])})"
            for name, entry in report.get("regions", {}).items()
        ]
        for name, entry in report.get("boundaries", {}).items():
            how = f"groups {', '.join(entry['groups'])}" if "groups" in entry else "by place"
            lines.append(f"boundary {name}: {entry['facets']} facet(s){_size(entry)} ({how})")
            if entry.get("between_regions_left_out"):
                lines.append(
                    f"  {entry['between_regions_left_out']} facet(s) between regions in its box "
                    "are not part of it"
                )
        if report.get("unselected_outer_facets"):
            lines.append(
                f"{report['unselected_outer_facets']} outer facet(s) without a boundary: "
                "natural condition"
            )
        if report.get("skipped"):
            skipped = ", ".join(f"{name} ({n})" for name, n in report["skipped"].items())
            lines.append(f"not read, as not part of the mesh: {skipped}")
        if "note" in report:
            lines.append(str(report["note"]))
        return lines
    if report.get("source") != "cad":
        return []
    planar = "unselected_outer_edges" in report  # a 2D section: faces and edges
    top, side = ("face", "edge") if planar else ("solid", "face")
    size_key, size_unit = ("length_m", "m") if planar else ("area_m2", "m^2")
    lines = []
    for name, entry in report.get("regions", {}).items():
        cad = ", ".join(entry["cad_names"]) or "unnamed"
        lines.append(f"region {name}: {entry[f'{top}s']} {top}(s) ({cad})")
    for name, entry in report.get("boundaries", {}).items():
        size = f"{entry[size_key]:.4g} {size_unit}"
        lines.append(f"boundary {name}: {entry[f'{side}s']} {side}(s), {size}")
    free = report.get(f"unselected_outer_{side}s", 0)
    if free:
        lines.append(f"{free} outer {side}(s) without a boundary: natural condition")
    if report.get("cells"):
        cells = ", ".join(f"{name} = {cell['value']}" for name, cell in report["cells"].items())
        program = report.get("recomputed_with")
        lines.append(f"cells: {cells}{f'; recomputed by FreeCAD {program}' if program else ''}")
    if report.get("solids_not_used"):  # of a FreeCAD document (ADR 0067)
        lines.append(f"not in the model: {', '.join(report['solids_not_used'])}")
    if "note" in report:
        lines.append(str(report["note"]))
    return lines


app.command(name="fluid")(fluid_command)


@app.command()
def cad(
    path: Annotated[
        Path,
        typer.Argument(
            help="CAD file (STEP, IGES, BREP, STL) or mesh file (.msh, .inp, .bdf, .nas, "
            ".vtk, .vtu, .xdmf)."
        ),
    ],
    unit: Annotated[
        str | None,
        typer.Option("--unit", "-u", help="Length unit of a BREP or STL file, e.g. mm."),
    ] = None,
    cell_data: Annotated[
        str | None,
        typer.Option(
            "--cell-data", help="Cell array of a VTK or XDMF file that numbers its groups."
        ),
    ] = None,
) -> None:
    """List a CAD file's solids and faces (2D: faces and edges), in m, or a mesh's groups."""
    if path.suffix.lower() in MESH_SUFFIXES:
        _list_groups(path, cell_data)
        return
    try:
        entities = cad_entities(path, unit)
    except SimulationError as error:
        typer.echo(f"ERR {path}: {error}", err=True)
        raise typer.Exit(code=1) from error
    sections = ((3, "Solids", "m^3"), (2, "Faces", "m^2"), (1, "Edges", "m"))
    for dim, title, unit_name in sections:
        listed = [e for e in entities if e.dim == dim]
        if not listed:
            continue
        typer.echo(f"{title} ({len(listed)}):")
        for e in listed:
            low = ", ".join(f"{v:.6g}" for v in e.low)
            high = ", ".join(f"{v:.6g}" for v in e.high)
            name = e.name or "-"
            size = f"{e.size:<12.6g} {unit_name}"
            shared = f"  between {' and '.join(e.between)}" if e.between else ""
            typer.echo(f"  #{e.tag:<4} {name:<20} {size}  [{low}] to [{high}]{shared}")


def _list_groups(path: Path, cell_data: str | None) -> None:
    """Print the named groups of a mesh file."""
    try:
        groups = mesh_groups(path, cell_data)
    except SimulationError as error:
        typer.echo(f"ERR {path}: {error}", err=True)
        raise typer.Exit(code=1) from error
    kinds = {3: "volume", 2: "surface", 1: "curve", 0: "point"}
    typer.echo(f"Physical groups ({len(groups)}):")
    for g in groups:
        name = g.name or "-"
        typer.echo(f"  {kinds[g.dim]:<8} #{g.tag:<4} {name:<20} {g.elements} element(s)")


@app.command(name="mesh")
def mesh_command(
    model: Annotated[Path, typer.Argument(help="Model file (YAML).")],
    preview_file: Annotated[
        Path | None,
        typer.Option(
            "--preview",
            "-p",
            help="Write a coarse tessellation of the geometry with the solver's region, "
            "boundary and interface tags to this .vtu file (needs Gmsh only).",
        ),
    ] = None,
    materials: Annotated[
        list[Path] | None,
        typer.Option("--materials", "-m", help="Material library folder; repeat for more."),
    ] = None,
    settings: SetOption = None,
    geometry_only: Annotated[
        bool,
        typer.Option(
            "--geometry-only",
            "-g",
            help="Check and build only the geometry and mesh blocks: materials, physics and "
            "studies may be missing or wrong (a model being written).",
        ),
    ] = False,
    quality: Annotated[
        bool,
        typer.Option(
            "--quality",
            "-q",
            help="Mesh the geometry fully, as omphys run does, and print the quality of the "
            "cells: SICN and gamma, per region, and the worst cells (RF-04; needs Gmsh only).",
        ),
    ] = False,
) -> None:
    """Build a model's geometry with the names the solver uses, without solving (ADR 0036)."""
    if preview_file is None and not quality:
        typer.echo("ERR give --preview out.vtu, --quality or both", err=True)
        raise typer.Exit(code=1)
    if quality:
        _echo_quality(model, materials, settings)
    if preview_file is None:
        return
    report = _guarded(
        lambda: preview(
            model,
            preview_file,
            materials or (),
            parameters=_settings(settings),
            geometry_only=geometry_only,
        )
    )
    if not report.ok or report.preview is None:
        typer.echo(f"ERR {model}: {len(report.problems)} problem(s)", err=True)
        for problem in report.problems:
            typer.echo(_indented(problem), err=True)
        raise typer.Exit(code=1)
    shown = report.preview
    typer.echo(
        f"ok  {model}: {len(shown.cells)} cell(s), {len(shown.points)} point(s) "
        f"written to {report.output}"
    )
    _echo_warnings(report.validation.warnings, err=True)
    sections = (
        ("region", "Regions", shown.region_tags),
        ("boundary", "Boundaries", shown.boundary_tags),
        ("interface", "Interfaces", shown.interface_tags),
    )
    for kind, title, tags in sections:
        counts = shown.names(kind)
        if not counts:
            continue
        typer.echo(f"{title}:")
        for name, count in counts.items():
            typer.echo(f"  {kind} {tags[name]:<4} {name:<20} {count} cell(s)")


def _echo_quality(model: Path, materials: list[Path] | None, settings: list[str] | None) -> None:
    """Print the quality report of ``omphys mesh --quality``; exit 1 if it cannot be built."""
    measured = _guarded(
        lambda: mesh_quality(model, materials or (), parameters=_settings(settings))
    )
    if not measured.ok:
        typer.echo(f"ERR {model}: {len(measured.problems)} problem(s)", err=True)
        for problem in measured.problems:
            typer.echo(_indented(problem), err=True)
        raise typer.Exit(code=1)
    lines = quality_lines(measured.quality)
    typer.echo(f"ok  {model}: " + ("mesh quality" if lines else "1D mesh: no quality measure"))
    if sizes := level_summary(measured.quality):
        typer.echo(f"    {sizes}")
    if useless := cut_warning(measured.quality):
        typer.echo(f"    warning: {useless}")
    if limited := level_warning(measured.quality):
        typer.echo(f"    warning: {limited}")
    for line in lines:
        typer.echo(f"    {line}")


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
    modules: Annotated[
        bool,
        typer.Option(
            "--modules",
            help=(
                "Complete the schema with the installed modules: conditions, sources, options, "
                "parameters with units, couplings and geometry sources (ADR 0036)."
            ),
        ),
    ] = False,
    progress: Annotated[
        bool,
        typer.Option(
            "--progress",
            help="Print instead the JSON Schema of a line of --progress jsonl (ADR 0036).",
        ),
    ] = False,
) -> None:
    """Print the JSON Schema of model files, for editor autocompletion."""
    document = progress_json_schema() if progress else model_schema(modules=modules)
    text = json.dumps(document, indent=2)
    if output is None:
        typer.echo(text)
    else:
        output.write_text(text + "\n", encoding="utf-8")


engine_file_app = typer.Typer(
    name="engine-file",
    help="The engine file through which the FreeCAD add-on finds Omphys (ADR 0030).",
    no_args_is_help=True,
)
app.add_typer(engine_file_app)


@engine_file_app.command(name="path")
def engine_file_path() -> None:
    """Print where the engine file lives on this system."""
    typer.echo(str(engine_file.default_path()))


@engine_file_app.command(name="write")
def engine_file_write(
    mode: Annotated[
        str, typer.Option("--mode", help="How FreeCAD reaches this engine: native, wsl, docker.")
    ],
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            "-o",
            help="Where to write; by default this system's place (`omphys engine-file path`). "
            "Required in wsl mode: the Windows %APPDATA%\\Omphys\\engine.json seen from WSL.",
        ),
    ] = None,
    omphys: Annotated[
        str | None,
        typer.Option(help="The omphys command; by default this one's absolute path."),
    ] = None,
    gmsh: Annotated[
        str | None,
        typer.Option(help="The engine's Gmsh; by default the one next to this omphys."),
    ] = None,
    wsl_distribution: Annotated[str, typer.Option(help="The WSL distribution (wsl mode).")] = "",
    docker_image: Annotated[str, typer.Option(help="The Docker image (docker mode).")] = "",
    version: Annotated[
        str | None, typer.Option(help="The Omphys version; by default this one's.")
    ] = None,
) -> None:
    """Write the engine file for the FreeCAD add-on; installers call this (ADR 0030, §3).

    In ``native`` and ``wsl`` mode this ``omphys`` is the engine, so its own
    absolute path, and the Gmsh next to it, are the defaults; in ``docker``
    mode the defaults are the names inside the image.
    """
    local = mode in ("native", "wsl")

    def program(given: str | None, name: str) -> str:
        if given is not None:
            return given
        return engine_file.find_program(name) if local else name

    try:
        if mode == "wsl" and output is None:
            msg = (
                "wsl mode needs --output: the add-on runs on Windows and reads "
                "%APPDATA%\\Omphys\\engine.json "
                "(e.g. /mnt/c/Users/<you>/AppData/Roaming/Omphys/engine.json)"
            )
            raise engine_file.EngineFileError(msg)
        record = engine_file.EngineFile(
            mode=mode,
            version=__version__ if version is None else version,
            omphys=program(omphys, "omphys"),
            gmsh=program(gmsh, "gmsh"),
            wsl_distribution=wsl_distribution,
            docker_image=docker_image,
        )
        written = engine_file.write(record, output)
    except (engine_file.EngineFileError, OSError) as error:
        typer.echo(f"ERR {error}", err=True)
        raise typer.Exit(code=1) from error
    typer.echo(f"ok  {written}")
