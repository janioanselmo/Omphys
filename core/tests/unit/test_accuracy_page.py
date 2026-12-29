"""The accuracy page has a section for every module, and the files it cites exist."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).parents[3]
PAGE = ROOT / "docs" / "reference" / "accuracy.md"
_CITED = re.compile(r"https://github\.com/janioanselmo/Omphys/(?:blob|tree)/main/([^)#\s]+)")
_SECTION = re.compile(r"^## .*\(`omphys-(\w+)`\)$", re.MULTILINE)


def test_the_cited_files_exist() -> None:
    cited = set(_CITED.findall(PAGE.read_text(encoding="utf-8")))
    assert cited
    assert sorted(path for path in cited if not (ROOT / path).exists()) == []


def test_every_module_has_a_section_with_its_limits() -> None:
    text = PAGE.read_text(encoding="utf-8")
    modules = {path.parent.name for path in (ROOT / "modules").glob("*/pyproject.toml")}
    assert set(_SECTION.findall(text)) == modules
    assert text.count("**Limits**") == len(modules)
