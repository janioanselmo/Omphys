"""The public names of 1.x are all here, or are listed as gone on purpose (test C4)."""

from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
LAST = "1.6.3"


def _load(name: str) -> ModuleType:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


public_api = _load("public_api")


@pytest.fixture(scope="module")
def old() -> dict[str, Any]:
    found: dict[str, Any] = public_api.stored(LAST)
    return found


def test_what_programs_of_1_x_use_is_here_or_gone_on_purpose(old: dict[str, Any]) -> None:
    found = set(public_api.breaks(old, public_api.snapshot()))
    meant = public_api.intended()
    assert found - meant.keys() == set(), "a break for who uses 1.x: undo it, or list its reason"
    assert meant.keys() - found == set(), "listed as a break, and it is none"
    assert all(entry["change"] and entry["source"] for entry in meant.values())


def test_the_list_has_what_the_guides_use(old: dict[str, Any]) -> None:
    api = old["python"]["omphys.interfaces.api"]
    assert {"run", "sweep", "validate", "migrate", "report", "RunReport"} <= api.keys()
    assert "Path" not in api and "dataclass" not in api
    assert ["output_dir", "POSITIONAL_OR_KEYWORD", "None"] in api["run"]["parameters"]
    assert "manifest" in api["RunReport"]["attributes"]
    assert "RunnerConfig" in old["python"]["omphys_runner"]
    assert {"MODEL", "--output", "-o", "--set"} <= old["commands"]["omphys run"].keys()
    assert "omphys engine-file write" in old["commands"]


def _run(names: dict[str, Any]) -> dict[str, Any]:
    found: dict[str, Any] = names["python"]["omphys.interfaces.api"]["run"]
    return found


def test_each_kind_of_break_is_seen(old: dict[str, Any]) -> None:
    def said(change: Any) -> list[str]:
        new = copy.deepcopy(old)
        change(new)
        return [what.partition(": ")[2] for what in public_api.breaks(old, new)]

    api = "omphys.interfaces.api"
    assert said(lambda _: None) == []
    assert said(lambda n: n["python"][api].pop("run")) == ["is gone"]
    assert said(lambda n: _run(n).update(kind="class")) == ["is a class, it was a function"]
    assert said(lambda n: n["python"][api]["RunReport"]["attributes"].remove("ok")) == [
        "attribute ok is gone"
    ]
    extra = ["more", "KEYWORD_ONLY", None]
    assert said(lambda n: _run(n)["parameters"].append(extra)) == [
        "argument more is new and required"
    ]
    assert said(lambda n: _run(n)["parameters"].append([*extra[:2], "None"])) == []
    strict = ["strict", "KEYWORD_ONLY", "True"]
    assert said(lambda n: _run(n)["parameters"].__setitem__(-1, strict)) == [
        "argument strict is True by default, it was False"
    ]
    assert said(lambda n: _run(n)["parameters"].insert(1, ["new", "POSITIONAL_OR_KEYWORD", "1"]))[
        0
    ].startswith("argument 2, given by its place, is new")
    assert said(lambda n: n["commands"].pop("omphys run")) == ["is gone"]
    assert said(lambda n: n["commands"]["omphys run"].pop("-o")) == ["-o is gone"]
    assert said(lambda n: n["commands"]["omphys run"]["--strict"].update(flag=False)) == [
        "--strict needs a value"
    ]
