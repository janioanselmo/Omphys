"""Use case: run the benchmarks the modules declare and decide each one (ADR 0047, RF-11, RF-28).

Each installed module may declare benchmark cases in a file of its package
(:class:`~omphys.domain.modules.manifest.ModuleManifest` ``benchmarks``); a
declaration file can also be given by hand (a repository folder such as
``benchmarks/validation``). A case is:

- **skipped** when a file it ``requires``, or its ``reference`` file, is
  missing (private data, a mesh made by a script): never a failure;
- **passed** when every check holds (``run``) or both rates reach the expected
  ones (``convergence``);
- **failed** otherwise, also when the model cannot be run or a check cannot
  find its entry in the manifest.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from omphys.application.dto.benchmarks import to_benchmark_cases, to_quantity
from omphys.application.dto.convert import Problem
from omphys.application.ports.benchmarks import (
    BenchmarkDeclaration,
    BenchmarkSource,
    CaseRunner,
    MappingReader,
)
from omphys.domain.benchmarks import BenchmarkCase, CaseKind, Check
from omphys.domain.shared import DomainError, Quantity, si_symbol


class Verdict(Enum):
    """Outcome of a check or a case."""

    PASSED = "pass"
    FAILED = "fail"
    SKIPPED = "skip"


@dataclass(frozen=True, slots=True)
class CheckOutcome:
    """A check decided.

    Parameters
    ----------
    name : str
        The check (``L2 rate``/``H1 rate`` for a convergence case).
    verdict : Verdict
        Passed or failed.
    measured, expected : float or None
        The values compared, SI (``None`` when not found).
    bound : float or None
        Largest accepted difference (a rate: how far below ``expected``).
    unit : str
        SI unit of the values (empty when dimensionless).
    message : str, optional
        Why the check failed without a value, e.g. no entry in the manifest.
    """

    name: str
    verdict: Verdict
    measured: float | None = None
    expected: float | None = None
    bound: float | None = None
    unit: str = ""
    message: str = ""


@dataclass(frozen=True, slots=True)
class CaseOutcome:
    """A case run (or skipped) and decided.

    Parameters
    ----------
    suite : str
        The module (or declaration file) of the case.
    case : BenchmarkCase
        The case.
    verdict : Verdict
        Passed, failed or skipped.
    checks : tuple of CheckOutcome, optional
        Each check decided.
    reason : str, optional
        Why it was skipped, or why it failed before any check.
    elapsed_s : float, optional
        Wall time of the run, in s.
    """

    suite: str
    case: BenchmarkCase
    verdict: Verdict
    checks: tuple[CheckOutcome, ...] = ()
    reason: str = ""
    elapsed_s: float = 0.0


@dataclass(frozen=True, slots=True)
class Suite:
    """The cases of one declaration, or why they could not be read."""

    name: str
    file: Path | None
    cases: tuple[BenchmarkCase, ...] = ()
    problems: tuple[Problem, ...] = ()


@dataclass(frozen=True, slots=True)
class BenchReport:
    """Result of :func:`run_benchmarks`.

    Parameters
    ----------
    suites : tuple of Suite
        The declarations read.
    outcomes : tuple of CaseOutcome
        One per case run or skipped, in order.
    problems : tuple of Problem
        Declarations that could not be read, modules asked for but not found.
    """

    suites: tuple[Suite, ...]
    outcomes: tuple[CaseOutcome, ...] = ()
    problems: tuple[Problem, ...] = ()

    def count(self, verdict: Verdict) -> int:
        """Return the number of cases with ``verdict``."""
        return sum(1 for o in self.outcomes if o.verdict is verdict)

    @property
    def ok(self) -> bool:
        """Whether nothing failed and every declaration was read (skipped cases are fine)."""
        return not self.problems and self.count(Verdict.FAILED) == 0


def read_suites(
    declarations: Iterable[BenchmarkDeclaration], wanted: Sequence[str] = ()
) -> tuple[tuple[Suite, ...], tuple[Problem, ...]]:
    """Read the declarations into suites, keeping the ones asked for.

    Parameters
    ----------
    declarations : iterable of BenchmarkDeclaration
        From a :class:`BenchmarkSource` (and files given by hand).
    wanted : sequence of str, optional
        Module names to keep; every declaration when empty. A name with no
        module, or a module that declares nothing, is a problem.

    Returns
    -------
    tuple
        The suites (modules declaring nothing are left out unless asked for)
        and the problems found.
    """
    found = list(declarations)
    problems: list[Problem] = []
    by_name = {d.suite: d for d in found}
    for name in wanted:
        if name not in by_name:
            known = ", ".join(sorted(by_name)) or "none"
            problems.append(Problem(f"module {name!r} is not installed (installed: {known})"))
    chosen = [d for d in found if not wanted or d.suite in wanted]
    suites: list[Suite] = []
    for declaration in chosen:
        origin = str(declaration.file) if declaration.file is not None else declaration.suite
        if declaration.problems:
            problems.extend(
                Problem(f"{declaration.suite}: {p}", origin=origin) for p in declaration.problems
            )
            continue
        if declaration.file is None or declaration.data is None:
            if wanted:
                problems.append(Problem(f"module {declaration.suite!r} declares no benchmarks"))
            continue
        cases, found_problems = to_benchmark_cases(declaration.data)
        located = tuple(
            Problem(f"{declaration.suite}: {p.message}", p.location, origin=origin)
            for p in found_problems
        )
        problems.extend(located)
        suites.append(Suite(declaration.suite, declaration.file, cases, located))
    return tuple(suites), tuple(problems)


def list_benchmarks(
    source: BenchmarkSource,
    *,
    modules: Sequence[str] = (),
    extra: Iterable[BenchmarkDeclaration] = (),
) -> BenchReport:
    """Read the declarations without running anything (``omphys bench --list``)."""
    suites, problems = _suites(source, modules, extra)
    return BenchReport(suites, (), problems)


def run_benchmarks(
    source: BenchmarkSource,
    runner: CaseRunner,
    reader: MappingReader,
    output_dir: Path,
    *,
    modules: Sequence[str] = (),
    extra: Iterable[BenchmarkDeclaration] = (),
    quick: bool = False,
    exists: Callable[[Path], bool] = Path.exists,
    clock: Callable[[], float] = time.perf_counter,
    on_case: Callable[[CaseOutcome], None] | None = None,
) -> BenchReport:
    """Run the declared benchmark cases and decide each one.

    Parameters
    ----------
    source : BenchmarkSource
        The modules' declarations.
    runner : CaseRunner
        Runs a case's model (``omphys run``) or its convergence study (``omphys verify``).
    reader : MappingReader
        Reads a case's ``reference`` file (``name: quantity`` lines).
    output_dir : Path
        The runs go to ``<output_dir>/<suite>/<case>``.
    modules : sequence of str, optional
        Modules to run; every module with a declaration when empty.
    extra : iterable of BenchmarkDeclaration, optional
        Declaration files given by hand (``omphys bench --file``).
    quick : bool, optional
        Only the cases marked ``quick``.
    exists : callable, optional
        Whether a file exists (tests replace it).
    clock : callable, optional
        Wall clock, in s.
    on_case : callable, optional
        Called with each outcome as soon as it is known (for printing).

    Returns
    -------
    BenchReport
        Every outcome; ``report.ok`` is false when a case failed or a
        declaration could not be read.
    """
    suites, problems = _suites(source, modules, extra)
    outcomes: list[CaseOutcome] = []
    for suite in suites:
        assert suite.file is not None
        folder = suite.file.parent
        for case in suite.cases:
            if quick and not case.quick:
                continue
            outcome = _run_case(
                suite.name, case, folder, output_dir, runner, reader, exists, clock
            )
            outcomes.append(outcome)
            if on_case is not None:
                on_case(outcome)
    return BenchReport(suites, tuple(outcomes), problems)


def _suites(
    source: BenchmarkSource, modules: Sequence[str], extra: Iterable[BenchmarkDeclaration]
) -> tuple[tuple[Suite, ...], tuple[Problem, ...]]:
    """Return the modules' suites (all, or those asked for), then the files given by hand.

    With files given by hand and no module named, only the files are read.
    """
    given = list(extra)
    found = source.declarations() if modules or not given else []
    suites, problems = read_suites(found, modules)
    more, more_problems = read_suites(given)
    return suites + more, problems + more_problems


def _safe_folder(name: str) -> str:
    """Return a folder name for a suite (a file path given by hand is made safe)."""
    return "".join(c if c.isalnum() or c in "_-." else "_" for c in name).strip("_") or "suite"


def _run_case(
    suite: str,
    case: BenchmarkCase,
    folder: Path,
    output_dir: Path,
    runner: CaseRunner,
    reader: MappingReader,
    exists: Callable[[Path], bool],
    clock: Callable[[], float],
) -> CaseOutcome:
    missing = [name for name in case.requires if not exists(folder / name)]
    if case.reference is not None and not exists(folder / case.reference):
        missing.append(case.reference)
    if missing:
        reason = f"missing {', '.join(missing)} (data not distributed)"
        return CaseOutcome(suite, case, Verdict.SKIPPED, reason=reason)
    reference: Mapping[str, Any] = {}
    if case.reference is not None:
        read = reader.read(folder / case.reference)
        if read is None:
            reason = f"cannot read the reference file {case.reference}"
            return CaseOutcome(suite, case, Verdict.FAILED, reason=reason)
        reference = read
    model = folder / case.model
    started = clock()
    if case.kind is CaseKind.CONVERGENCE:
        study = runner.verify(model)
        elapsed = clock() - started
        if study.problems:
            reason = "; ".join(study.problems)
            return CaseOutcome(suite, case, Verdict.FAILED, reason=reason, elapsed_s=elapsed)
        checks = tuple(
            _rate_check(name, rate, expected, case.rate_tolerance)
            for name, rate, expected in (
                ("L2 rate", study.l2_rate, study.expected[0]),
                ("H1 rate", study.h1_rate, study.expected[1]),
            )
        )
    else:
        run = runner.run(model, output_dir / _safe_folder(suite) / case.name)
        elapsed = clock() - started
        if run.manifest is None:
            reason = "; ".join(run.problems) or "the run wrote no manifest"
            return CaseOutcome(suite, case, Verdict.FAILED, reason=reason, elapsed_s=elapsed)
        checks = tuple(evaluate(check, run.manifest, reference) for check in case.checks)
    passed = all(c.verdict is Verdict.PASSED for c in checks)
    verdict = Verdict.PASSED if passed else Verdict.FAILED
    return CaseOutcome(suite, case, verdict, checks, elapsed_s=elapsed)


def _rate_check(name: str, rate: float, expected: int, tolerance: float) -> CheckOutcome:
    """Decide a convergence rate: it must reach ``expected - tolerance``."""
    passed = not math.isnan(rate) and rate >= expected - tolerance
    verdict = Verdict.PASSED if passed else Verdict.FAILED
    return CheckOutcome(name, verdict, rate, float(expected), tolerance)


def evaluate(
    check: Check, manifest: Mapping[str, Any], reference: Mapping[str, Any]
) -> CheckOutcome:
    """Decide one check against a run manifest.

    Parameters
    ----------
    check : Check
        The check.
    manifest : Mapping
        The run manifest (``manifest.json``).
    reference : Mapping
        The case's reference values by name (for ``expected_from``).

    Returns
    -------
    CheckOutcome
        Passed when exactly one entry matches, it has the key with a number
        of the expected unit, and the number is within the tolerance.
    """

    def failed(message: str) -> CheckOutcome:
        return CheckOutcome(check.name, Verdict.FAILED, message=message)

    entries = manifest.get(check.table) or []
    matching = [e for e in entries if isinstance(e, dict) and check.matches(e)]
    if len(matching) != 1:
        found = "no entry" if not matching else f"{len(matching)} entries"
        hint = "" if not matching else "; add keys (study, step, physics...) to select one"
        return failed(f"{found} of {check.describe()} in the manifest{hint}")
    entry = matching[0]
    measured = entry.get(check.key)
    if isinstance(measured, bool) or not isinstance(measured, int | float):
        keys = ", ".join(k for k, v in entry.items() if isinstance(v, int | float))
        return failed(f"{check.describe()} is not a number (numbers: {keys})")
    unit_key = "frequency_unit" if check.key == "frequency" else "unit"
    unit = str(entry.get(unit_key, ""))
    try:
        expected = _expected(check, reference)
        measured_quantity = Quantity.of(float(measured), "" if unit == "1" else unit)
    except DomainError as error:
        return failed(str(error))
    if expected.dimension != measured_quantity.dimension:
        return failed(f"{check.describe()} is in {unit or '1'}, the reference is not")
    value, target = measured_quantity.si_value, expected.si_value
    passed = check.tolerance.accepts(value, target)
    verdict = Verdict.PASSED if passed else Verdict.FAILED
    return CheckOutcome(
        check.name,
        verdict,
        value,
        target,
        check.tolerance.bound(target),
        si_symbol(measured_quantity.si_unit),
    )


def _expected(check: Check, reference: Mapping[str, Any]) -> Quantity:
    """Return a check's reference value: from the declaration or the reference file."""
    if check.expected is not None:
        return check.expected
    assert check.expected_from is not None
    if check.expected_from not in reference:
        msg = f"the reference file has no value {check.expected_from!r}"
        raise DomainError(msg)
    value = reference[check.expected_from]
    if not isinstance(value, str | int | float):
        msg = f"reference value {check.expected_from!r} must be a quantity such as '1.5 W'"
        raise DomainError(msg)
    return to_quantity(value)
