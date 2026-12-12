"""``omphys bench heat --quick`` and ``omphys report`` on a real run (ADR 0047).

The heat module's quick cases (a wall with a convective face, P1; a slab with a
uniform source, P2) have closed-form solutions the elements represent exactly,
so every check passes at round-off; the report of one of their runs is then
written from its manifest. Also under ``mpirun -n 2``.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from omphys.application.use_cases.bench_modules import Verdict
from omphys.interfaces import api
from omphys.interfaces.cli.main import app

pytestmark = pytest.mark.integration


def test_quick_heat_benchmarks_pass(shared_dir: Path) -> None:
    report = api.bench(["heat"], output_dir=shared_dir, quick=True)
    assert report.ok, report.problems
    assert {o.case.name for o in report.outcomes} == {"steel_wall", "heated_slab"}
    for outcome in report.outcomes:
        assert outcome.verdict is Verdict.PASSED, outcome
        for check in outcome.checks:
            assert check.measured is not None and check.expected is not None
            assert abs(check.measured - check.expected) <= (check.bound or 0)
    written = api.report(shared_dir / "heat" / "steel_wall", plots=False)
    assert written.ok, written.problems
    assert written.written is not None
    text = written.written.path.read_text(encoding="utf-8")
    assert "# Run report: steel_wall" in text
    assert "cooled_face" in text and "heat_transfer" in text


def test_bench_command_exits_zero(shared_dir: Path) -> None:
    result = CliRunner().invoke(app, ["bench", "heat", "--quick", "-o", str(shared_dir)])
    assert result.exit_code == 0, result.output
    if "PASS" in result.output:  # rank 0 prints
        assert "PASS heat/steel_wall" in result.output
        assert "2 case(s): 2 passed, 0 failed, 0 skipped" in result.output
