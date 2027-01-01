from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from omphys.infrastructure.io import manifest
from omphys.infrastructure.io.manifest import JsonManifestWriter


def test_writes_indented_json_and_creates_the_folder(tmp_path: Path) -> None:
    path = tmp_path / "results" / "case" / "manifest.json"
    JsonManifestWriter().write(path, {"files": [tmp_path / "a.xdmf"], "elapsed_s": 1.5})
    text = path.read_text(encoding="utf-8")
    assert text.endswith("}\n")
    assert '\n  "elapsed_s": 1.5' in text
    assert json.loads(text) == {"files": [str(tmp_path / "a.xdmf")], "elapsed_s": 1.5}


def test_only_rank_zero_writes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(manifest, "_rank", lambda: 1)
    path = tmp_path / "manifest.json"
    JsonManifestWriter().write(path, {"a": 1})
    assert not path.exists()


def _strict(text: str) -> object:
    def refused(constant: str) -> None:
        raise ValueError(f"{constant} is not JSON")

    return json.loads(text, parse_constant=refused)


def test_a_number_that_is_not_finite_is_null_wherever_it_is(tmp_path: Path) -> None:
    path = tmp_path / "manifest.json"
    record = {
        "engine": {
            "adaptive": {"rounds": [{"estimated_relative_energy_error": math.inf, "cells": 8}]}
        },
        "fields": [{"name": "u", "min": -math.inf, "max": [math.nan, 1.5]}],
        "probes": ({"value": np.float64("nan")}, {"value": np.float32("inf")}),
    }
    JsonManifestWriter().write(path, record)
    assert _strict(path.read_text(encoding="utf-8")) == {
        "engine": {
            "adaptive": {"rounds": [{"estimated_relative_energy_error": None, "cells": 8}]}
        },
        "fields": [{"name": "u", "min": None, "max": [None, 1.5]}],
        "probes": [{"value": None}, {"value": None}],
    }


def test_the_manifest_before_is_set_aside_until_the_next_one(tmp_path: Path) -> None:
    path, old = tmp_path / "manifest.json", tmp_path / "manifest_old.json"
    writer = JsonManifestWriter()
    assert writer.set_aside(path)  # nothing there
    writer.write(path, {"run": 1})
    assert writer.set_aside(path)
    assert not path.exists()
    assert json.loads(old.read_text(encoding="utf-8")) == {"run": 1}
    assert writer.set_aside(path)  # a second run that failed keeps it
    assert old.exists()
    writer.write(path, {"run": 2})
    assert json.loads(path.read_text(encoding="utf-8")) == {"run": 2}
    assert not old.exists()


def test_a_manifest_that_cannot_be_renamed_is_told(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(self: Path, target: Path) -> Path:
        raise PermissionError(self)

    path = tmp_path / "manifest.json"
    JsonManifestWriter().write(path, {"run": 1})
    monkeypatch.setattr(Path, "replace", refused)
    assert not JsonManifestWriter().set_aside(path)
    assert path.exists()


def test_only_rank_zero_sets_aside(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "manifest.json"
    JsonManifestWriter().write(path, {"run": 1})
    monkeypatch.setattr(manifest, "_rank", lambda: 1)
    assert JsonManifestWriter().set_aside(path)
    assert path.exists()
