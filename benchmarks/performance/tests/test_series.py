"""Unit tests of the performance series scripts (ADR 0055); no FEM engine needed."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

from cases import PHYSICS, Case, model_yaml  # noqa: E402
from plot_series import lines_of  # noqa: E402
from preflight import check_lock, other_simulations, sleeps_after  # noqa: E402
from run_series import (  # noqa: E402
    check_same_problem,
    expand,
    load_series,
    plan,
    points,
    selected,
    summarize,
)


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
    for name in ("pilot", "final", "weak"):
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


def test_different_iterations_are_reported_for_the_iterative_solver_only() -> None:
    def pair(solver: str, iterations: int) -> list[dict[str, object]]:
        rows = [_row("omphys", 1.0, 1), _row("fenicsx", 1.0, 1)]
        for r, count in zip(rows, (iterations, 10), strict=True):
            r.update(case=f"solid-3d-p1-h0.1-{solver}", linear_solves=1, linear_iterations=count)
        return rows

    assert check_same_problem(pair("iterative", 11)) == []
    assert "iterations 30 != 10" in check_same_problem(pair("iterative", 30))[0]
    assert check_same_problem(pair("direct", 30)) == []


def test_weak_scaling_has_one_size_per_process_count() -> None:
    found = points(load_series(HERE / "series.yaml", "weak"))
    for dimension in (2, 3):
        mine = [(case.size, n) for case, n in found if case.dimension == dimension]
        assert [n for _, n in mine] == [1, 2, 4]
        load = [size**-dimension / n for size, n in mine]
        assert max(load) / min(load) < 1.25  # h^-d only follows the unknowns roughly in 3D


def test_cases_are_selected_by_patterns() -> None:
    case = Case("solid", 2, 1, 0.03, "direct")
    assert selected(case, [])
    assert selected(case, ["solid-2d"])
    assert selected(case, ["heat", "*-2d-p1-*-direct"])
    assert not selected(case, ["*-2d-p1-*-iterative"])


def test_the_blocks_of_the_night_cover_the_final_series_once() -> None:
    text = (HERE / "run_night.sh").read_text(encoding="utf-8")
    blocks = [
        line.strip().strip('"').split("|") for line in text.splitlines() if "|final|" in line
    ]
    for case in expand(load_series(HERE / "series.yaml", "final")["cases"]):
        assert sum(selected(case, patterns.split()) for _, _, patterns in blocks) == 1, case.key


def test_the_environment_is_compared_with_the_lock(tmp_path: Path) -> None:
    lock = tmp_path / "conda-lock.yml"
    entry = (
        "- {{name: {0}, manager: conda, platform: {1}, url: 'https://x/{1}/{0}-1.0-h1_0.{2}'}}\n"
    )
    lock.write_text(
        "package:\n"
        + entry.format("a", "linux-64", "conda")
        + entry.format("b", "linux-64", "tar.bz2")
        + entry.format("c", "osx-64", "conda"),
        encoding="utf-8",
    )
    meta = tmp_path / "conda-meta"
    meta.mkdir()
    (meta / "a-1.0-h1_0.json").touch()
    (meta / "b-1.0-h1_0.json").touch()
    assert check_lock(tmp_path, lock) == []
    (meta / "b-1.0-h1_0.json").rename(meta / "b-1.1-h1_0.json")
    assert check_lock(tmp_path, lock) == [
        "not installed: b-1.0-h1_0",
        "not in the lock: b-1.1-h1_0",
    ]


def test_other_simulations_leave_the_own_processes_out() -> None:
    processes = {
        1: (0, "/sbin/init"),
        10: (1, "bash run_night.sh"),
        11: (10, "micromamba run -n omphys python preflight.py"),
        12: (11, "python preflight.py"),
        20: (1, "mpirun -n 2 python model.py"),
        21: (1, "python -m http.server"),
    }
    assert other_simulations(processes, me=12) == ["pid 20: mpirun -n 2 python model.py"]


def test_sleep_setting_is_read_whatever_the_language() -> None:
    text = "Minimo: 0x00000000\nMaximo: 0xffffffff\nIncremento: 0x00000001\n"
    assert sleeps_after(text + "Alternada: 0x00000000\nContinua: 0x00000384\n") == 0
    assert sleeps_after(text + "Alternada: 0x00000708\nContinua: 0x00000384\n") == 1800
    assert sleeps_after("") is None


def test_a_line_of_a_plot_joins_only_cases_that_differ_in_the_mesh() -> None:
    base = {"tool": "omphys", "processes": 1, "physics": "heat", "solver": "direct"}
    rows = [
        {**base, "dimension": 2, "degree": 1, "dofs": 100, "wall": 1.0},
        {**base, "dimension": 2, "degree": 1, "dofs": 400, "wall": 2.0},
        {**base, "dimension": 2, "degree": 2, "dofs": 200, "wall": 3.0},
        {**base, "dimension": 3, "degree": 1, "dofs": 300, "wall": 4.0},
        {**base, "dimension": 2, "degree": 1, "dofs": 100, "wall": 5.0, "solver": "iterative"},
        {**base, "dimension": 2, "degree": 1, "dofs": 100, "wall": 6.0, "processes": 2},
        {**base, "dimension": 2, "degree": 1, "dofs": 100, "wall": 7.0, "tool": "fenicsx"},
        {**base, "dimension": 3, "degree": 2, "dofs": 100, "wall": None},
    ]
    assert lines_of(rows, "wall") == {
        (2, 1): {
            ("heat", "direct"): [(100, 1.0), (400, 2.0)],
            ("heat", "iterative"): [(100, 5.0)],
        },
        (2, 2): {("heat", "direct"): [(200, 3.0)]},
        (3, 1): {("heat", "direct"): [(300, 4.0)]},
    }
