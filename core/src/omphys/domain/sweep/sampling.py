"""Sensitivity studies: uncertain parameters sampled as a sweep (ADR 0058).

An :class:`UncertainParameter` gives a parameter of the model a
:class:`Distribution`. A :class:`SensitivityStudy` says how those parameters
are sampled (a :class:`Method`, a size and a seed); a sampler draws the design in the
unit cube, and :meth:`SensitivityStudy.sweep` maps it through the inverse
distribution functions to the points of an ordinary ``zip`` :class:`Sweep`.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from statistics import NormalDist
from typing import Protocol

from omphys.domain.shared import InvariantViolationError, Quantity
from omphys.domain.sweep.parameters import check_parameter_name
from omphys.domain.sweep.sweep import MAX_POINTS, Combination, Sweep, SweepAxis

_TAIL = 2.0**-31
"""Probabilities are kept this far from 0 and 1 for a distribution without bounds."""


class Distribution(Protocol):
    """Probability distribution of a parameter, sampled by inversion."""

    @property
    def bounded(self) -> bool:
        """Whether every value lies between two finite ends."""
        ...

    @property
    def quantities(self) -> dict[str, Quantity]:
        """What defines it, by the name used in the study file."""
        ...

    def quantile(self, probability: float) -> Quantity:
        """Value below which a fraction ``probability`` (0 to 1) of the values lies."""
        ...


@dataclass(frozen=True, slots=True)
class Uniform:
    """Every value from ``low`` to ``high`` equally likely (or their logarithm, with ``log``).

    Parameters
    ----------
    low, high : Quantity
        The ends, of the same dimension, ``low`` below ``high``.
    log : bool, optional
        The logarithm of the value is uniform; both ends must then be positive.

    Raises
    ------
    InvariantViolationError
        If the ends are not as described.
    """

    low: Quantity
    high: Quantity
    log: bool = False

    def __post_init__(self) -> None:
        """Validate the ends."""
        _check_range(self.low, self.high)
        if self.log and self.low.si_value <= 0:
            raise InvariantViolationError("a log_uniform distribution needs a positive min")

    @property
    def bounded(self) -> bool:
        """Always: the ends are finite."""
        return True

    @property
    def quantities(self) -> dict[str, Quantity]:
        """The ends."""
        return {"min": self.low, "max": self.high}

    def quantile(self, probability: float) -> Quantity:
        """Interpolate between the ends (of the logarithm, with ``log``)."""
        a, b = self.low.si_value, self.high.si_value
        if self.log:
            value = math.exp(math.log(a) + (math.log(b) - math.log(a)) * probability)
        else:
            value = a + (b - a) * probability
        return Quantity(min(max(value, a), b), self.low.si_unit)


@dataclass(frozen=True, slots=True)
class Normal:
    """Normal distribution, optionally truncated to a range.

    Parameters
    ----------
    mean : Quantity
        Mean, before truncation.
    std : Quantity
        Standard deviation, before truncation: a positive difference (``5 K``).
    low, high : Quantity, optional
        Values outside this range never occur (the distribution is truncated and scaled up).

    Raises
    ------
    InvariantViolationError
        If the dimensions differ, ``std`` is not positive, the range is
        empty, or it lies so far in a tail that it holds no probability.
    """

    mean: Quantity
    std: Quantity
    low: Quantity | None = None
    high: Quantity | None = None

    def __post_init__(self) -> None:
        """Validate the invariants."""
        for value in (self.std, self.low, self.high):
            if value is not None:
                _same_dimension(self.mean, value)
        if self.std.si_value <= 0:
            raise InvariantViolationError("std must be positive")
        if self.low is not None and self.high is not None:
            _check_range(self.low, self.high)
        first, last = self._probabilities()
        if last - first <= 1e-9:
            msg = "the range min to max holds almost none of the normal distribution"
            raise InvariantViolationError(msg)

    @property
    def bounded(self) -> bool:
        """Whether both ends of the range are given."""
        return self.low is not None and self.high is not None

    @property
    def quantities(self) -> dict[str, Quantity]:
        """Mean, standard deviation and the ends given."""
        ends = {"min": self.low, "max": self.high}
        return {
            "mean": self.mean,
            "std": self.std,
            **{name: value for name, value in ends.items() if value is not None},
        }

    def _probabilities(self) -> tuple[float, float]:
        """Cumulative probability at the ends of the range."""
        normal = NormalDist(self.mean.si_value, self.std.si_value)
        return (
            0.0 if self.low is None else normal.cdf(self.low.si_value),
            1.0 if self.high is None else normal.cdf(self.high.si_value),
        )

    def quantile(self, probability: float) -> Quantity:
        """Invert the (truncated) cumulative distribution."""
        first, last = self._probabilities()
        p = min(max(first + (last - first) * probability, _TAIL), 1.0 - _TAIL)
        value = NormalDist(self.mean.si_value, self.std.si_value).inv_cdf(p)
        if self.low is not None:
            value = max(value, self.low.si_value)
        if self.high is not None:
            value = min(value, self.high.si_value)
        return Quantity(value, self.mean.si_unit)


@dataclass(frozen=True, slots=True)
class UncertainParameter:
    """A parameter of the model and the distribution of its values."""

    name: str
    distribution: Distribution

    def __post_init__(self) -> None:
        """Validate the name."""
        check_parameter_name(self.name)


class Method(StrEnum):
    """How the parameters are sampled and what is computed from the results."""

    SOBOL = "sobol"
    """Variance-based indices (first order, total, optionally second order), Saltelli's design."""
    MORRIS = "morris"
    """Screening by elementary effects along random trajectories of a grid."""


class FailedSamples(StrEnum):
    """What to do when some samples have no result."""

    STOP = "stop"
    """Compute no index of a result that misses samples."""
    DROP = "drop"
    """Leave out the whole block (base sample or trajectory) of each missing sample."""


@dataclass(frozen=True, slots=True)
class SensitivityStudy:
    """What is uncertain, and how it is sampled and analysed.

    Parameters
    ----------
    inputs : tuple of UncertainParameter
        At least two, each parameter once.
    method : Method
        Sobol indices or Morris screening.
    samples : int
        Base samples of the Sobol design (a power of 2), or trajectories of Morris (at least 2).
    seed : int, optional
        Seed of the design and of the bootstrap; the same seed gives the same study.
    second_order : bool, optional
        Sobol: also the second-order indices, with almost twice the runs.
    levels : int, optional
        Morris: levels of the grid, even.
    confidence : float, optional
        Level of the confidence intervals, between 0 and 1.
    resamples : int, optional
        Bootstrap resamples behind the confidence intervals.
    failed : FailedSamples, optional
        What to do with samples without a result.
    results : tuple of str, optional
        Patterns of the scalar results analysed, as in a :class:`Sweep`.

    Raises
    ------
    InvariantViolationError
        If a value is out of its range, or the study needs more than
        :data:`~omphys.domain.sweep.MAX_POINTS` runs.
    """

    inputs: tuple[UncertainParameter, ...]
    method: Method
    samples: int
    seed: int = 1
    second_order: bool = False
    levels: int = 4
    confidence: float = 0.95
    resamples: int = 1000
    failed: FailedSamples = FailedSamples.STOP
    results: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants."""
        problem = self._problem()
        if problem:
            raise InvariantViolationError(problem)

    def _problem(self) -> str:
        names = [i.name for i in self.inputs]
        if len(set(names)) < max(2, len(names)):
            return "a sensitivity study needs at least two uncertain parameters, each once"
        if self.samples < 2:
            return f"samples must be at least 2, got {self.samples}"
        if self.seed < 0:
            return f"seed must not be negative, got {self.seed}"
        if not 0 < self.confidence < 1:
            return f"confidence must be between 0 and 1, got {self.confidence}"
        if self.resamples < 2:
            return f"resamples must be at least 2, got {self.resamples}"
        if self.method is Method.SOBOL:
            if self.samples & (self.samples - 1):
                return f"samples must be a power of 2 for sobol, got {self.samples}"
        else:
            if self.second_order:
                return "second_order needs method: sobol"
            if self.levels < 2 or self.levels % 2:
                return f"levels must be even and at least 2, got {self.levels}"
            open_ended = [i.name for i in self.inputs if not i.distribution.bounded]
            if open_ended:
                return (
                    "morris samples the ends of every range: give min and max to the normal "
                    f"distribution of {', '.join(open_ended)}"
                )
        if self.size > MAX_POINTS:
            return (
                f"the study needs {self.size} runs ({self.samples} x {self.block}), "
                f"more than {MAX_POINTS}"
            )
        return ""

    @property
    def names(self) -> tuple[str, ...]:
        """The uncertain parameters, in order."""
        return tuple(i.name for i in self.inputs)

    @property
    def block(self) -> int:
        """Runs per base sample (Sobol) or trajectory (Morris), consecutive in the design."""
        k = len(self.inputs)
        if self.method is Method.MORRIS:
            return k + 1
        return 2 * k + 2 if self.second_order else k + 2

    @property
    def size(self) -> int:
        """Number of runs."""
        return self.samples * self.block

    def sweep(self, design: Sequence[Sequence[float]]) -> Sweep:
        """Return the sweep that solves a design of the unit cube, one point per row.

        Parameters
        ----------
        design : sequence of sequence of float
            One row per run, one probability (0 to 1) per parameter.
        """
        columns = zip(*design, strict=True)
        axes = tuple(
            SweepAxis(i.name, tuple(i.distribution.quantile(p) for p in column))
            for i, column in zip(self.inputs, columns, strict=True)
        )
        return Sweep(axes, Combination.ZIP, self.results)


def _same_dimension(first: Quantity, second: Quantity) -> None:
    if first.si_unit != second.si_unit:
        msg = f"{first} and {second} do not have the same dimension"
        raise InvariantViolationError(msg)


def _check_range(low: Quantity, high: Quantity) -> None:
    _same_dimension(low, high)
    if not low.si_value < high.si_value:
        msg = f"min must be below max, got {low} and {high}"
        raise InvariantViolationError(msg)
