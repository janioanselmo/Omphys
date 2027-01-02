"""Live validation of the model being edited (ADR 0036 §4): problems located at nodes and fields.

:func:`validate` checks a model text with ``api.validate_text`` (in the GUI's own process:
Omphys and its modules are pure Python, no FEM engine) and turns its problems, warnings and
notes into :class:`Finding` rows with a key path; :func:`node_marks` says which tree nodes
show a marker. The Qt front runs :func:`validate` in a worker thread, 300 ms after the last
edit, and drops results older than the text shown.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from omphys_gui.model import messages
from omphys_gui.model.document import KeyPath, ModelDocument
from omphys_gui.model.geometry import PreviewOutcome
from omphys_gui.model.language import later, tr
from omphys_gui.model.outline import OutlineNode, find
from omphys_gui.model.units import with_carets


class Severity(StrEnum):
    """How bad a finding is; the order is the order of importance."""

    ERROR = "error"
    MISSING = "missing"
    """Something is not there yet (:mod:`~omphys_gui.model.missing`)."""
    WARNING = "warning"
    NOTE = "note"


SEVERITY_WORDS: Mapping[str, str] = {
    "error": later("error"),
    "missing": later("missing"),
    "warning": later("warning"),
    "note": later("note"),
}
"""The word of each severity, to show with ``tr()``."""

_COUNTS = {
    Severity.ERROR: later("{0} errors"),
    Severity.MISSING: later("{0} missing"),
    Severity.WARNING: later("{0} warnings"),
    Severity.NOTE: later("{0} notes"),
}

_RANK = {severity: rank for rank, severity in enumerate(Severity)}


@dataclass(frozen=True, slots=True)
class Finding:
    """One problem, warning or note of the model.

    Parameters
    ----------
    severity : Severity
        Error or missing (the model cannot run), warning (legal but suspicious) or note.
    message : str
        What was found.
    path : KeyPath, optional
        Where in the model; empty for the model as a whole or a YAML syntax error.
    line : int or None, optional
        1-based line of the text.
    column : int or None, optional
        1-based column (YAML syntax and expressions).
    detail : str, optional
        What the check said, where ``message`` says it otherwise.
    """

    severity: Severity
    message: str
    path: KeyPath = ()
    line: int | None = None
    column: int | None = None
    detail: str = ""

    @property
    def said(self) -> str:
        """The message after the word of its severity."""
        return f"{tr(SEVERITY_WORDS[self.severity])}: {self.message}"

    @property
    def help(self) -> str:
        """Everything that is known of it, for a tooltip."""
        return "\n".join(filter(None, (self.said, self.detail)))


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """What a validation found.

    Parameters
    ----------
    findings : tuple of Finding
        Errors first, then warnings and notes, each in the order found.
    seconds : float, optional
        How long the check took.
    failure : str, optional
        Why the check itself could not run.
    sweep : str, optional
        The size of a valid sweep, in one line.
    axes : dict, optional
        The values each swept parameter takes, in SI, ranges included.
    points : int, optional
        How many points a valid sweep has.
    earlier : bool, optional
        Whether the text is of an earlier version of the format.
    """

    findings: tuple[Finding, ...] = ()
    seconds: float = 0.0
    failure: str = field(default="")
    sweep: str = ""
    axes: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    points: int = 0
    earlier: bool = False

    @property
    def ok(self) -> bool:
        """Whether the model has no error and lacks nothing (warnings and notes allowed)."""
        return not self.failure and not any(
            item.severity in (Severity.ERROR, Severity.MISSING) for item in self.findings
        )

    @property
    def errors(self) -> tuple[Finding, ...]:
        """The errors only."""
        return tuple(item for item in self.findings if item.severity is Severity.ERROR)

    def summary(self) -> str:
        """One line for the status bar, e.g. ``2 errors, 1 warning (0.12 s)``."""
        if self.failure:
            return tr("validation failed: {0}").format(self.failure)
        counts = {severity: 0 for severity in Severity}
        for item in self.findings:
            counts[item.severity] += 1
        parts = [
            f"1 {tr(SEVERITY_WORDS[severity])}"
            if count == 1
            else tr(_COUNTS[severity]).format(count)
            for severity, count in counts.items()
            if count
        ]
        return f"{', '.join(parts) or tr('valid')} ({self.seconds:.2f} s)"


def validate(
    text: str, base_folder: str | Path | None = None, origin: str = ""
) -> ValidationResult:
    """Check a model text as ``omphys validate`` would, without a file.

    Parameters
    ----------
    text : str
        The model, in YAML.
    base_folder : str or Path, optional
        The model's folder (its ``materials/`` are searched); the current folder if omitted.
    origin : str, optional
        Name of the model in the messages (the file being edited).

    Returns
    -------
    ValidationResult
        The findings; ``failure`` says why the check itself could not run (never raised).
    """
    from omphys.interfaces.api import validate_text

    start = time.perf_counter()
    try:
        report = validate_text(text, base_folder, origin=origin or "<text>")
    except Exception as error:  # noqa: BLE001 (a module's bug must not take the editor down)
        return ValidationResult(
            (), time.perf_counter() - start, f"{type(error).__name__}: {error}"
        )
    findings = (
        *findings_of(report.problems, Severity.ERROR),
        *_behind_the_studies(text, report, base_folder),
        *findings_of(report.warnings, Severity.WARNING),
        *findings_of(report.notes, Severity.NOTE),
    )
    messages.prepare()  # here, out of the thread of the window
    sweep = report.sweep
    axes = {a.parameter: tuple(map(_exact, a.values)) for a in sweep.axes} if sweep else {}
    return ValidationResult(
        findings,
        time.perf_counter() - start,
        sweep=sweep.describe() if sweep else "",
        axes=axes,
        points=sweep.size if sweep else 0,
        earlier=any(each.migrated for each in report.migrations),
    )


STAND_INS: tuple[Mapping[str, Any], ...] = (
    {"type": "stationary"},
    {"type": "transient", "span": {"start": "0 s", "end": "1 s", "step": "1 s"}},
    {"type": "eigenfrequency", "modes": 1},
)
"""The steps a model without a study is checked with: what is wrong with each of them is wrong."""

_STUDY_BLOCKS = ("studies", "co_simulation", "sweep", "verification")
"""The blocks that depend on the studies, by their names or by what they solve."""


def _behind_the_studies(
    text: str, report: Any, base_folder: str | Path | None
) -> tuple[Finding, ...]:
    """Return what else is wrong in a model whose studies are not written yet.

    The check looks into the physics and the materials only once every section has its shape, so
    a model without a study would seem to lack nothing else. Here it is checked with each of
    :data:`STAND_INS` in their place.
    """
    from omphys.interfaces.api import validate_text

    hidden = bool(report.problems) and report.document is None
    if not hidden or any(tuple(p.location)[:1] != ("studies",) for p in report.problems):
        return ()
    written = ModelDocument(text)
    checks = []
    try:
        for step in STAND_INS:
            model = ModelDocument(text)
            model.set_value(("studies",), {"study": {"steps": [dict(step)]}})
            checks.append(
                findings_of(validate_text(model.text, base_folder).problems, Severity.ERROR)
            )
    except Exception:  # noqa: BLE001 (what the check of the model itself said stands)
        return ()
    first, *others = checks
    same = [{(item.path, item.message) for item in found} for found in others]
    return tuple(
        replace(item, line=written.line_of(item.path), column=None)
        for item in first
        if item.path
        and item.path[0] not in _STUDY_BLOCKS
        and all((item.path, item.message) in found for found in same)
    )


def findings_of(problems: Iterable[Any], severity: Severity) -> tuple[Finding, ...]:
    """Turn the core's problems (``message``, ``location``, ``line``, ``column``) into findings."""
    return tuple(
        Finding(
            severity,
            with_carets(str(getattr(problem, "message", problem))),
            tuple(getattr(problem, "location", ()) or ()),
            getattr(problem, "line", None),
            getattr(problem, "column", None),
        )
        for problem in problems
    )


def node_marks(
    findings: Sequence[Finding], nodes: Sequence[OutlineNode]
) -> dict[KeyPath, Severity]:
    """Say which tree nodes carry a marker: the node of each finding and the nodes above it.

    The worst severity wins. A finding at the model as a whole marks the model node.
    """
    marks: dict[KeyPath, Severity] = {}
    for item in findings:
        node = find(nodes, item.path)
        if node is None:
            continue
        for depth in range(len(node.path) + 1):
            path = node.path[:depth]
            current = marks.get(path)
            if current is None or _RANK[item.severity] < _RANK[current]:
                marks[path] = item.severity
    return marks


def with_preview(
    findings: Sequence[Finding],
    outcome: PreviewOutcome | None,
    line_of: Callable[[KeyPath], int | None],
) -> tuple[Finding, ...]:
    """Add what the geometry preview found to the findings of the check.

    Parameters
    ----------
    findings : sequence of Finding
        The check's findings. A problem it tells already is not repeated.
    outcome : PreviewOutcome or None
        The preview. Its problems are errors when it could not be built, else warnings; one that
        was given up for taking too long is a warning too.
    line_of : callable
        Gives the line of a key path in the text of now, which may have changed since.
    """
    if outcome is None:
        return tuple(findings)
    known = {item.message for item in findings}
    failed = outcome.preview is None and not outcome.late
    severity = Severity.ERROR if failed else Severity.WARNING
    more = []
    for problem in outcome.problems:
        message = with_carets(problem.message)
        if message in known:
            continue
        known.add(message)
        path = tuple(problem.location) or ("geometry",)  # nowhere else: the preview is of it
        more.append(Finding(severity, message, path, line_of(path)))
    return by_rank((*findings, *more))


def by_rank(findings: Iterable[Finding]) -> tuple[Finding, ...]:
    """Put the worst findings first, each kind in the order found."""
    return tuple(sorted(findings, key=lambda item: _RANK[item.severity]))


def _exact(value: Any) -> str:
    """Write a quantity in SI with every digit that matters (its own text rounds to six)."""
    _, _, unit = str(value).partition(" ")
    return f"{value.si_value:.15g} {unit}".rstrip()


def field_findings(
    findings: Sequence[Finding], paths: Iterable[KeyPath]
) -> dict[KeyPath, tuple[Finding, ...]]:
    """Group findings by the form field that holds them (the longest path starting theirs)."""
    candidates = sorted(set(paths), key=len, reverse=True)
    grouped: dict[KeyPath, list[Finding]] = {}
    for item in findings:
        for path in candidates:
            if path and item.path[: len(path)] == path:
                grouped.setdefault(path, []).append(item)
                break
    return {path: tuple(items) for path, items in grouped.items()}


def worst(findings: Mapping[KeyPath, Sequence[Finding]] | Sequence[Finding]) -> Severity | None:
    """Return the worst severity among findings, or ``None``."""
    items: Iterable[Finding]
    if isinstance(findings, Mapping):
        items = (item for group in findings.values() for item in group)
    else:
        items = findings
    ranked = sorted((item.severity for item in items), key=_RANK.__getitem__)
    return ranked[0] if ranked else None
