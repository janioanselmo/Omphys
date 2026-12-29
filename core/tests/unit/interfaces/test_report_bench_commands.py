"""``omphys report`` and ``omphys bench`` (ADR 0047), the runs replaced by fakes."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from omphys.application.use_cases.bench_modules import (
    BenchReport,
    CaseOutcome,
    CheckOutcome,
    Verdict,
)
from omphys.domain.benchmarks import BenchmarkCase, CaseKind, Check, Tolerance
from omphys.domain.shared import Quantity
from omphys.interfaces.cli import main
from omphys.interfaces.cli.main import app

runner = CliRunner()

DECLARATION = """\
benchmarks: 1
cases:
  wall:
    description: linear wall
    model: wall.yaml
    quick: true
    checks:
      face: {probes: {probe: face}, expected: 300 K, tolerance: 1e-6 K}
  mms: {kind: convergence, model: mms.yaml}
"""


def _write_results(folder: Path) -> None:
    folder.mkdir(parents=True)
    manifest = {
        "omphys_version": "0.1.0",
        "model": {"name": "wall", "file": "wall.yaml", "sha256": "abc"},
        "mesh": {"cells": 10, "vertices": 11},
        "physics": {"heat": {"type": "heat_transfer", "discretization": {"degree": 1}}},
        "engine": {"engine": "fenicsx", "unknowns": 11},
        "fields": [{"physics": "heat", "name": "temperature", "unit": "K", "min": 1, "max": 2}],
        "files": [],
    }
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_the_report_of_the_command_names_no_folder(tmp_path: Path) -> None:
    folder = tmp_path / "Ana Souza" / "wall"
    _write_results(folder)
    file = folder / "manifest.json"
    manifest = json.loads(file.read_text(encoding="utf-8"))
    manifest["engine"]["notes"] = [f"read {folder.parent / 'mesh.msh'}", f"wrote in {folder}"]
    file.write_text(json.dumps(manifest), encoding="utf-8")
    for option in ([], ["--html"]):
        assert runner.invoke(app, ["report", str(folder), *option]).exit_code == 0
    for name in ("report.md", "report.html"):
        text = (folder / name).read_text(encoding="utf-8")
        assert "read mesh.msh" in text
        for told in ("Ana Souza", str(tmp_path), str(Path.home())):
            assert told not in text, (name, told)


def test_report_writes_markdown_next_to_the_manifest(tmp_path: Path) -> None:
    _write_results(tmp_path / "wall")
    result = runner.invoke(app, ["report", str(tmp_path / "wall"), "--no-plots"])
    assert result.exit_code == 0, result.output
    assert f"ok  {tmp_path / 'wall' / 'report.md'}" in result.output
    text = (tmp_path / "wall" / "report.md").read_text(encoding="utf-8")
    assert "# Run report: wall" in text and "| heat | temperature | K | 1 | 2 |" in text


def test_report_in_html(tmp_path: Path) -> None:
    _write_results(tmp_path / "wall")
    result = runner.invoke(app, ["report", str(tmp_path / "wall" / "manifest.json"), "--html"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "wall" / "report.html").read_text(encoding="utf-8").startswith("<!DOC")


def test_report_without_a_manifest_fails(tmp_path: Path) -> None:
    result = runner.invoke(app, ["report", str(tmp_path)])
    assert result.exit_code == 1
    assert "no run manifest" in result.output


def test_bench_lists_the_cases_of_a_file(tmp_path: Path) -> None:
    folder = tmp_path / "validation"
    folder.mkdir()
    (folder / "benchmarks.yaml").write_text(DECLARATION, encoding="utf-8")
    result = runner.invoke(app, ["bench", "--list", "--file", str(folder / "benchmarks.yaml")])
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[0].startswith("validation (")
    assert "wall" in lines[1] and "run" in lines[1] and "quick" in lines[1]
    assert "1 check(s)" in lines[1] and "linear wall" in lines[1]
    assert "mms" in lines[2] and "convergence" in lines[2] and "L2/H1 rates" in lines[2]


def test_bench_lists_a_bad_declaration_as_an_error(tmp_path: Path) -> None:
    (tmp_path / "benchmarks.yaml").write_text("benchmarks: 1\n", encoding="utf-8")
    result = runner.invoke(app, ["bench", "--list", "--file", str(tmp_path / "benchmarks.yaml")])
    assert result.exit_code == 1
    assert "ERR" in result.output and "cases" in result.output


def _outcomes() -> tuple[CaseOutcome, ...]:
    check = Check(
        "face", "probes", (("probe", "face"),), "value", Tolerance(1e-6), Quantity.parse("300 K")
    )
    wall = BenchmarkCase("wall", "wall.yaml", checks=(check,), quick=True)
    mms = BenchmarkCase("mms", "mms.yaml", CaseKind.CONVERGENCE)
    private = BenchmarkCase("private", "p.yaml", checks=(check,), requires=("m.msh",))
    return (
        CaseOutcome(
            "heat",
            wall,
            Verdict.PASSED,
            (CheckOutcome("face", Verdict.PASSED, 300.0000001, 300.0, 1e-6, "K"),),
            elapsed_s=1.25,
        ),
        CaseOutcome(
            "heat",
            mms,
            Verdict.FAILED,
            (
                CheckOutcome("L2 rate", Verdict.FAILED, 2.5, 3.0, 0.25),
                CheckOutcome("H1 rate", Verdict.PASSED, 2.0, 2.0, 0.25),
            ),
            elapsed_s=3.0,
        ),
        CaseOutcome(
            "heat", private, Verdict.SKIPPED, reason="missing m.msh (data not distributed)"
        ),
    )


def _fake_bench(
    outcomes: tuple[CaseOutcome, ...], calls: list[dict[str, Any]]
) -> Callable[..., BenchReport]:
    def fake(modules: list[str], **options: Any) -> BenchReport:
        calls.append({"modules": modules, **options})
        for outcome in outcomes:
            options["on_case"](outcome)
        return BenchReport((), outcomes)

    return fake


def test_bench_prints_each_case_and_fails_when_one_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(main, "bench", _fake_bench(_outcomes(), calls))
    result = runner.invoke(app, ["bench", "heat", "--quick", "-o", str(tmp_path)])
    assert result.exit_code == 1
    assert calls[0]["modules"] == ["heat"] and calls[0]["quick"] is True
    assert calls[0]["output_dir"] == tmp_path
    out = result.output
    assert "PASS heat/wall (1.2 s)" in out
    assert "ok  face: 300.0000001 K, reference 300 K +- 1e-06 K (difference 1e-07 K)" in out
    assert "FAIL heat/mms (3.0 s)" in out
    assert "ERR L2 rate: 2.500, expected 3 (at least 2.75)" in out
    assert "SKIP heat/private: missing m.msh (data not distributed)" in out
    assert "3 case(s): 1 passed, 1 failed, 1 skipped" in out


def test_bench_passes_when_only_skips_and_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    passed, _, skipped = _outcomes()
    monkeypatch.setattr(main, "bench", _fake_bench((passed, skipped), []))
    result = runner.invoke(app, ["bench"])
    assert result.exit_code == 0, result.output
    assert "2 case(s): 1 passed, 0 failed, 1 skipped" in result.output
