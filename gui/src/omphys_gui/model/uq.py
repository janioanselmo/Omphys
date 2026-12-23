"""Sensitivity studies (``omphys uq``, ADR 0058): the study file and its results. No toolkit.

The study is a file of its own beside the model, kept as a
:class:`~omphys_gui.model.document.ModelDocument`: every function here changes only the entry
it is about, so the comments and the entries the form does not show stay.

What can be told from the file alone (the number of runs, a missing range) is checked here, with
the engine's rules. The values are checked by the model's own live validation: :func:`probe_text`
is the model with the ends of every distribution as a sweep. The engine checks it all again.

:func:`open_indices` reads the ``uq.json`` the engine wrote.
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ruamel.yaml.comments import CommentedMap

from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.forms import yaml_value
from omphys_gui.model.plots import Table
from omphys_gui.model.results import ResultsError
from omphys_gui.model.units import (
    convert,
    display_unit,
    join_quantity,
    moved,
    spacing,
    split_quantity,
)
from omphys_gui.model.validation import Finding, Severity, ValidationResult

UQ_FILE = "uq.json"
"""The summary of a study, in its results folder."""

SOBOL, MORRIS = "sobol", "morris"

MOST_RUNS = 10_000
"""The engine refuses a larger study."""

DISTRIBUTIONS: Mapping[str, tuple[str, ...]] = {
    "uniform": ("min", "max"),
    "log_uniform": ("min", "max"),
    "normal": ("mean", "std", "min", "max"),
}
"""The distributions and what defines each; the ends of a normal one are optional."""

ENDS = ("min", "max", "mean", "std")

DEFAULTS: Mapping[str, Any] = {
    "seed": 1,
    "second_order": False,
    "levels": 4,
    "confidence": 0.95,
    "resamples": 1000,
    "failed_samples": "stop",
}
"""What the engine takes for an entry the file does not have."""

START = 0.1
"""A parameter just added goes this fraction to each side of its value, to be edited."""

NEW_STUDY = """\
# Sensitivity study of {model}: omphys uq {name}
uq_version: 1
model: {model}
method: morris             # morris: which parameters matter; sobol: how much each explains
samples: 10
seed: 1                    # the same seed gives the same samples
parameters: {{}}
results: []                # patterns such as "probe.*"; none: every scalar result
"""


@dataclass(frozen=True, slots=True)
class Uncertain:
    """An uncertain parameter, as the file writes it.

    Parameters
    ----------
    name : str
        The parameter of the model.
    kind : str
        Its distribution: a key of :data:`DISTRIBUTIONS`.
    values : dict of str to str
        ``min``, ``max``, ``mean`` and ``std``, those there are.
    """

    name: str
    kind: str
    values: Mapping[str, str]

    @property
    def needs(self) -> tuple[str, ...]:
        """What its distribution takes."""
        return DISTRIBUTIONS.get(self.kind, ())


# --------------------------------------------------------------------------- the file
def create_study(model: ModelDocument) -> ModelDocument:
    """Write a new study beside a saved model, under a name not used yet.

    Raises
    ------
    DocumentError
        If the model has no file.
    OSError
        If the study cannot be written.
    """
    if model.path is None:
        raise DocumentError("save the model first: the study is a file beside it")
    folder = model.path.parent
    names = (f"uq{number}.yaml" for number in ("", *range(2, 1000)))
    path = folder / next(n for n in names if not (folder / n).exists())
    name = json.dumps(model.path.name, ensure_ascii=False)  # quoted: any file name is valid YAML
    name = name if " " in name or not name[1:-1].replace(".", "").isalnum() else name[1:-1]
    document = ModelDocument(NEW_STUDY.format(model=name, name=path.name), path)
    document.save()
    return document


def open_study(path: str | Path, model: Path | None) -> ModelDocument:
    """Read a study of the open model.

    Raises
    ------
    DocumentError
        If it is not a study, or it is of another model.
    OSError
        If it cannot be read.
    """
    try:
        document = ModelDocument.open(path)
    except UnicodeDecodeError as error:
        raise DocumentError(f"{path} is not UTF-8 text: {error}") from error
    if document.syntax_problem is not None:
        problem = document.syntax_problem
        raise DocumentError(f"{path}, line {problem.line}: {problem.message}")
    if document.value(("uq_version",)) is None:
        raise DocumentError(f"{path} is not a sensitivity study: it has no uq_version")
    named = document.base_folder / str(document.value(("model",), ""))
    if model is None or os.path.realpath(named) != os.path.realpath(model):
        raise DocumentError(f"{Path(path).name} is a study of {named}: open that model first")
    return document


def read_inputs(study: ModelDocument) -> tuple[Uncertain, ...]:
    """Return the uncertain parameters, in the file's order."""
    found = study.value(("parameters",))
    if not isinstance(found, Mapping):
        return ()
    return tuple(
        Uncertain(
            str(name),
            str(item.get("type", "")),
            {key: str(item[key]) for key in ENDS if item.get(key) is not None},
        )
        for name, item in found.items()
        if isinstance(item, Mapping)
    )


def option(study: ModelDocument, key: str) -> Any:
    """Return an entry of the study, or what the engine takes without it."""
    return study.value((key,), DEFAULTS.get(key))


def patterns(study: ModelDocument) -> tuple[str, ...]:
    """Return the patterns of the results analysed; none means every scalar result."""
    found = study.value(("results",))
    if isinstance(found, str):
        return (found,)
    return tuple(str(item) for item in found) if isinstance(found, Sequence) else ()


# --------------------------------------------------------------------------- edits
def set_method(study: ModelDocument, method: str) -> None:
    """Change the method; ``samples`` goes up to the power of 2 that ``sobol`` needs."""
    study.set_value(("method",), method)
    if method == MORRIS:
        study.remove(("second_order",))
        return
    samples = study.value(("samples",))
    if isinstance(samples, int) and samples > 0 and samples & (samples - 1):
        study.set_value(("samples",), 1 << samples.bit_length())


def set_option(study: ModelDocument, key: str, value: Any) -> None:
    """Write one entry; a default the file does not have is not written."""
    if value != option(study, key):
        study.set_value((key,), value)


def set_patterns(study: ModelDocument, names: Sequence[str]) -> None:
    """Write the patterns of the results analysed."""
    if tuple(names) != patterns(study):
        study.set_value(("results",), yaml_value(list(names)))


def add_input(study: ModelDocument, model: ModelDocument, name: str) -> None:
    """Make a declared parameter uncertain: at first, equally likely 10 % to each side."""
    value = model.value(("parameters", name))
    split = split_quantity(value)
    low, high = f"$({1 - START:g}*{name})", f"$({1 + START:g}*{name})"
    if split is not None:
        number = float(split.number)
        ends = sorted((number * (1 - START), number * (1 + START))) if number else (0.0, 1.0)
        low, high = (f"{end:.6g} {split.unit}".strip() for end in ends)
    entry = _entry("uniform", {"min": low, "max": high})
    if not study.value(("parameters",)):  # an empty map is written {}: its entries go below it
        study.set_value(("parameters",), CommentedMap({name: entry}))
    else:
        study.set_value(("parameters", name), entry)


def remove_input(study: ModelDocument, name: str) -> None:
    """Take a parameter out of the study."""
    study.cut(("parameters", name))


def set_kind(study: ModelDocument, item: Uncertain, kind: str) -> None:
    """Change a parameter's distribution, keeping about the same range.

    A range becomes a normal distribution that holds it within two standard deviations, cut at
    its ends; a normal distribution without ends becomes that range.
    """
    if kind == item.kind:
        return
    path: KeyPath = ("parameters", item.name)
    values = dict(item.values)
    if kind != "normal" and item.kind != "normal":
        study.set_value((*path, "type"), kind)
        return
    if kind == "normal":
        low, high = values.get("min", ""), values.get("max", "")
        std = spacing(low, high, 4)
        mean = None if std is None else moved(low, std, 2)
        values["mean"] = mean or f"${item.name}"
        values["std"] = std or f"$({START:g}*{item.name})"
    else:
        for key, times, factor in (("min", -2, 1 - START), ("max", 2, 1 + START)):
            end = values.get(key) or moved(values.get("mean", ""), values.get("std", ""), times)
            values[key] = end or f"$({factor:g}*{item.name})"
    study.set_value(path, _entry(kind, values))


def set_end(study: ModelDocument, item: Uncertain, key: str, text: str) -> None:
    """Write ``min``, ``max``, ``mean`` or ``std``; an empty text takes an optional one out."""
    path = ("parameters", item.name, key)
    if text:
        study.set_value(path, _value(text))
    elif item.kind == "normal" and key in ("min", "max"):
        study.remove(path)


def _entry(kind: str, values: Mapping[str, str]) -> CommentedMap:
    entry = CommentedMap({"type": kind})
    entry.update({key: _value(values[key]) for key in DISTRIBUTIONS[kind] if key in values})
    entry.fa.set_flow_style()
    return entry


def _value(text: str) -> Any:
    return join_quantity(text, "")


# --------------------------------------------------------------------------- checks
def block_of(study: ModelDocument) -> int:
    """Return the runs of each sample: they grow with the number of parameters."""
    count = len(read_inputs(study))
    if study.value(("method",)) == MORRIS:
        return count + 1
    return 2 * count + 2 if option(study, "second_order") is True else count + 2


def runs_of(study: ModelDocument) -> int:
    """Return how many times the model is solved (0 when the file does not say)."""
    samples = study.value(("samples",))
    if not isinstance(samples, int) or isinstance(samples, bool) or not read_inputs(study):
        return 0
    return max(samples, 0) * block_of(study)


def check_study(study: ModelDocument, model: ModelDocument) -> tuple[Finding, ...]:
    """Check what the study file alone tells, with the engine's rules."""
    problem = study.syntax_problem
    if problem is not None:
        return (Finding(Severity.ERROR, problem.message, (), problem.line, problem.column),)
    found: list[tuple[KeyPath, str]] = []
    method = study.value(("method",))
    if method not in (SOBOL, MORRIS):
        found.append((("method",), "choose the method: sobol or morris"))
    samples = study.value(("samples",))
    if not isinstance(samples, int) or isinstance(samples, bool) or samples < 2:
        found.append((("samples",), "samples must be a whole number, at least 2"))
    elif method == SOBOL and samples & (samples - 1):
        found.append((("samples",), f"samples must be a power of 2 for sobol, got {samples}"))
    levels = option(study, "levels")
    if method == MORRIS and (not isinstance(levels, int) or levels < 2 or levels % 2):
        found.append((("levels",), "levels must be even and at least 2"))
    inputs = read_inputs(study)
    if len(inputs) < 2:
        found.append((("parameters",), "add at least two uncertain parameters"))
    declared = model.value(("parameters",)) or {}
    for item in inputs:
        found.extend(_wrong(item, declared, method))
    runs = runs_of(study)
    if runs > MOST_RUNS:
        found.append((("samples",), f"{runs} runs are more than the engine takes, {MOST_RUNS}"))
    return tuple(
        Finding(Severity.ERROR, message, path, study.line_of(path)) for path, message in found
    )


def _wrong(item: Uncertain, declared: Mapping[str, Any], method: Any) -> list[tuple[KeyPath, str]]:
    path: KeyPath = ("parameters", item.name)
    if item.name not in declared:
        return [(path, "the model does not declare this parameter")]
    if item.kind not in DISTRIBUTIONS:
        return [((*path, "type"), f"choose its distribution: {', '.join(DISTRIBUTIONS)}")]
    found: list[tuple[KeyPath, str]] = []
    normal = item.kind == "normal"
    for key in item.needs:
        if item.values.get(key) or (normal and key in ("min", "max") and method != MORRIS):
            continue
        why = (
            "; morris samples the ends of every range" if normal and key in ("min", "max") else ""
        )
        found.append(((*path, key), f"{key} is missing{why}"))
    std, mean = split_quantity(item.values.get("std")), split_quantity(item.values.get("mean"))
    if normal and std is not None:
        if float(std.number) <= 0:
            found.append(((*path, "std"), "std must be positive"))
        elif mean is not None and convert(std.number, std.unit, mean.unit) is None:
            message = f"std ({item.values['std']}) does not fit the mean ({item.values['mean']})"
            found.append(((*path, "std"), message))
    return found


def probe_text(study: ModelDocument, model: ModelDocument) -> str:
    """Return the model with the ends of every distribution as a sweep, to be validated.

    The standard deviations are not in it: a difference is not a value of the parameter.
    """
    axes = {
        item.name: [_value(item.values[k]) for k in ("min", "mean", "max") if item.values.get(k)]
        for item in read_inputs(study)
    }
    axes = {name: values for name, values in axes.items() if values}
    if not axes or model.data is None:
        return model.text
    longest = max(map(len, axes.values()))
    padded = {name: [*v, *[v[-1]] * (longest - len(v))] for name, v in axes.items()}
    copy = ModelDocument(model.text, model.path)
    copy.set_value(("sweep",), {"combine": "zip", "parameters": padded})
    return copy.text


def probe_findings(study: ModelDocument, result: ValidationResult) -> tuple[Finding, ...]:
    """Turn the check of :func:`probe_text` into problems of the study."""
    if result.failure:
        return (Finding(Severity.ERROR, f"the check failed: {result.failure}"),)
    found = []
    others = 0
    for finding in result.errors:
        if finding.path[:2] == ("sweep", "parameters") and len(finding.path) > 2:
            path = ("parameters", finding.path[2])
            found.append(Finding(Severity.ERROR, finding.message, path, study.line_of(path)))
        else:
            others += 1
            if others == 1:
                found.append(Finding(Severity.ERROR, f"the model: {finding.message}"))
    for item in read_inputs(study):
        values = [split_quantity(v) for v in result.axes.get(item.name, ())]
        kept = [k for k in ("min", "mean", "max") if item.values.get(k)]
        ends = {k: float(v.number) for k, v in zip(kept, values, strict=False) if v is not None}
        path = ("parameters", item.name)
        if "min" in ends and "max" in ends and ends["min"] >= ends["max"]:
            message = "min must be below max"
        elif item.kind == "log_uniform" and ends.get("min", 1.0) <= 0:
            message = "a log_uniform distribution needs a positive min"
        else:
            continue
        found.append(Finding(Severity.ERROR, message, path, study.line_of(path)))
    return tuple(found)


# --------------------------------------------------------------------------- results
@dataclass(frozen=True, slots=True)
class Index:
    """One index: its name, parameter(s), value and half its confidence interval, if any."""

    name: str
    parameter: str
    other: str
    value: float
    half_width: float | None


@dataclass(frozen=True, slots=True)
class ResultIndices:
    """The indices of one result.

    Parameters
    ----------
    name, unit : str
        The result and its SI unit.
    status : str
        ``ok``, ``constant`` (it does not vary) or ``incomplete`` (samples missing).
    samples : int
        The samples used.
    indices : tuple of Index
        Empty unless the status is ``ok``.
    """

    name: str
    unit: str
    status: str
    samples: int
    indices: tuple[Index, ...]


@dataclass(frozen=True, slots=True)
class StudyResults:
    """The indices of a study.

    Parameters
    ----------
    folder : Path
        The folder of its ``uq.json``.
    study : str
        The study file's name.
    method : str
        ``sobol`` or ``morris``.
    samples, runs : int
        The samples asked for, and the runs they took.
    confidence : float
        The level of the confidence intervals.
    results : tuple of ResultIndices
        Every result analysed.
    notes : tuple of str
        The engine's problems and warnings.
    """

    folder: Path
    study: str
    method: str
    samples: int
    runs: int
    confidence: float
    results: tuple[ResultIndices, ...]
    notes: tuple[str, ...]

    def table(self, result: ResultIndices) -> Table:
        """List a result's indices, with the columns of ``uq.csv``."""
        unit = f" [{display_unit(result.unit)}]" if self.method == MORRIS and result.unit else ""
        pairs = any(i.other for i in result.indices)
        header = ("index", "parameter", *(("with",) if pairs else ()))
        return Table(
            result.name,
            (*header, f"value{unit}", f"half_width{unit}"),
            tuple(
                (i.name, i.parameter, *((i.other,) if pairs else ()), i.value, i.half_width)
                for i in result.indices
            ),
        )


BARS: Mapping[str, tuple[tuple[str, str], ...]] = {
    SOBOL: (("S1", "S1, alone"), ("ST", "ST, with its interactions")),
    MORRIS: (("mu_star", "mu*, mean size of the effect"), ("sigma", "sigma, its spread")),
}
"""The indices drawn, with what each one is."""


@dataclass(frozen=True, slots=True)
class Bars:
    """A group of bars for each parameter, the most important first.

    Parameters
    ----------
    title : str
        The result.
    axis : str
        What the bars measure, with its unit.
    parameters : tuple of str
        The groups.
    series : tuple of (str, tuple of float, tuple of float)
        Name, value and half confidence interval (NaN for none) for each group.
    """

    title: str
    axis: str
    parameters: tuple[str, ...]
    series: tuple[tuple[str, tuple[float, ...], tuple[float, ...]], ...]


def bars_of(study: StudyResults, result: ResultIndices) -> Bars:
    """Return the bars of a result: S1 and ST, or mu* and sigma."""
    drawn = BARS[study.method]
    values = {(i.name, i.parameter): i for i in result.indices if not i.other}
    rank = "ST" if study.method == SOBOL else "mu_star"
    names = [i.parameter for i in result.indices if i.name == rank]
    names.sort(key=lambda name: -values[rank, name].value)

    def numbers(index: str) -> tuple[tuple[float, ...], tuple[float, ...]]:
        found = [values.get((index, name)) for name in names]
        return (
            tuple(math.nan if i is None else i.value for i in found),
            tuple(math.nan if i is None or i.half_width is None else i.half_width for i in found),
        )

    axis = "share of the variance"
    if study.method == MORRIS:
        axis = f"effect ({display_unit(result.unit)})" if result.unit else "effect"
    return Bars(
        result.name, axis, tuple(names), tuple((label, *numbers(index)) for index, label in drawn)
    )


def open_indices(path: str | Path) -> StudyResults:
    """Read a study's ``uq.json`` (or the folder that holds it).

    Raises
    ------
    ResultsError
        If there is no readable summary there.
    """
    file = Path(path)
    if file.is_dir():
        file = file / UQ_FILE
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except OSError as error:
        raise ResultsError(f"no study summary at {file}: {error.strerror or error}") from error
    except ValueError as error:
        raise ResultsError(f"{file} is not valid JSON: {error}") from error
    try:
        study = data["study"]
        if study["method"] not in BARS:
            raise ValueError(f"unknown method {study['method']!r}")
        return StudyResults(
            folder=file.parent,
            study=Path(str(study["file"]).replace("\\", "/")).name,
            method=str(study["method"]),
            samples=int(study["samples"]),
            runs=int(data["runs"]["size"]),
            confidence=float(study["confidence"]),
            results=tuple(_indices(str(n), item) for n, item in data["results"].items()),
            notes=(*map(str, data["problems"]), *map(str, data["warnings"])),
        )
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise ResultsError(f"{file} does not hold a study summary: {error!r}") from error


def _indices(name: str, item: Mapping[str, Any]) -> ResultIndices:
    return ResultIndices(
        name,
        str(item.get("unit") or ""),
        str(item["status"]),
        int(item["samples_used"]),
        tuple(
            Index(
                str(i["index"]),
                str(i["parameter"]),
                str(i.get("with") or ""),
                float(i["value"]),
                None if i.get("half_width") is None else float(i["half_width"]),
            )
            for i in item.get("indices") or ()
        ),
    )
