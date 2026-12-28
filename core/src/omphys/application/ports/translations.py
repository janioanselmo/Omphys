"""Port for the titles and descriptions of the model file in other languages (ADR 0073)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class Translations:
    """What the core and the installed modules say in one language.

    Parameters
    ----------
    texts : Mapping
        The translation of each English text.
    problems : tuple of str, optional
        The files that could not be read; their texts stay in English.
    """

    texts: Mapping[str, str]
    problems: tuple[str, ...] = ()


class TranslationSource(Protocol):
    """Finds the translations that the core and the modules bring."""

    def translations(self, language: str) -> Translations:
        """Return the texts of a language, such as ``pt_BR``; none if nobody has it."""
        ...
