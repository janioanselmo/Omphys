"""The study file of ``omphys uq`` (ADR 0058): its shape, and its conversion to the domain.

It is a document of its own, next to the model file it names, so the model's
schema does not change and one model can have several studies.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from omphys.application.dto.convert import Problem
from omphys.application.dto.keys import described_errors
from omphys.application.dto.parameters import parameter_value
from omphys.application.dto.schema import NameList, QuantityText
from omphys.domain.shared import DomainError, Quantity
from omphys.domain.sweep import (
    Distribution,
    FailedSamples,
    Method,
    Normal,
    SensitivityStudy,
    Sweep,
    SweepAxis,
    UncertainParameter,
    Uniform,
    check_against,
)

_TYPES = ("uniform", "log_uniform", "normal")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class UniformDoc(_Strict):
    """Values from ``min`` to ``max``, equally likely (``log_uniform``: in logarithm)."""

    type: Literal["uniform", "log_uniform"]
    min: QuantityText
    max: QuantityText


class NormalDoc(_Strict):
    """Normal distribution; ``min`` and ``max``, both optional, truncate it.

    ``std`` is a difference: ``5 K``, also for a temperature given in degC.
    """

    type: Literal["normal"]
    mean: QuantityText
    std: QuantityText
    min: QuantityText | None = None
    max: QuantityText | None = None


class StudyDoc(_Strict):
    """A sensitivity study (version 1)."""

    uq_version: Literal[1]
    model: str = Field(min_length=1)
    method: Literal["sobol", "morris"]
    samples: int
    seed: int = 1
    second_order: bool = False
    levels: int = 4
    confidence: float = 0.95
    resamples: int = 1000
    failed_samples: Literal["stop", "drop"] = "stop"
    parameters: dict[str, Annotated[UniformDoc | NormalDoc, Field(discriminator="type")]]
    results: NameList = Field(default_factory=list)


@dataclass(frozen=True, slots=True)
class StudyFile:
    """A study file whose shape is right, and the model file it names."""

    document: StudyDoc
    model: Path


def read_study_file(data: Any, folder: Path) -> tuple[StudyFile | None, tuple[Problem, ...]]:
    """Check the shape of a parsed study file.

    Parameters
    ----------
    data : Any
        The parsed document.
    folder : Path
        Folder of the study file; ``model`` is relative to it.
    """
    try:
        document = StudyDoc.model_validate(data)
    except ValidationError as error:
        return None, tuple(
            Problem(message, _without_type(location))
            for location, message in described_errors(error.errors(), StudyDoc)
        )
    return StudyFile(document, folder / document.model), ()


def _without_type(location: tuple[str | int, ...]) -> tuple[str | int, ...]:
    """Drop the distribution's type, which Pydantic adds after the parameter's name."""
    if len(location) > 2 and location[0] == "parameters" and location[2] in _TYPES:
        return (*location[:2], *location[3:])
    return location


def to_study(
    document: StudyDoc, declared: Mapping[str, Quantity]
) -> tuple[SensitivityStudy | None, tuple[Problem, ...]]:
    """Convert a study to the domain, checked against the parameters the model declares.

    Values may refer to the model's parameters, as ``$k`` or ``$(0.1*k)``.
    """
    inputs = []
    problems = []
    for name, doc in document.parameters.items():
        try:
            parameter = UncertainParameter(name, _distribution(doc, declared))
            axis = SweepAxis(name, (parameter.distribution.quantile(0.5),))
            check_against(Sweep((axis,)), declared)
        except DomainError as error:
            problems.append(Problem.of(error, ("parameters", name)))
        else:
            inputs.append(parameter)
    if problems:
        return None, tuple(problems)
    try:
        study = SensitivityStudy(
            tuple(inputs),
            Method(document.method),
            document.samples,
            document.seed,
            document.second_order,
            document.levels,
            document.confidence,
            document.resamples,
            FailedSamples(document.failed_samples),
            tuple(document.results),
        )
    except DomainError as error:
        return None, (Problem.of(error),)
    return study, ()


def _distribution(doc: UniformDoc | NormalDoc, declared: Mapping[str, Quantity]) -> Distribution:
    if isinstance(doc, UniformDoc):
        return Uniform(
            parameter_value(doc.min, declared),
            parameter_value(doc.max, declared),
            log=doc.type == "log_uniform",
        )
    return Normal(
        parameter_value(doc.mean, declared),
        parameter_value(doc.std, declared, difference=True),
        None if doc.min is None else parameter_value(doc.min, declared),
        None if doc.max is None else parameter_value(doc.max, declared),
    )
