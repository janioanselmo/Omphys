"""Schema of a benchmark declaration file and its conversion to the domain (ADR 0047).

A module declares its benchmarks in a YAML file shipped in its package
(``ModuleManifest.benchmarks``); a repository folder may have one too
(``omphys bench --file``). The file reads::

    benchmarks: 1                      # format version
    cases:
      steel_wall:
        description: 1D wall, convective face (analytical)
        model: steel_wall.yaml         # relative to this file
        quick: true                    # part of `omphys bench --quick`
        checks:
          cooled_face:
            probes: {probe: cooled_centre, field: temperature}
            key: value                 # the default
            expected: 154.774 degC
            tolerance: 1e-6 K          # absolute (a difference), and/or
            relative_tolerance: 1e-9
      mms:
        kind: convergence              # omphys verify on the model's verification block
        model: manufactured.yaml
        rate_tolerance: 0.25

A check selects one entry of a list of the run manifest by giving the list's
name (``fields``, ``probes``, ``boundary_quantities``, ``region_quantities``,
``modes``) with the keys the entry must have (``region: null`` is the total).
``expected_from: <name>`` reads the value from the case's ``reference`` file
instead (``name: <quantity>`` lines, e.g. a ``*.local.yaml`` kept out of git);
``requires`` lists files without which the case is skipped.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from omphys.application.dto.convert import Problem
from omphys.application.dto.keys import described_errors
from omphys.domain.benchmarks import TABLES, BenchmarkCase, CaseKind, Check, Tolerance
from omphys.domain.shared import DomainError, Quantity
from omphys.domain.verification import RATE_TOLERANCE

Selector = dict[str, str | int | None]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CheckDoc(_Strict):
    """One check: a manifest list with the keys of the entry, the key read, the reference."""

    fields: Selector | None = None
    probes: Selector | None = None
    boundary_quantities: Selector | None = None
    region_quantities: Selector | None = None
    modes: Selector | None = None
    key: str = "value"
    expected: str | float | None = None
    expected_from: str | None = None
    tolerance: str | float | None = None
    relative_tolerance: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _one_table(self) -> CheckDoc:
        given = [t for t in TABLES if getattr(self, t) is not None]
        if len(given) != 1:
            msg = f"select the entry from exactly one manifest list: {', '.join(TABLES)}"
            raise ValueError(msg)
        if (self.expected is None) == (self.expected_from is None):
            msg = "give either 'expected' or 'expected_from'"
            raise ValueError(msg)
        if self.tolerance is None and self.relative_tolerance is None:
            msg = "give 'tolerance' (absolute, with a unit) or 'relative_tolerance', or both"
            raise ValueError(msg)
        return self

    @property
    def table(self) -> str:
        """The manifest list the check selects from."""
        return next(t for t in TABLES if getattr(self, t) is not None)


class CaseDoc(_Strict):
    """One benchmark case."""

    model: str
    kind: Literal["run", "convergence"] = "run"
    description: str = ""
    quick: bool = False
    requires: list[str] = Field(default_factory=list)
    reference: str | None = None
    rate_tolerance: float = Field(default=RATE_TOLERANCE, ge=0)
    checks: dict[str, CheckDoc] = Field(default_factory=dict)


class BenchmarkFileDoc(_Strict):
    """A benchmark declaration file."""

    benchmarks: Literal[1]
    cases: dict[str, CaseDoc]


def to_quantity(value: str | float, *, difference: bool = False) -> Quantity:
    """Read ``"154.774 degC"`` (or a bare number, dimensionless) as a quantity."""
    if isinstance(value, bool):
        msg = f"expected a quantity, got {value!r}"
        raise DomainError(msg)
    if isinstance(value, int | float):
        return Quantity.dimensionless(float(value))
    return Quantity.parse(value, difference=difference)


def _to_check(name: str, doc: CheckDoc) -> Check:
    absolute = None if doc.tolerance is None else to_quantity(doc.tolerance, difference=True)
    expected = None if doc.expected is None else to_quantity(doc.expected)
    if absolute is not None and expected is not None and absolute.dimension != expected.dimension:
        msg = f"check {name}: the tolerance {doc.tolerance} and {doc.expected} differ in unit"
        raise DomainError(msg)
    tolerance = Tolerance(
        absolute=0.0 if absolute is None else absolute.si_value,
        relative=doc.relative_tolerance or 0.0,
    )
    selector = getattr(doc, doc.table)
    return Check(
        name=name,
        table=doc.table,
        where=tuple(selector.items()),
        key=doc.key,
        tolerance=tolerance,
        expected=expected,
        expected_from=doc.expected_from,
    )


def to_benchmark_cases(
    data: Mapping[str, Any],
) -> tuple[tuple[BenchmarkCase, ...], tuple[Problem, ...]]:
    """Read a declaration file's content into cases.

    Parameters
    ----------
    data : Mapping
        The file read as a mapping (YAML).

    Returns
    -------
    tuple
        The cases (empty when anything is wrong) and every problem found,
        located in the file (``cases.<name>.checks.<name>``).
    """
    try:
        doc = BenchmarkFileDoc.model_validate(data)
    except ValidationError as error:
        problems = tuple(
            Problem(message, tuple(str(p) for p in location))
            for location, message in described_errors(error.errors(), BenchmarkFileDoc)
        )
        return (), problems
    cases: list[BenchmarkCase] = []
    problems_found: list[Problem] = []
    for name, case in doc.cases.items():
        where = ("cases", name)
        try:
            checks = tuple(_to_check(n, c) for n, c in case.checks.items())
            cases.append(
                BenchmarkCase(
                    name=name,
                    model=case.model,
                    kind=CaseKind(case.kind),
                    description=case.description,
                    quick=case.quick,
                    requires=tuple(case.requires),
                    reference=case.reference,
                    checks=checks,
                    rate_tolerance=case.rate_tolerance,
                )
            )
        except DomainError as error:
            problems_found.append(Problem.of(error, where))
    if problems_found:
        return (), tuple(problems_found)
    return tuple(cases), ()
