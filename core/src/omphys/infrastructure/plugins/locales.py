"""Read the translations that the core and the installed modules bring (ADR 0073).

A module names a folder of its package in its manifest,
``ModuleManifest(locales="omphys_heat:locales")``, with a file for each language,
``pt_BR.json``: an object with the translation of each English title and description. Nothing is
read until a language is asked for.
"""

from __future__ import annotations

import json
import re
from importlib.resources import files

from omphys.application.ports.module_source import ModuleSource
from omphys.application.ports.translations import Translations

CORE_LOCALES = "omphys:locales"
_LANGUAGE = re.compile(r"[a-z]{2,3}(_[A-Z]{2})?")


class ModuleTranslationSource:
    """Implements :class:`~omphys.application.ports.translations.TranslationSource`.

    The core comes first: where two files translate the same text, all modules show the same.

    Parameters
    ----------
    modules : ModuleSource
        Finds the installed modules (their manifests).
    """

    def __init__(self, modules: ModuleSource) -> None:
        """Store the module source."""
        self._modules = modules

    def translations(self, language: str) -> Translations:
        """Return the texts of a language; a file that cannot be read is a problem, not an error.

        Raises
        ------
        ValueError
            If ``language`` is not a code such as ``pt_BR`` or ``de``.
        """
        if not _LANGUAGE.fullmatch(language):
            msg = f"a language is a code such as 'pt_BR' or 'de', got {language!r}"
            raise ValueError(msg)
        manifests = (found.manifest for found in self._modules.discover())
        folders = [CORE_LOCALES, *(m.locales for m in manifests if m is not None and m.locales)]
        texts: dict[str, str] = {}
        problems = []
        for folder in folders:
            try:
                found = read_texts(folder, language)
            except (ImportError, OSError, TypeError, ValueError) as error:
                problems.append(f"cannot read the {language} texts of {folder!r}: {error}")
                continue
            texts = {**found, **texts}
        return Translations(texts, tuple(problems))


def read_texts(folder: str, language: str) -> dict[str, str]:
    """Return the texts of ``"<package>:<folder>"`` in a language; none if it has no such file.

    Raises
    ------
    ImportError, OSError, TypeError, ValueError
        If the package is not there, or the file is not an object of texts.
    """
    package, _, relative = folder.partition(":")
    file = files(package).joinpath(relative, f"{language}.json")
    if not file.is_file():
        return {}
    data = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not all(isinstance(text, str) for text in data.values()):
        msg = "the file must hold one object, {English text: translation}"
        raise ValueError(msg)
    return data
