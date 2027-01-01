"""The numbers that the READMEs of the examples promise (test R8). No engine runs."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str) -> ModuleType:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


numbers = _load("example_numbers")
RUNS, ELSEWHERE = numbers.read_table()


def _number(value: str, read: Any = "a", **more: str) -> Any:
    return numbers.Number(value=value, says="", read=read, origin="", **more)


def _results(folder: Path, **more: Any) -> Any:
    given = {"numbers": {}, "manifest": {}, "printed": ""} | more
    return numbers.Results(folder, **given)


def test_every_example_is_run_or_says_who_runs_it() -> None:
    folders = {f.parent.relative_to(ROOT).as_posix() for f in ROOT.glob("examples/*/*/README.md")}
    run = {run.model.rpartition("/")[0] for run in RUNS if not (run.set or run.replace)}
    assert folders - run == {f"examples/{name.replace('.', '/')}" for name in ELSEWHERE}
    assert all(len(reason) > 20 for reason in ELSEWHERE.values())


@pytest.mark.parametrize("run", RUNS, ids=lambda run: run.name)
def test_the_table_says_what_the_readme_says(run: Any) -> None:
    model = (ROOT / run.model).read_text(encoding="utf-8")
    numbers.changed(model, run)  # each text to change is there once
    for name in run.set:
        assert f"\n  {name}:" in model
    for number in run.numbers:
        readme = (ROOT / (number.readme or run.readme)).read_text(encoding="utf-8")
        # a line of the README may end anywhere in a sentence
        assert " ".join(number.says.split()) in " ".join(readme.split())
        printed = number.says.replace(" ", "")  # 10 952
        assert number.digits in printed or number.digits.rstrip("0").rstrip(".") in printed
        assert number.origin
        assert bool(number.tolerance) == bool(number.why)
        assert numbers.accepted(number) >= 0


def test_a_run_that_is_only_to_finish_promises_no_number() -> None:
    silent = {run.name for run in RUNS if not run.numbers}
    assert silent == {"thermal.copper_slab", "thermal.fin_sweep", "thermal.wall_sweep"}


@pytest.mark.parametrize(
    ("value", "accepted"),
    [("58.66 degC", 0.005), ("264 mm^3", 0.5), ("1.44e4", 50.0), ("-3.856e-6 mol", 5e-10)],
)
def test_half_a_unit_of_the_last_digit_is_accepted(value: str, accepted: float) -> None:
    assert numbers.accepted(_number(value)) == pytest.approx(accepted)


def test_a_tolerance_is_in_the_unit_of_the_value() -> None:
    assert numbers.accepted(_number("20 degC", tolerance="0.2 K", why="x")) == 0.2
    with pytest.raises(ValueError, match="unit of the value"):
        numbers.accepted(_number("20 mm", tolerance="0.2 um", why="x"))


@pytest.mark.parametrize(("found", "ok"), [(58.6649, True), (58.6651, False), (None, False)])
def test_a_number_is_right_when_it_rounds_to_that_of_the_readme(
    found: float | None, ok: bool
) -> None:
    assert numbers.Verdict("x", _number("58.66 degC"), found).ok is ok


TABLE = """time [s],probe,velocity[0] [m/s],temperature [K]
0.0,a,1.0,300.0
10.0,a,3.0,320.0
20.0,a,2.0,340.0
10.0,b,0.0,0.0
"""


@pytest.mark.parametrize(
    ("value", "reading", "found"),
    [
        ("46.85 degC", {"column": "temperature [K]", "at": {"probe": "a", "time [s]": 10}}, 46.85),
        ("3 m/s", {"column": "velocity[0] [m/s]", "take": "max"}, 3.0),
        ("320 K", {"column": "temperature [K]", "at": {"probe": "a"}, "take": "mean"}, 320.0),
        ("10 s", {"column": "velocity[0] [m/s]", "take": "where max time [s]"}, 10.0),
        (
            "15 s",
            {"column": "temperature [K]", "at": {"probe": "a"}, "take": "when 330 time [s]"},
            15.0,
        ),
    ],
)
def test_it_reads_a_table(
    tmp_path: Path, value: str, reading: dict[str, Any], found: float
) -> None:
    (tmp_path / "t.csv").write_text(TABLE, encoding="utf-8")
    number = _number(value, {"file": "t.csv", **reading})
    assert numbers.value_of(_results(tmp_path), number) == pytest.approx(found)


def test_it_does_not_choose_between_two_rows(tmp_path: Path) -> None:
    (tmp_path / "t.csv").write_text(TABLE, encoding="utf-8")
    number = _number("1 K", {"file": "t.csv", "column": "temperature [K]", "at": {"probe": "a"}})
    with pytest.raises(ValueError, match="3 rows"):
        numbers.value_of(_results(tmp_path), number)


def test_it_reads_the_manifest_what_was_printed_and_a_formula(tmp_path: Path) -> None:
    results = _results(
        tmp_path,
        numbers={"heat": [30.0, "W"], "hot": [320.0, "K"]},
        manifest={"rounds": [{"cells": 90}]},
        printed="joule.joule_power (total): 2.87 W\n",
    )
    assert numbers.value_of(results, _number("90", {"manifest": "rounds.0.cells"})) == 90
    printed = {"printed": r"power \(total\): (\S+) W", "unit": "W"}
    assert numbers.value_of(results, _number("2870 mW", printed)) == pytest.approx(2870)
    flux = _number("1.5 W/cm^2", {"q": "heat", "a": "20 cm^2"}, formula="q/a")
    assert numbers.value_of(results, flux) == pytest.approx(1.5)
    rise = _number("20 K", {"hot": "hot", "start": "300 K"}, formula="hot - start")
    assert numbers.value_of(results, rise) == pytest.approx(20)
    with pytest.raises(ValueError, match="no number 'cold'"):
        numbers.value_of(results, _number("1 K", "cold"))


def test_a_run_that_fails_and_a_number_that_is_gone_are_differences(tmp_path: Path) -> None:
    run = numbers.Run("x.y", "examples/x/y/model.yaml", numbers=(_number("1 K", "gone"),))
    out = tmp_path / "out" / "x.y"
    out.mkdir(parents=True)
    (out / "printed.txt").write_text("", encoding="utf-8")
    for status, problem in (("done", "no number 'gone'"), ("failed with 1", "did not converge")):
        told = {"status": status, "seconds": 1, "message": "a\ndid not converge"}
        (out / "status.json").write_text(json.dumps(told), encoding="utf-8")
        (verdict,) = numbers.check(run, tmp_path)
        assert not verdict.ok
        assert problem in verdict.problem
        assert "**differs**" in numbers.report([verdict])


def test_a_change_must_be_in_the_model_once() -> None:
    run = numbers.Run("x", "x/model.yaml", replace={"degree: 2": "degree: 1"})
    assert numbers.changed("a: {degree: 2}", run) == "a: {degree: 1}"
    for text in ("a", "degree: 2, degree: 2"):
        with pytest.raises(ValueError, match="times in"):
            numbers.changed(text, run)
