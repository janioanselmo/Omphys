"""Sweep context: model parameters and parametric sweeps (RF-22, ADR 0031).

:class:`ModelParameter` is a named constant of the model; values of the model
file refer to it as ``$name`` or ``$(expression)``, and expressions by its bare
name (:func:`substitute`, :func:`evaluate`). A :class:`Sweep` lists the values
of some parameters (:class:`SweepAxis`), combines them (:class:`Combination`)
into :class:`SweepPoint` objects, each solved as one run. A
:class:`SensitivityStudy` samples uncertain parameters as such a sweep (ADR 0058).
"""

from omphys.domain.sweep.parameters import (
    MAX_PARAMETER_NAME_LENGTH,
    REFERENCE,
    RESERVED_NAMES,
    ModelParameter,
    angle_of,
    check_parameter_name,
    evaluate,
    literal,
    quantity_text,
    radians_of,
    substitute,
)
from omphys.domain.sweep.sampling import (
    Distribution,
    FailedSamples,
    Method,
    Normal,
    SensitivityStudy,
    UncertainParameter,
    Uniform,
)
from omphys.domain.sweep.sweep import (
    MAX_POINTS,
    Combination,
    Sweep,
    SweepAxis,
    SweepPoint,
    check_against,
)

__all__ = [
    "MAX_PARAMETER_NAME_LENGTH",
    "MAX_POINTS",
    "REFERENCE",
    "RESERVED_NAMES",
    "Combination",
    "Distribution",
    "FailedSamples",
    "Method",
    "ModelParameter",
    "Normal",
    "SensitivityStudy",
    "Sweep",
    "SweepAxis",
    "SweepPoint",
    "UncertainParameter",
    "Uniform",
    "angle_of",
    "check_against",
    "check_parameter_name",
    "evaluate",
    "literal",
    "quantity_text",
    "radians_of",
    "substitute",
]
