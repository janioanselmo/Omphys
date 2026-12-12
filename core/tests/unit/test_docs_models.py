"""Every complete model written in the how-to guides, the reference and the theory pages validates.

A complete model is a ``yaml`` block that starts with ``schema_version`` (after
comments); the other blocks are fragments. The tutorials quote their example files
in parts, the ADRs and the explanation pages keep the syntax of their day; they are
left out.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from omphys.interfaces.api import validate

ROOT = Path(__file__).parents[3]
DOCS = ROOT / "docs"
CHECKED = ("how-to", "reference", "theory")
_BLOCK = re.compile(r"```ya?ml\n(.*?)```", re.DOTALL)
_COMPLETE = re.compile(r"(?:#.*\n)*schema_version:")


def _models() -> list[tuple[str, str]]:
    found = []
    for folder in CHECKED:
        for page in sorted((DOCS / folder).glob("*.md")):
            text = page.read_text(encoding="utf-8")
            for match in _BLOCK.finditer(text):
                if _COMPLETE.match(match.group(1)):
                    line = text[: match.start()].count("\n") + 1
                    found.append((f"{folder}/{page.name}:{line}", match.group(1)))
    return found


MODELS = _models()


def test_models_are_found() -> None:
    pages = {where.split(":")[0] for where, _ in MODELS}
    assert {"how-to/set-a-value-with-events.md", "how-to/add-an-ode-at-every-point.md"} <= pages


@pytest.mark.parametrize(("where", "text"), MODELS, ids=[where for where, _ in MODELS])
def test_documented_model_validates(
    where: str, text: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(ROOT)  # library materials are found in data/materials, from the root
    path = tmp_path / "model.yaml"
    path.write_text(text, encoding="utf-8")
    report = validate(path)
    assert report.ok, (where, [str(p) for p in report.problems])
