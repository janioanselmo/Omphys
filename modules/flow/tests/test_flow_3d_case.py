"""The case ``benchmarks/validation/flow_3d_open_reference``: its models and its reference."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from omphys.interfaces.api import validate

CASE = Path(__file__).parents[3] / "benchmarks/validation/flow_3d_open_reference"


@pytest.fixture
def compare(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setattr(sys, "path", list(sys.path))  # compare.py adds its folders
    path = CASE / "reference_open/compare.py"
    spec = importlib.util.spec_from_file_location("flow_3d_compare", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("name", ["duct", "cube"])
def test_the_model_is_the_one_of_the_shared_data(name: str, compare: ModuleType) -> None:
    path = CASE / f"{name}.yaml"
    assert path.read_text(encoding="utf-8") == compare.flows.MODELS[name], "run flows.py again"
    assert validate(path).ok


def test_ngsolve_gives_the_published_values(compare: ModuleType) -> None:
    ngsolve = compare.tools.read_json(compare.NGSOLVE)
    for case, published in compare.PUBLISHED.items():
        found = compare.yardstick(case, ngsolve)
        for key, value in published.items():
            assert found[key] == pytest.approx(value, rel=2e-3), (case, key)
