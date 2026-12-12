"""``omphys bench`` without the engine: declarations, checks, pass/fail/skip (ADR 0047)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from omphys.application.dto.benchmarks import to_benchmark_cases
from omphys.application.ports.benchmarks import (
    BenchmarkDeclaration,
    ConvergenceOutcome,
    RunOutcome,
)
from omphys.application.use_cases.bench_modules import (
    Verdict,
    evaluate,
    list_benchmarks,
    run_benchmarks,
)
from omphys.domain.benchmarks import CaseKind

DECLARATION: dict[str, Any] = {
    "benchmarks": 1,
    "cases": {
        "wall": {
            "description": "linear wall",
            "model": "wall.yaml",
            "quick": True,
            "checks": {
                "face": {
                    "probes": {"probe": "face", "field": "temperature"},
                    "expected": "154.774 degC",
                    "tolerance": "0.001 K",
                },
                "flow": {
                    "boundary_quantities": {"name": "heat_flow", "boundary": "cold"},
                    "expected": "269.548 W",
                    "relative_tolerance": 1e-5,
                },
            },
        },
        "mms": {"kind": "convergence", "model": "mms.yaml", "rate_tolerance": 0.1},
        "private": {
            "model": "private.yaml",
            "requires": ["mesh.msh"],
            "reference": "ref.local.yaml",
            "checks": {
                "gap": {"probes": {"probe": "gap"}, "expected_from": "gap_t", "tolerance": "0.1 K"}
            },
        },
    },
}

MANIFEST: dict[str, Any] = {
    "probes": [
        {"study": "s", "probe": "face", "field": "temperature", "unit": "K", "value": 427.9245},
        {"study": "s", "probe": "gap", "field": "temperature", "unit": "K", "value": 301.0},
        {"study": "s", "probe": "line", "kind": "line", "unit": "K", "min": 1.0, "max": 2.0},
    ],
    "boundary_quantities": [
        {"name": "heat_flow", "boundary": "cold", "unit": "W", "value": 269.549},
        {"name": "heat_flow", "boundary": "hot", "unit": "W", "value": -269.549},
    ],
    "modes": [{"mode": 1, "frequency": 12.5, "frequency_unit": "Hz", "eigenvalue": 6168.5}],
}


class FakeSource:
    def __init__(self, *declarations: BenchmarkDeclaration) -> None:
        self.found = list(declarations)

    def declarations(self) -> list[BenchmarkDeclaration]:
        return self.found


class FakeRunner:
    def __init__(self, manifest: Mapping[str, Any] | None = None, rates: float = 3.0) -> None:
        self.manifest = manifest if manifest is not None else MANIFEST
        self.rates = rates
        self.runs: list[tuple[Path, Path]] = []
        self.verified: list[Path] = []

    def run(self, model: Path, output_dir: Path) -> RunOutcome:
        self.runs.append((model, output_dir))
        return RunOutcome(self.manifest)

    def verify(self, model: Path) -> ConvergenceOutcome:
        self.verified.append(model)
        return ConvergenceOutcome(self.rates, self.rates - 1, (3, 2))


class FakeReader:
    def __init__(self, values: Mapping[str, Any] | None) -> None:
        self.values = values

    def read(self, path: Path) -> Mapping[str, Any] | None:
        return self.values


HERE = Path("/bench/heat/benchmarks.yaml")


def _heat(data: Mapping[str, Any] = DECLARATION) -> BenchmarkDeclaration:
    return BenchmarkDeclaration("heat", HERE, data)


def _bench(
    *,
    runner: FakeRunner | None = None,
    reader: FakeReader | None = None,
    present: tuple[str, ...] = (),
    **options: Any,
) -> Any:
    found = {HERE.parent / name for name in present}
    return run_benchmarks(
        FakeSource(_heat(), BenchmarkDeclaration("solid", None, None)),
        runner or FakeRunner(),
        reader or FakeReader({"gap_t": "301.05 K"}),
        Path("/out"),
        exists=lambda path: path in found,
        clock=iter(range(100)).__next__,
        **options,
    )


def test_declaration_is_read_into_cases() -> None:
    cases, problems = to_benchmark_cases(DECLARATION)
    assert problems == ()
    wall, mms, private = cases
    assert wall.quick and wall.kind is CaseKind.RUN
    face = wall.checks[0]
    assert face.table == "probes"
    assert face.where == (("probe", "face"), ("field", "temperature"))
    assert face.expected is not None
    assert face.expected.si_value == pytest.approx(427.924)
    assert face.tolerance.absolute == pytest.approx(0.001)  # a difference, not 0.001 degC
    assert wall.checks[1].tolerance.relative == 1e-5
    assert mms.kind is CaseKind.CONVERGENCE and mms.rate_tolerance == 0.1
    assert private.requires == ("mesh.msh",) and private.checks[0].expected_from == "gap_t"


@pytest.mark.parametrize(
    ("check", "message"),
    [
        ({"expected": "1 K", "tolerance": "1 K"}, "exactly one manifest list"),
        ({"probes": {}, "fields": {}, "expected": "1 K", "tolerance": "1 K"}, "exactly one"),
        ({"probes": {}, "tolerance": "1 K"}, "either 'expected'"),
        ({"probes": {}, "expected": "1 K"}, "give 'tolerance'"),
        ({"probes": {}, "expected": "1 K", "tolerance": "1 W"}, "differ in unit"),
        ({"probes": {}, "expected": "1 K", "tolerance": "1 parsec"}, "differ in unit"),
        ({"probes": {}, "expected": "one", "tolerance": "1 K"}, "cannot read quantity"),
    ],
)
def test_bad_checks_are_problems(check: dict[str, Any], message: str) -> None:
    data = {"benchmarks": 1, "cases": {"c": {"model": "m.yaml", "checks": {"x": check}}}}
    cases, problems = to_benchmark_cases(data)
    assert cases == ()
    assert problems
    assert message in " ".join(p.message for p in problems)


def test_declaration_shape_problems_are_located() -> None:
    data = {"benchmarks": 2, "cases": {"c": {"modle": "m.yaml"}}}
    _, problems = to_benchmark_cases(data)
    fields = {p.field for p in problems}
    assert "benchmarks" in fields
    assert "cases.c.modle" in fields


def test_a_run_case_passes_when_every_check_holds() -> None:
    runner = FakeRunner()
    report = _bench(runner=runner, quick=True)
    (wall,) = [o for o in report.outcomes if o.case.name == "wall"]
    assert wall.verdict is Verdict.PASSED
    face, flow = wall.checks
    assert face.measured == pytest.approx(427.9245)
    assert face.expected == pytest.approx(427.924)
    assert face.bound == pytest.approx(0.001)
    assert face.unit == "K" and flow.unit == "W"
    assert runner.runs[0] == (HERE.parent / "wall.yaml", Path("/out/heat/wall"))


def test_quick_runs_only_quick_cases_and_all_runs_every_case() -> None:
    quick = _bench(quick=True)
    assert [o.case.name for o in quick.outcomes] == ["wall"]
    every = _bench(present=("mesh.msh", "ref.local.yaml"))
    assert [o.case.name for o in every.outcomes] == ["wall", "mms", "private"]
    assert every.ok
    assert every.count(Verdict.PASSED) == 3


def test_a_check_out_of_tolerance_fails_the_case() -> None:
    manifest = {**MANIFEST, "probes": [{**MANIFEST["probes"][0], "value": 427.93}]}
    report = _bench(runner=FakeRunner(manifest), quick=True)
    (wall,) = report.outcomes
    assert wall.verdict is Verdict.FAILED
    assert wall.checks[0].verdict is Verdict.FAILED
    assert wall.checks[1].verdict is Verdict.PASSED
    assert not report.ok


def test_missing_private_data_skips_and_never_fails() -> None:
    report = _bench(present=("mesh.msh",))
    (private,) = [o for o in report.outcomes if o.case.name == "private"]
    assert private.verdict is Verdict.SKIPPED
    assert "ref.local.yaml" in private.reason
    assert report.ok
    assert _bench().count(Verdict.SKIPPED) == 1


def test_reference_values_come_from_the_reference_file() -> None:
    present = ("mesh.msh", "ref.local.yaml")
    bad = _bench(present=present, reader=FakeReader({"gap_t": "305 K"}))
    (private,) = [o for o in bad.outcomes if o.case.name == "private"]
    assert private.verdict is Verdict.FAILED
    assert private.checks[0].expected == pytest.approx(305.0)
    missing = _bench(present=present, reader=FakeReader({}))
    (private,) = [o for o in missing.outcomes if o.case.name == "private"]
    assert "no value 'gap_t'" in private.checks[0].message
    unreadable = _bench(present=present, reader=FakeReader(None))
    (private,) = [o for o in unreadable.outcomes if o.case.name == "private"]
    assert private.verdict is Verdict.FAILED and "cannot read" in private.reason


def test_convergence_case_checks_both_rates() -> None:
    present = ("mesh.msh", "ref.local.yaml")
    good = _bench(present=present)
    (mms,) = [o for o in good.outcomes if o.case.name == "mms"]
    assert mms.verdict is Verdict.PASSED
    assert [c.name for c in mms.checks] == ["L2 rate", "H1 rate"]
    assert mms.checks[0].bound == 0.1
    slow = _bench(present=present, runner=FakeRunner(rates=2.85))
    (mms,) = [o for o in slow.outcomes if o.case.name == "mms"]
    assert mms.verdict is Verdict.FAILED


def test_a_run_that_fails_fails_the_case() -> None:
    class Broken(FakeRunner):
        def run(self, model: Path, output_dir: Path) -> RunOutcome:
            return RunOutcome(None, ("mesh: no such file",))

        def verify(self, model: Path) -> ConvergenceOutcome:
            return ConvergenceOutcome(math.nan, math.nan, (0, 0), ("engine missing",))

    report = _bench(runner=Broken(), present=("mesh.msh", "ref.local.yaml"))
    assert [o.verdict for o in report.outcomes] == [Verdict.FAILED] * 3
    assert report.outcomes[0].reason == "mesh: no such file"
    assert report.outcomes[1].reason == "engine missing"


def test_entries_not_found_or_ambiguous_fail_with_a_hint() -> None:
    cases, _ = to_benchmark_cases(
        {
            "benchmarks": 1,
            "cases": {
                "c": {
                    "model": "m.yaml",
                    "checks": {
                        "none": {"fields": {"name": "u"}, "expected": "1", "tolerance": 1},
                        "two": {
                            "boundary_quantities": {"name": "heat_flow"},
                            "expected": "1 W",
                            "tolerance": "1 W",
                        },
                        "text": {
                            "probes": {"probe": "face"},
                            "key": "field",
                            "expected": "1 K",
                            "tolerance": "1 K",
                        },
                        "unit": {
                            "probes": {"probe": "face"},
                            "expected": "1 W",
                            "tolerance": "1 W",
                        },
                        "freq": {
                            "modes": {"mode": 1},
                            "key": "frequency",
                            "expected": "12.5 Hz",
                            "relative_tolerance": 1e-9,
                        },
                    },
                }
            },
        }
    )
    none, two, text, unit, freq = (evaluate(c, MANIFEST, {}) for c in cases[0].checks)
    assert "no entry of fields[name=u].value" in none.message
    assert "2 entries" in two.message and "add keys" in two.message
    assert "not a number" in text.message
    assert "is in K" in unit.message
    assert freq.verdict is Verdict.PASSED and freq.unit == "1/s"


def test_modules_asked_for_must_exist_and_declare_benchmarks() -> None:
    source = FakeSource(_heat(), BenchmarkDeclaration("solid", None, None))
    report = list_benchmarks(source, modules=("solid", "optics"))
    messages = [p.message for p in report.problems]
    assert any("'optics' is not installed" in m for m in messages)
    assert any("'solid' declares no benchmarks" in m for m in messages)
    every = list_benchmarks(source)
    assert [s.name for s in every.suites] == ["heat"] and every.ok


def test_files_given_by_hand_run_alone_unless_modules_are_named() -> None:
    validation = BenchmarkDeclaration("validation", Path("/repo/v/benchmarks.yaml"), DECLARATION)
    source = FakeSource(_heat())
    alone = list_benchmarks(source, extra=[validation])
    assert [s.name for s in alone.suites] == ["validation"]
    both = list_benchmarks(source, modules=("heat",), extra=[validation])
    assert [s.name for s in both.suites] == ["heat", "validation"]


def test_unreadable_declarations_are_problems() -> None:
    broken = BenchmarkDeclaration("heat", HERE, None, ("cannot read it",))
    wrong = BenchmarkDeclaration("pde", HERE, {"benchmarks": 1})
    report = list_benchmarks(FakeSource(broken, wrong))
    assert not report.ok
    assert report.problems[0].message == "heat: cannot read it"
    assert "cases" in report.problems[1].field
