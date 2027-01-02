"""The translations of the repository (ADR 0073).

Orphans, broken translations and texts without one fail. What is out of ``tr()`` is only reported
(``-rP`` shows it).
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
TERMS = ROOT / "docs" / "reference" / "portuguese-terms.md"
APART = {("gui", "Cut"), ("gui", "Log"), ("gui", "Stop")}
"""Said of other things in the model file: the plane that cuts a view of the results (the tool of
the geometry is a verb), a logarithmic scale and where a range ends."""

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
each_language = pytest.mark.parametrize("language", translations.LANGUAGES)


@pytest.fixture(scope="module")
def said() -> dict[str, frozenset[str]]:
    return {"gui": translations.gui_texts(), **translations.schema_texts()}


def test_every_language_of_the_window_is_checked() -> None:
    from omphys_gui.model.language import ENGLISH, LANGUAGES

    assert {"es", "pt_BR"} <= set(translations.LANGUAGES)
    assert set(translations.LANGUAGES) == LANGUAGES.keys() - {ENGLISH}


@each_language
def test_every_translation_has_its_english_text(
    language: str, said: dict[str, frozenset[str]]
) -> None:
    todo = [
        line
        for name, texts in said.items()
        for line in translations.orphans(name, texts, language)
    ]
    if todo:
        pytest.fail(
            "An English text changed, and its translation was left behind. To pass:\n"
            + "\n".join(todo),
            pytrace=False,
        )


def test_an_orphan_is_told_with_its_line(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    file = tmp_path / "pt_BR.json"
    file.write_text('{\n  "Heat flux": "Fluxo",\n  "Old \\"q\\"": "Velho"\n}\n', encoding="utf-8")
    monkeypatch.setattr(translations, "ROOT", tmp_path)
    monkeypatch.setattr(translations, "locale_file", lambda *_: file)
    monkeypatch.setattr(
        translations, "translated", lambda *_: json.loads(file.read_text(encoding="utf-8"))
    )
    changed, gone = translations.orphans("gui", frozenset({"Heat fluxes", "Mesh"}), "pt_BR")
    assert changed.startswith('pt_BR.json:2: the English text now is "Heat fluxes": put it here')
    assert gone.startswith("pt_BR.json:3: the English text is gone: delete the line")


@each_language
def test_translations_keep_what_is_filled_in_and_the_names(
    language: str,
    said: dict[str, frozenset[str]],
) -> None:
    wrong = [
        problem
        for name in said
        for pair in translations.translated(name, language).items()
        if (problem := translations.broken(*pair))
    ]
    assert not wrong


@each_language
def test_one_translation_for_each_text_and_the_agreed_terms(
    language: str,
    said: dict[str, frozenset[str]],
) -> None:
    rows = re.findall(r"^\| ([a-z ]+) \| ([^|]+) \|$", TERMS.read_text(encoding="utf-8"), re.M)
    assert len(rows) > 50
    terms = dict(rows) if language == "pt_BR" else {}
    seen: dict[str, str] = {}
    for name in said:
        for english, text in translations.translated(name, language).items():
            if (name, english) not in APART:
                assert seen.setdefault(english, text) == text, f"{name}: {english}"
            if english.lower() in terms:
                assert text.lower() == terms[english.lower()], f"{name}: {english}"


@each_language
def test_no_text_is_left(language: str, said: dict[str, frozenset[str]]) -> None:
    """The window is in the language of the system by itself: no text of it in English."""
    from omphys_gui.model.language import INCOMPLETE

    assert language not in INCOMPLETE
    todo = [
        f"{name}: {text!r}"
        for name, texts in said.items()
        for text in sorted(texts - translations.translated(name, language).keys())
    ]
    if todo:
        pytest.fail(
            f"Texts without a translation (locales/{language}.json). To pass, translate:\n"
            + "\n".join(todo),
            pytrace=False,
        )


def test_what_is_out_of_tr_is_reported(said: dict[str, frozenset[str]]) -> None:
    outside = {file: len(texts) for file, texts in translations.outside_tr().items()}
    print(f"texts of the interface out of tr(): {sum(outside.values())}, {outside}")
    assert said["gui"]


@pytest.mark.parametrize(
    ("english", "translation"),
    [
        ("{0} of {1}", "{0} de"),
        ("A ``name``.", "Um nome."),
        ("&Run", "Rodar"),
        ("Needs thermal_damage.", "Precisa do dano."),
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


PACKAGES = sorted(
    {
        "core",
        *(f.parts[-5] for f in ROOT.glob("modules/*/src/*/locales/*.messages.json")),
    }
)
"""Those with messages of the check in some language: each language must have them."""


@each_language
@pytest.mark.parametrize("name", PACKAGES)
def test_every_language_has_the_same_messages(name: str, language: str) -> None:
    here = translations.messages(name, language).keys()
    every = {text for each in translations.LANGUAGES for text in translations.messages(name, each)}
    if left := sorted(every - here):
        file = translations.message_file(name, language).relative_to(ROOT).as_posix()
        pytest.fail(
            f"Messages that another language has, to translate in {file}:\n" + "\n".join(left),
            pytrace=False,
        )


@each_language
@pytest.mark.parametrize("name", PACKAGES)
def test_the_program_still_says_each_translated_message(name: str, language: str) -> None:
    from omphys_gui.model.messages import Messages

    said = translations.messages(name, language)
    assert said, f"no {translations.message_file(name, language).name} in {name}"
    Messages(said, str)  # each one is written as it should
    wrong = translations.unsaid(name, language) + [
        f"{english!r}: {translation!r} has a place that is not there"
        for english, translation in said.items()
        if translations.places(translation) - translations.places(english)
    ]
    if wrong:
        pytest.fail(
            "A message of the check changed, and its translation was left behind:\n"
            + "\n".join(wrong),
            pytrace=False,
        )


def test_a_piece_of_a_message_joins_texts_end_to_end(tmp_path: Path) -> None:
    code = 'a = f"region {x} has no {y}" + "; did you mean "\nb = "material"\n'
    (tmp_path / "code.py").write_text(code, encoding="utf-8")
    said = translations._Said([tmp_path])
    assert said.has(" has no material; did you")
    assert not said.has(" has no stuff; did you")
    assert not said.has(" has material")
