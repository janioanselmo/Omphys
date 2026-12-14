"""Unit tests of the performance series scripts (ADR 0055); no FEM engine needed."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

from cases import PHYSICS, Case, model_yaml  # noqa: E402
from run_series import check_same_problem, expand, load_series, plan, summarize  # noqa: E402


@pytest.mark.parametrize("physics", PHYSICS)
@pytest.mark.parametrize("dimension", [2, 3])
@pytest.mark.parametrize("solver", ["direct", "iterative"])
def test_every_case_is_a_valid_model(physics: str, dimension: int, solver: str) -> None:
    from omphys.interfaces import api

    report = api.validate_text(model_yaml(Case(physics, dimension, 2, 0.1, solver)))
    assert report.ok, [p.message for p in report.problems]


def test_case_key_round_trip() -> None:
    case = Case("solid", 3, 2, 0.025, "iterative")
    assert case.key == "solid-3d-p2-h0.025-iterative"
    assert Case.from_key(case.key) == case


def test_case_rejects_unknown_values() -> None:
    with pytest.raises(ValueError, match="physics"):
        Case("fluid", 2, 1, 0.1)
    with pytest.raises(ValueError, match="degree"):
        Case("heat", 2, 3, 0.1)


def test_the_series_of_the_file_expand_and_skip_joule_for_plain_fenicsx() -> None:
    for name in ("pilot", "final"):
        series = load_series(HERE / "series.yaml", name)
        runs = list(plan(series))
        assert runs
        assert not any(t == "fenicsx" and c.physics == "joule" for t, c, _, _ in runs)
        cases = expand(series["cases"])
        assert len({c.key for c in cases}) == len(cases)


def _row(tool: str, wall: float, rep: int, dofs: int = 10, high: float = 1.0) -> dict[str, object]:
    return {
        "tool": tool, "case": "heat-2d-p1-h0.1-direct", "processes": 1, "ok": True,
        "warmup": rep == 0, "physics": "heat", "dimension": 2, "degree": 1, "size_m": 0.1,
        "solver": "direct", "cells": 5, "dofs": dofs, "wall_s": wall, "process_s": wall,
        "peak_rss_sum_mib": 100.0, "field_max": high,
    }  # fmt: skip


def test_summary_leaves_the_warmup_out_and_gives_the_overhead() -> None:
    rows = [_row("omphys", 9.0, 0), _row("omphys", 2.0, 1), _row("omphys", 4.0, 2)]
    rows += [_row("fenicsx", 9.0, 0), _row("fenicsx", 1.0, 1), _row("fenicsx", 1.0, 2)]
    summary = {e["tool"]: e for e in summarize(rows)}
    assert summary["omphys"]["wall_s_median"] == 3.0
    assert summary["omphys"]["runs"] == 2
    assert summary["omphys"]["overhead_ratio"] == 3.0
    assert summary["omphys"]["same_dofs"]


def test_a_different_problem_is_reported() -> None:
    same = [_row("omphys", 1.0, 1), _row("fenicsx", 1.0, 1)]
    assert check_same_problem(same) == []
    other = [_row("omphys", 1.0, 1, dofs=11, high=2.0), _row("fenicsx", 1.0, 1)]
    assert len(check_same_problem(other)) == 2
