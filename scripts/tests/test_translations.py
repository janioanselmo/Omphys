"""The translations of the repository (ADR 0073).

Orphans and broken translations fail. What is left is only reported (``-rP`` shows it).
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
TERMS = ROOT / "docs" / "reference" / "portuguese-terms.md"

pytest.importorskip("omphys_gui")


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "translations", ROOT / "scripts" / "translations.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["translations"] = module
    spec.loader.exec_module(module)
    return module


translations = _load()


@pytest.fixture(scope="module")
def said() -> dict[str, frozenset[str]]:
    return {"gui": translations.gui_texts(), **translations.schema_texts()}


def test_every_translation_has_its_english_text(said: dict[str, frozenset[str]]) -> None:
    orphans = {
        name: sorted(translations.translated(name).keys() - texts) for name, texts in said.items()
    }
    assert not {name: texts for name, texts in orphans.items() if texts}


def test_translations_keep_what_is_filled_in_and_the_names(
    said: dict[str, frozenset[str]],
) -> None:
    wrong = [
        problem
        for name in said
        for pair in translations.translated(name).items()
        if (problem := translations.broken(*pair))
    ]
    assert not wrong


def test_one_translation_for_each_text_and_the_agreed_terms(
    said: dict[str, frozenset[str]],
) -> None:
    rows = re.findall(r"^\| ([a-z ]+) \| ([^|]+) \|$", TERMS.read_text(encoding="utf-8"), re.M)
    terms = dict(rows)
    assert len(terms) > 50
    seen: dict[str, str] = {}
    for name in said:
        for english, text in translations.translated(name).items():
            assert seen.setdefault(english, text) == text, f"{name}: {english}"
            if english.lower() in terms:
                assert text.lower() == terms[english.lower()], f"{name}: {english}"


def test_what_is_left_is_reported(said: dict[str, frozenset[str]]) -> None:
    for name, texts in said.items():
        print(f"{name}: {len(texts - translations.translated(name).keys())} of {len(texts)} left")
    outside = {file: len(texts) for file, texts in translations.outside_tr().items()}
    print(f"texts of the interface out of tr(): {sum(outside.values())}, {outside}")
    assert said["gui"]


@pytest.mark.parametrize(
    ("english", "translation"),
    [
        ("{0} of {1}", "{0} de"),
        ("A ``name``.", "Um nome."),
        ("&Run", "Rodar"),
        ("Run", " "),
    ],
)
def test_a_broken_translation_is_found(english: str, translation: str) -> None:
    assert translations.broken(english, translation)
    assert not translations.broken(english, english)


def test_texts_are_found_in_the_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "one.py").write_text(
        '"""Not This one."""\nNAMED = "Named text"\n'
        'a = tr("Said here") + self.tr(NAMED) + tr("Yes it is" if a else "No it is")\n'
        'b = "Forgotten text"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(translations, "GUI", tmp_path)
    assert translations.gui_texts() == {"Said here", "Named text", "Yes it is", "No it is"}
    assert translations.outside_tr() == {"one.py": ["Named text", "Forgotten text"]}
