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
