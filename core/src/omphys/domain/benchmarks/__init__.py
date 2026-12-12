"""Benchmarks a module declares (RF-11) and the checks that decide them (ADR 0047).

A **benchmark case** is a model file run by ``omphys bench``, of one of two kinds:

- ``run``: the model is solved as ``omphys run`` would; each :class:`Check`
  picks one number of the run manifest (a probe, a boundary or region quantity,
  a field range, a mode) and compares it with a reference value within a
  :class:`Tolerance`;
- ``convergence``: the model's ``verification:`` block is run as ``omphys
  verify`` would (ADR 0026); the observed L2 and H1 rates must reach ``p + 1``
  and ``p`` within ``rate_tolerance``.

A case may ``require`` files that are not distributed (a mesh made by a
script, reference values kept private in a ``*.local.yaml``): without them the
case is **skipped**, never failed. Pure Python: values are SI floats, units are
checked with :class:`~omphys.domain.shared.Quantity`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from omphys.domain.shared import InvariantViolationError, Quantity
from omphys.domain.verification import RATE_TOLERANCE

TABLES = ("fields", "probes", "boundary_quantities", "region_quantities", "modes")
"""Lists of the run manifest a check can select an entry from."""

_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*$")


class CaseKind(Enum):
    """What ``omphys bench`` does with a case's model.

    Attributes
    ----------
    RUN
        Solve it (``omphys run``) and compare manifest values with references.
    CONVERGENCE
        Run its ``verification:`` block (``omphys verify``) and check the rates.
    """

    RUN = "run"
    CONVERGENCE = "convergence"


@dataclass(frozen=True, slots=True)
class Tolerance:
    """How far a measured value may be from the expected one.

    A value passes when ``|measured - expected| <= absolute + relative * |expected|``.

    Parameters
    ----------
    absolute : float, optional
        Absolute part, in the SI unit of the compared quantity.
    relative : float, optional
        Relative part (dimensionless).

    Raises
    ------
    InvariantViolationError
        If a part is negative or both are zero.
    """

    absolute: float = 0.0
    relative: float = 0.0

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if self.absolute < 0 or self.relative < 0:
            msg = "a tolerance cannot be negative"
            raise InvariantViolationError(msg)
        if self.absolute == 0 and self.relative == 0:
            msg = "give a tolerance: an absolute one (with a unit), a relative one, or both"
            raise InvariantViolationError(msg)

    def bound(self, expected: float) -> float:
        """Largest accepted difference from ``expected`` (SI)."""
        return self.absolute + self.relative * abs(expected)

    def accepts(self, measured: float, expected: float) -> bool:
        """Whether ``measured`` is within the tolerance of ``expected``."""
        return abs(measured - expected) <= self.bound(expected)


@dataclass(frozen=True, slots=True)
class Check:
    """One number of the run manifest compared with a reference value.

    Parameters
    ----------
    name : str
        Name of the check, unique in its case.
    table : str
        The manifest list the entry comes from (one of :data:`TABLES`).
    where : tuple of (str, str or int or None)
        Keys and values the entry must have, e.g. ``(("probe", "centre"),)``;
        exactly one entry must match.
    key : str
        The entry's key holding the number (``value``, ``min``, ``max``,
        ``frequency``...).
    tolerance : Tolerance
        Accepted difference.
    expected : Quantity or None, optional
        Reference value; ``None`` when it comes from the case's reference file.
    expected_from : str or None, optional
        Name of the reference value in the case's ``reference`` file.
    """

    name: str
    table: str
    where: tuple[tuple[str, str | int | None], ...]
    key: str
    tolerance: Tolerance
    expected: Quantity | None = None
    expected_from: str | None = None

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if not _NAME.match(self.name):
            msg = f"invalid check name {self.name!r}: letters, digits, '_', '.', '-'"
            raise InvariantViolationError(msg)
        if self.table not in TABLES:
            msg = f"check {self.name}: unknown table {self.table!r}; use one of {TABLES}"
            raise InvariantViolationError(msg)
        if (self.expected is None) == (self.expected_from is None):
            msg = f"check {self.name}: give either 'expected' or 'expected_from'"
            raise InvariantViolationError(msg)

    def matches(self, entry: dict[str, object]) -> bool:
        """Whether a manifest entry has every key and value of :attr:`where`."""
        return all(k in entry and entry[k] == v for k, v in self.where)

    def describe(self) -> str:
        """``probes[probe=centre].value``: where the number is read."""
        keys = ", ".join(f"{k}={'total' if v is None else v}" for k, v in self.where)
        return f"{self.table}[{keys}].{self.key}"


@dataclass(frozen=True, slots=True)
class BenchmarkCase:
    """A model file run by ``omphys bench``, with what decides whether it passes.

    Parameters
    ----------
    name : str
        Name of the case, unique in its declaration.
    model : str
        The model file, relative to the declaration file (``/`` separators).
    kind : CaseKind, optional
        ``RUN`` (compare manifest values) or ``CONVERGENCE`` (rates).
    description : str, optional
        One line on what the case shows and where its reference comes from.
    quick : bool, optional
        Whether the case is cheap enough for ``omphys bench --quick`` (seconds).
    requires : tuple of str, optional
        Files (relative to the declaration file) without which the case is skipped.
    reference : str or None, optional
        File (relative to the declaration file) of reference values by name,
        read by checks with ``expected_from``; missing: the case is skipped.
    checks : tuple of Check, optional
        The comparisons of a ``RUN`` case (at least one); none for ``CONVERGENCE``.
    rate_tolerance : float, optional
        How far below ``p + 1`` and ``p`` an observed rate may fall (``CONVERGENCE``).

    Raises
    ------
    InvariantViolationError
        If a name is malformed, checks repeat a name, a ``RUN`` case has no
        check, a ``CONVERGENCE`` case has some, or a check reads a reference
        value without a ``reference`` file.
    """

    name: str
    model: str
    kind: CaseKind = CaseKind.RUN
    description: str = ""
    quick: bool = False
    requires: tuple[str, ...] = ()
    reference: str | None = None
    checks: tuple[Check, ...] = ()
    rate_tolerance: float = RATE_TOLERANCE

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if not _NAME.match(self.name):
            msg = f"invalid case name {self.name!r}: letters, digits, '_', '.', '-'"
            raise InvariantViolationError(msg)
        if not self.model.strip():
            msg = f"case {self.name}: give the model file"
            raise InvariantViolationError(msg)
        names = [c.name for c in self.checks]
        if len(set(names)) != len(names):
            msg = f"case {self.name}: two checks have the same name"
            raise InvariantViolationError(msg)
        if self.kind is CaseKind.RUN and not self.checks:
            msg = f"case {self.name}: a run case needs at least one check"
            raise InvariantViolationError(msg)
        if self.kind is CaseKind.CONVERGENCE and self.checks:
            msg = f"case {self.name}: a convergence case checks the rates, not manifest values"
            raise InvariantViolationError(msg)
        if self.reference is None and any(c.expected_from for c in self.checks):
            msg = f"case {self.name}: 'expected_from' needs a 'reference' file"
            raise InvariantViolationError(msg)
        if self.rate_tolerance < 0:
            msg = f"case {self.name}: rate_tolerance cannot be negative"
            raise InvariantViolationError(msg)


__all__ = ["TABLES", "BenchmarkCase", "CaseKind", "Check", "Tolerance"]
