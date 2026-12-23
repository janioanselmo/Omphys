"""Use case: sample uncertain parameters, solve them as a sweep, compute indices (ADR 0058)."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from omphys.application.dto.convert import Problem
from omphys.application.dto.parameters import resolve_parameters
from omphys.application.dto.uq import StudyDoc, read_study_file, to_study
from omphys.application.ports.documents import DocumentError, DocumentReader, SourceDocument
from omphys.application.ports.progress import NullProgress, ProgressReporter
from omphys.application.ports.sensitivity import (
    SensitivityEngine,
    SensitivityIndex,
    SensitivityUnavailableError,
)
from omphys.application.ports.simulation import ManifestWriter
from omphys.application.ports.sweep import TableWriter
from omphys.application.use_cases.run_model import RESULTS_FOLDER, problem_event
from omphys.application.use_cases.sweep_model import SweepReport
from omphys.domain.shared import si_symbol
from omphys.domain.sweep import FailedSamples, Method, SensitivityStudy, Sweep

UQ_JSON = "uq.json"
UQ_CSV = "uq.csv"
CSV_HEADER = (
    "result",
    "result_unit",
    "index",
    "parameter",
    "with",
    "value",
    "half_width",
    "samples_used",
)

_CONSTANT = 1e-10
"""A result whose spread is below this fraction of its size is taken as constant (round-off)."""

SweepSolver = Callable[[Path, Path, Sweep, ProgressReporter], SweepReport]
"""Solves a sweep of a model: model file, folder, points, progress."""


@dataclass(frozen=True, slots=True)
class SensitivityReport:
    """Result of :func:`sensitivity_study`.

    Parameters
    ----------
    origin : str
        The study file.
    problems : tuple of Problem, optional
        Why the study has no (complete) indices.
    warnings : tuple of str, optional
        Results without indices, blocks left out, patterns that matched nothing.
    output_dir : Path or None, optional
        The study's folder: ``uq.json``, ``uq.csv`` and the files of the sweep.
    indices : mapping of str to tuple of SensitivityIndex, optional
        The indices by result.
    sweep : SweepReport or None, optional
        The runs, once started.
    summary : dict, optional
        The content of ``uq.json``.
    """

    origin: str
    problems: tuple[Problem, ...] = ()
    warnings: tuple[str, ...] = ()
    output_dir: Path | None = None
    indices: Mapping[str, tuple[SensitivityIndex, ...]] = field(default_factory=dict)
    sweep: SweepReport | None = None
    summary: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """Whether indices were computed without a problem."""
        return bool(self.indices) and not self.problems


class _UntilDone:
    """Passes events on, except the sweep's ``done``: the study sends its own, last."""

    def __init__(self, inner: ProgressReporter) -> None:
        self._inner = inner

    def emit(self, event: str, data: Mapping[str, Any]) -> None:
        if event != "done":
            self._inner.emit(event, data)


def sensitivity_study(
    path: Path,
    output_dir: Path | None,
    *,
    reader: DocumentReader,
    engine: SensitivityEngine,
    solve: SweepSolver,
    manifest_writer: ManifestWriter,
    table_writer: TableWriter,
    core_version: str,
    progress: ProgressReporter | None = None,
) -> SensitivityReport:
    """Run a sensitivity study: sample, solve every sample as a sweep, analyse the results.

    Parameters
    ----------
    path : Path
        The study file.
    output_dir : Path or None
        The study's folder; ``None``: ``results/<name of the study file>`` next to it.
    reader : DocumentReader
        Reads the study and the model.
    engine : SensitivityEngine
        Draws the design and computes the indices.
    solve : callable
        Solves the points (in practice
        :func:`~omphys.application.use_cases.sweep_model.sweep_model`), with
        its resuming, tables and progress.
    manifest_writer, table_writer
        Write ``uq.json`` and ``uq.csv``.
    core_version : str
        Recorded in ``uq.json``.
    progress : ProgressReporter, optional
        Receives the events of the sweep, with one ``done`` at the end of the study.

    Returns
    -------
    SensitivityReport
        The indices, or every problem found.
    """
    events = progress if progress is not None else NullProgress()
    folder = output_dir if output_dir is not None else path.parent / RESULTS_FOLDER / path.stem
    report = _run(
        path, folder, reader, engine, solve, manifest_writer, table_writer, core_version, events
    )
    if report.sweep is None:
        events.emit("start", {"file": str(path)})
    if report.sweep is None or not report.sweep.problems:  # else the sweep reported them
        for problem in report.problems:
            events.emit("error", problem_event(problem))
    events.emit(
        "done",
        {
            "ok": report.ok,
            "output_dir": None if report.output_dir is None else str(report.output_dir),
            "summary": str(folder / UQ_JSON) if report.summary else None,
        },
    )
    return report


def _run(
    path: Path,
    folder: Path,
    reader: DocumentReader,
    engine: SensitivityEngine,
    solve: SweepSolver,
    manifest_writer: ManifestWriter,
    table_writer: TableWriter,
    core_version: str,
    events: ProgressReporter,
) -> SensitivityReport:
    origin = str(path)
    try:
        source = reader.read(path)
    except DocumentError as error:
        return SensitivityReport(origin, (_unreadable(error, origin),))
    file, problems = read_study_file(source.data, path.parent)
    if file is None:
        return SensitivityReport(origin, _located(problems, source))
    try:
        model = reader.read(file.model)
    except DocumentError as error:
        return SensitivityReport(origin, (_unreadable(error, str(file.model)),))
    resolution = resolve_parameters(model.data)
    if resolution.problems:
        return SensitivityReport(origin, _located(resolution.problems, model))
    study, problems = to_study(file.document, {p.name: p.value for p in resolution.declared})
    if study is None:
        return SensitivityReport(origin, _located(problems, source))
    try:
        library = engine.version()
        design = engine.design(study)
    except SensitivityUnavailableError as error:
        return SensitivityReport(origin, (Problem(str(error)),))
    runs = solve(file.model, folder, study.sweep(design), _UntilDone(events))
    if runs.problems or not runs.points:
        return SensitivityReport(origin, runs.problems, output_dir=folder, sweep=runs)
    indices, entries, warnings, wrong = _analyse(study, design, runs, engine)
    warnings = [
        *(f"results pattern {p!r} matched no result" for p in runs.unmatched),
        *warnings,
    ]
    summary = {
        "omphys_version": core_version,
        "library": library,
        "study": {"file": origin, **_describe(study, file.document)},
        "model": runs.summary.get("model", {}),
        "runs": {
            "size": study.size,
            "block": study.block,
            "counts": runs.summary.get("counts", {}),
        },
        "results": entries,
        "warnings": warnings,
        "problems": wrong,
    }
    manifest_writer.write(folder / UQ_JSON, summary)
    table_writer.write(folder / UQ_CSV, CSV_HEADER, _rows(indices, entries))
    return SensitivityReport(
        origin,
        tuple(Problem(message) for message in wrong),
        tuple(warnings),
        folder,
        indices,
        runs,
        summary,
    )


def _unreadable(error: DocumentError, origin: str) -> Problem:
    return Problem(error.message, error.location, error.line, origin, column=error.column)


def _located(problems: Sequence[Problem], document: SourceDocument) -> tuple[Problem, ...]:
    return tuple(
        replace(p, line=document.line_of(p.location), origin=document.origin) for p in problems
    )


def _describe(study: SensitivityStudy, document: StudyDoc) -> dict[str, Any]:
    """Everything needed to repeat the study, with the distributions in SI."""
    options: dict[str, Any] = (
        {"second_order": study.second_order}
        if study.method is Method.SOBOL
        else {"levels": study.levels}
    )
    return {
        "method": study.method.value,
        "samples": study.samples,
        "seed": study.seed,
        **options,
        "confidence": study.confidence,
        "resamples": study.resamples,
        "failed_samples": study.failed.value,
        "parameters": {
            i.name: {
                "type": document.parameters[i.name].type,
                **{
                    key: {"value": value.si_value, "unit": si_symbol(value.si_unit)}
                    for key, value in i.distribution.quantities.items()
                },
            }
            for i in study.inputs
        },
    }


def _analyse(
    study: SensitivityStudy,
    design: Sequence[Sequence[float]],
    runs: SweepReport,
    engine: SensitivityEngine,
) -> tuple[dict[str, tuple[SensitivityIndex, ...]], dict[str, Any], list[str], list[str]]:
    """Return the indices by result, the ``results`` of ``uq.json``, warnings and problems."""
    indices: dict[str, tuple[SensitivityIndex, ...]] = {}
    entries: dict[str, Any] = {}
    warnings: list[str] = []
    problems: list[str] = []
    failed = [p for p in runs.points if not p.ok]
    if failed:
        message = (
            f"{len(failed)} of {study.size} samples failed (the first: "
            f"{failed[0].task.folder.name}); they are tried again when the study is run again"
        )
        if study.failed is FailedSamples.STOP:
            hint = "or set failed_samples: drop to leave out their blocks"
            return {}, {}, [], [f"no indices: {message}, {hint}"]
        warnings.append(message)
    points = runs.summary["points"]
    for name, unit in runs.summary["columns"].items():
        values = [_finite(p["results"].get(name, {}).get("value")) for p in points]
        blocks = [
            range(start, start + study.block)
            for start in range(0, study.size, study.block)
            if None not in values[start : start + study.block]
        ]
        entry: dict[str, Any] = {"unit": unit, "samples_used": len(blocks)}
        entries[name] = entry
        lost = study.samples - len(blocks)
        if lost and (study.failed is FailedSamples.STOP or len(blocks) < 2):
            entry["status"] = "incomplete"
            warnings.append(f"{name}: no indices, {lost} of {study.samples} blocks lack a value")
            continue
        if lost:
            warnings.append(
                f"{name}: {lost} of {study.samples} blocks left out; the samples no longer "
                "cover the distributions evenly, so the indices may be biased"
            )
        rows = [row for block in blocks for row in block]
        used = [value for row in rows if (value := values[row]) is not None]
        if max(used) - min(used) <= _CONSTANT * max(map(abs, used)):
            entry["status"] = "constant"
            continue
        indices[name] = engine.analyse(study, [design[row] for row in rows], used)
        entry["status"] = "ok"
        entry["indices"] = [
            {
                "index": i.name,
                "parameter": i.parameter,
                **({"with": i.other} if i.other else {}),
                "value": i.value,
                **({"half_width": i.half_width} if i.half_width is not None else {}),
            }
            for i in indices[name]
        ]
    if not indices:
        problems.append("no indices: no result varies over the samples and has all its values")
    return indices, entries, warnings, problems


def _finite(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and math.isfinite(value) else None


def _rows(
    indices: Mapping[str, tuple[SensitivityIndex, ...]], entries: Mapping[str, Any]
) -> list[list[Any]]:
    return [
        [
            name,
            entries[name]["unit"],
            i.name,
            i.parameter,
            i.other,
            i.value,
            "" if i.half_width is None else i.half_width,
            entries[name]["samples_used"],
        ]
        for name, found in indices.items()
        for i in found
    ]
