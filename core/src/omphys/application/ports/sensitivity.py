"""Port of sensitivity analysis (ADR 0058): draw a design, compute indices from its results."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from omphys.domain.sweep import SensitivityStudy


class SensitivityUnavailableError(RuntimeError):
    """The library behind the port is not installed; the message says how to install it."""


@dataclass(frozen=True, slots=True)
class SensitivityIndex:
    """One sensitivity index of one result.

    Parameters
    ----------
    name : str
        ``S1``, ``ST``, ``S2`` (Sobol); ``mu``, ``mu_star``, ``sigma`` (Morris).
    parameter : str
        The uncertain parameter.
    value : float
        The estimate. Sobol indices are dimensionless; Morris measures have
        the unit of the result (its change across the parameter's whole range).
    half_width : float or None, optional
        Half width of its confidence interval; ``None`` when not estimated.
    other : str, optional
        The second parameter of ``S2``.
    """

    name: str
    parameter: str
    value: float
    half_width: float | None = None
    other: str = ""


class SensitivityEngine(Protocol):
    """Samples the unit cube and estimates sensitivity indices."""

    def version(self) -> str:
        """Return name and version of the library, for the record.

        Raises
        ------
        SensitivityUnavailableError
            If it is not installed.
        """
        ...

    def design(self, study: SensitivityStudy) -> list[tuple[float, ...]]:
        """Return ``study.size`` rows of the unit cube, in blocks of ``study.block`` rows."""
        ...

    def analyse(
        self,
        study: SensitivityStudy,
        design: Sequence[Sequence[float]],
        values: Sequence[float],
    ) -> tuple[SensitivityIndex, ...]:
        """Return the indices of a result, given its value at each row of whole blocks."""
        ...
