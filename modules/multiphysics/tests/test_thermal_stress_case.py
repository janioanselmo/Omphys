"""The case ``benchmarks/validation/thermal_stress_reference``: its models and its reference."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from omphys.interfaces.api import validate

CASE = Path(__file__).parents[3] / "benchmarks/validation/thermal_stress_reference"


@pytest.fixture
def compare(monkeypatch: pytest.MonkeyPatch) -> object:
    monkeypatch.syspath_prepend(str(CASE / "reference_open"))
    monkeypatch.setattr(sys, "path", list(sys.path))  # compare.py adds its folders
    import compare  # type: ignore[import-not-found]

    return compare


@pytest.mark.parametrize("case", ["strip", "cylinder", "joint", "pad"])
def test_the_model_is_the_one_of_the_shared_data(case: str, compare: object) -> None:
    path = CASE / f"{case}.yaml"
    written = compare.two_steels.MODELS[case]()  # type: ignore[attr-defined]
    assert path.read_text(encoding="utf-8") == written, "run two_steels.py again"
    assert validate(path).ok


@pytest.mark.parametrize("case", ["strip", "cylinder"])
def test_ngsolve_gives_the_exact_solution(case: str, compare: object) -> None:
    runs = compare.tools.read_json(compare.NGSOLVE)["runs"][case]  # type: ignore[attr-defined]
    found = compare.flat(runs["p10_l8_h2.5"])  # type: ignore[attr-defined]
    exact = {k: v for k, v in compare.EXACT[case]().items() if k in found}  # type: ignore[attr-defined]
    assert len(exact) >= 13
    assert {k: found[k] for k in exact} == pytest.approx(exact, rel=1e-11)
