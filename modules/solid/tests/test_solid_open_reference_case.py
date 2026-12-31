"""The case ``benchmarks/validation/solid_open_reference``: its models and its reference."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from omphys.interfaces.api import validate

CASE = Path(__file__).parents[3] / "benchmarks/validation/solid_open_reference"
CASES = (
    "ring",
    "ring_fluid",
    "shell_fluid",
    "beam",
    "plate",
    "tube",
    "cylinder",
    "cook",
    "cook_rubber",
    "bar",
    "bar_rubber",
    "membrane",
    "pulse",
    "knock",
    "swing",
    "swing_rubber",
)


@pytest.fixture
def compare(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The script ``compare.py`` of the case, under a name of its own: others have one too."""
    monkeypatch.setattr(sys, "path", list(sys.path))  # compare.py adds its folders
    spec = importlib.util.spec_from_file_location(
        "solid_open_reference_compare", CASE / "reference_open/compare.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_case_is_here(compare: ModuleType) -> None:
    assert tuple(compare.solids.MODELS) == CASES == tuple(compare.solids.VARIANTS)


@pytest.mark.parametrize("case", CASES)
def test_the_model_is_the_one_of_the_shared_data(case: str, compare: ModuleType) -> None:
    path = CASE / f"models/{case}.yaml"
    written = compare.solids.MODELS[case]()
    assert path.read_text(encoding="utf-8") == written, "run solids.py again"
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]


@pytest.mark.parametrize(
    ("case", "tolerance"), [("tube", 5e-7), ("cylinder", 5e-9), ("pulse", 2e-5)]
)
def test_ngsolve_gives_the_exact_solution(
    case: str, tolerance: float, compare: ModuleType
) -> None:
    ngsolve = compare.tools.read_json(compare.NGSOLVE)
    found = compare.flat(ngsolve["runs"][case][ngsolve["yardstick"][case]])
    exact = compare.yardstick(case, ngsolve)
    gaps = compare.differences(found, exact)
    assert set(gaps) == set(exact)
    assert max(abs(gap) for gap in gaps.values()) < tolerance


def test_the_thin_ring_has_the_published_load(compare: ModuleType) -> None:
    ngsolve = compare.tools.read_json(compare.NGSOLVE)
    found = compare.flat(ngsolve["runs"]["ring"][ngsolve["yardstick"]["ring"]])
    published = compare.exact_solids.ring()
    assert found["factor_following"] == pytest.approx(published["factor_following"], rel=3e-3)
    # A load that keeps its direction acts on the outer radius and through the wall: 1 + h / R.
    a, b = compare.solids.RING_RADII
    ratio = 1 + (b - a) / ((a + b) / 2)
    assert found["factor_1"] * ratio == pytest.approx(published["factor_1"], rel=3e-3)
