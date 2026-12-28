"""The translations that the core and the modules bring (ADR 0073)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from omphys.application.ports.module_source import DiscoveredModule
from omphys.domain.modules.manifest import ModuleKind, ModuleManifest
from omphys.domain.shared import InvariantViolationError
from omphys.infrastructure.plugins.locales import ModuleTranslationSource
from omphys.interfaces.api import model_schema


def manifest(name: str, locales: str) -> ModuleManifest:
    return ModuleManifest(
        name=name,
        version="1.0.0",
        kind=ModuleKind.PHYSICS,
        core_compatibility=">=1,<2",
        summary="A module",
        locales=locales,
    )


class Modules:
    def __init__(self, *locales: str) -> None:
        self.found = [DiscoveredModule("m", manifest("m", each)) for each in locales]

    def discover(self) -> list[DiscoveredModule]:
        return [DiscoveredModule("broken", None, ("failed to load",)), *self.found]


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "translated_module"
    (folder / "locales").mkdir(parents=True)
    (folder / "__init__.py").write_text("", encoding="utf-8")
    monkeypatch.syspath_prepend(tmp_path)
    monkeypatch.delitem(sys.modules, "translated_module", raising=False)
    return folder / "locales"


def test_the_core_comes_first(package: Path) -> None:
    texts = '{"Mesh": "Rede", "Glow": "Brilho"}'
    (package / "pt_BR.json").write_text(texts, encoding="utf-8")
    found = ModuleTranslationSource(Modules("translated_module:locales", "")).translations("pt_BR")
    assert (found.texts["Mesh"], found.texts["Glow"]) == ("Malha", "Brilho")
    assert not found.problems


@pytest.mark.parametrize("content", ["{", "[]", '{"Mesh": 1}'])
def test_a_broken_file_is_a_problem_and_the_rest_stays(package: Path, content: str) -> None:
    (package / "pt_BR.json").write_text(content, encoding="utf-8")
    modules = Modules("translated_module:locales", "no_such_package:locales")
    found = ModuleTranslationSource(modules).translations("pt_BR")
    assert found.texts["Mesh"] == "Malha"
    assert [("translated_module" in p, "no_such_package" in p) for p in found.problems] == [
        (True, False),
        (False, True),
    ]


def test_a_language_that_nobody_has(package: Path) -> None:
    source = ModuleTranslationSource(Modules("translated_module:locales"))
    assert source.translations("de").texts == {}


@pytest.mark.parametrize("language", ["", "../pt_BR", "Português", "pt-BR"])
def test_a_language_is_a_code(language: str) -> None:
    with pytest.raises(ValueError, match="a language is a code"):
        ModuleTranslationSource(Modules()).translations(language)


def test_the_manifest_checks_the_folder() -> None:
    with pytest.raises(InvariantViolationError, match="locales must be"):
        manifest("m", "locales")


def test_the_language_changes_only_what_is_read_by_people(monkeypatch: pytest.MonkeyPatch) -> None:
    schema = model_schema(modules=True, language="pt_BR")
    assert schema["properties"]["mesh"]["x-omphys-title"] == "Malha"  # type: ignore[index]
    with pytest.raises(ValueError, match="modules=True"):
        model_schema(language="pt_BR")

    def fail(*_: object) -> None:
        raise AssertionError("no translation is read without a language")

    monkeypatch.setattr(ModuleTranslationSource, "translations", fail)
    english = model_schema(modules=True)
    assert "x-omphys-title" not in english["properties"]["mesh"]  # type: ignore[index]
