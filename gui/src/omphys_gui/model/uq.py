"""Sensitivity studies (``omphys uq``, ADR 0058): the study file and its results. No toolkit.

The study is a file of its own beside the model, kept as a
:class:`~omphys_gui.model.document.ModelDocument`: every function here changes only the entry
it is about, so the comments and the entries the form does not show stay.

:func:`check_study` is the engine's own check, made in this process by ``omphys.interfaces.uq``.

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
from omphys_gui.model.language import later, tr
from omphys_gui.model.messages import in_language, of_run, translated
from omphys_gui.model.plots import Table, in_brackets
from omphys_gui.model.results import ResultsError
from omphys_gui.model.shown_units import SI, Measured, Scale, largest
from omphys_gui.model.sweep import measured
from omphys_gui.model.units import (
    display_unit,
    join_quantity,
    moved,
    spacing,
    split_quantity,
    unit_sign,
)
from omphys_gui.model.validation import Finding, Severity, findings_of

UQ_FILE = "uq.json"
"""The summary of a study, in its results folder."""

SOBOL, MORRIS = "sobol", "morris"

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
        raise DocumentError(tr("save the model first: the study is a file beside it"))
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
        raise DocumentError(tr("{0} is not UTF-8 text: {1}").format(path, error)) from error
    if document.syntax_problem is not None:
        problem = document.syntax_problem
        raise DocumentError(
            tr("{0}, line {1}: {2}").format(path, problem.line, in_language(problem.message))
        )
    if document.value(("uq_version",)) is None:
        raise DocumentError(
            tr("{0} is not a sensitivity study: it has no uq_version").format(path)
        )
    named = document.base_folder / str(document.value(("model",), ""))
    if model is None or os.path.realpath(named) != os.path.realpath(model):
        raise DocumentError(
            tr("{0} is a study of {1}: open that model first").format(Path(path).name, named)
        )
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
@dataclass(frozen=True, slots=True)
class StudyState:
    """What the engine's check says of a study.

    Parameters
    ----------
    findings : tuple of Finding, optional
        What is wrong; empty for a study that can run.
    runs, samples : int, optional
        How many times the model is solved, and for how many samples; 0 when something is wrong.
    """

    findings: tuple[Finding, ...] = ()
    runs: int = 0
    samples: int = 0


def check_study(text: str, model_text: str, folder: Path) -> StudyState:
    """Check a study as ``omphys uq`` would before running it (never raises).

    Takes texts, not documents, so that it can run in a worker while they are edited.

    Parameters
    ----------
    text, model_text : str
        The study and its model, saved or not.
    folder : Path
        The folder of both.
    """
    try:
        from omphys.interfaces.uq import check_study_text

        check = check_study_text(text, folder, origin=_STUDY, model_text=model_text)
    except Exception as error:  # noqa: BLE001 (shown, not raised: as the model's validation)
        message = tr("the check failed: {0}: {1}").format(type(error).__name__, error)
        return StudyState((Finding(Severity.ERROR, message),))
    if check.study is not None:
        return StudyState((), check.runs, check.study.samples)
    own = [p for p in check.problems if p.origin == _STUDY]
    others = [p for p in check.problems if p.origin != _STUDY]
    of_model = tr("the model: {0}")
    return StudyState(
        (
            *translated(findings_of(own, Severity.ERROR)),
            *(Finding(Severity.ERROR, of_model.format(in_language(p.message))) for p in others),
        )
    )


_STUDY = "<study>"
"""Tells the study's problems from the model's: no file has this name."""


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

    def measured(self, result: ResultIndices) -> Measured | None:
        """Return what the indices of a result measure; ``None`` for shares, without unit.

        The effects of a screening are differences of the result, also of a temperature.
        """
        if self.method != MORRIS or not result.unit:
            return None
        size = largest(i.value for i in result.indices)
        physics, name = measured(result.name)
        return Measured(physics, name, result.unit, size or 0.0, difference=True)

    def table(self, result: ResultIndices, shown: Scale = SI) -> Table:
        """List a result's indices, with the columns of ``uq.csv``, the effects in a unit."""
        label = display_unit(shown.label(result.unit))
        unit = f" [{label}]" if self.method == MORRIS and result.unit else ""
        pairs = any(i.other for i in result.indices)
        header = ("index", "parameter", *(("with",) if pairs else ()))
        names = (tr("index"), tr("parameter"), *((tr("with"),) if pairs else ()))
        return Table(
            result.name,
            (*header, f"value{unit}", f"half_width{unit}"),
            tuple(
                (
                    *(i.name, i.parameter, *((i.other,) if pairs else ())),
                    shown.difference(i.value),
                    None if i.half_width is None else shown.difference(i.half_width),
                )
                for i in result.indices
            ),
            labels=(*names, in_brackets(tr("value") + unit), in_brackets(tr("half width") + unit)),
        )


BARS: Mapping[str, tuple[tuple[str, str], ...]] = {
    SOBOL: (("S1", later("S1, alone")), ("ST", later("ST, with its interactions"))),
    MORRIS: (
        ("mu_star", later("mu*, mean size of the effect")),
        ("sigma", later("sigma, its spread")),
    ),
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


def bars_of(study: StudyResults, result: ResultIndices, shown: Scale = SI) -> Bars:
    """Return the bars of a result: S1 and ST, or mu* and sigma, these in a unit."""
    drawn = BARS[study.method]
    values = {(i.name, i.parameter): i for i in result.indices if not i.other}
    rank = "ST" if study.method == SOBOL else "mu_star"
    names = [i.parameter for i in result.indices if i.name == rank]
    names.sort(key=lambda name: -values[rank, name].value)

    def numbers(index: str) -> tuple[tuple[float, ...], tuple[float, ...]]:
        found = [values.get((index, name)) for name in names]
        return (
            tuple(math.nan if i is None else shown.difference(i.value) for i in found),
            tuple(
                math.nan if i is None or i.half_width is None else shown.difference(i.half_width)
                for i in found
            ),
        )

    axis = tr("share of the variance")
    if study.method == MORRIS:
        unit = unit_sign(display_unit(shown.label(result.unit)))
        axis = tr("effect ({0})").format(unit) if unit else tr("effect")
    return Bars(
        result.name,
        axis,
        tuple(names),
        tuple((tr(label), *numbers(index)) for index, label in drawn),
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
        raise ResultsError(
            tr("no study summary at {0}: {1}").format(file, error.strerror or error)
        ) from error
    except ValueError as error:
        raise ResultsError(tr("{0} is not valid JSON: {1}").format(file, error)) from error
    try:
        study = data["study"]
        if study["method"] not in BARS:
            raise ValueError(tr("unknown method {0!r}").format(study["method"]))
        return StudyResults(
            folder=file.parent,
            study=Path(str(study["file"]).replace("\\", "/")).name,
            method=str(study["method"]),
            samples=int(study["samples"]),
            runs=int(data["runs"]["size"]),
            confidence=float(study["confidence"]),
            results=tuple(_indices(str(n), item) for n, item in data["results"].items()),
            notes=tuple(map(of_run, (*data["problems"], *data["warnings"]))),
        )
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise ResultsError(
            tr("{0} does not hold a study summary: {1!r}").format(file, error)
        ) from error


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
                math.nan if i["value"] is None else float(i["value"]),
                None if i.get("half_width") is None else float(i["half_width"]),
            )
            for i in item.get("indices") or ()
        ),
    )
