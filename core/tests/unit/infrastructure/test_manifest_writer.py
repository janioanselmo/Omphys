from __future__ import annotations

import json
from pathlib import Path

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
