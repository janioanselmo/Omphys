"""The language of the interface, without Qt (ADR 0073).

The texts are written in English in the code, inside ``tr()``: Qt's in the widgets, the one
here in the rest. ``locales`` has a file for each language, such as ``pt_BR.json``, with the
translation of each, looked up by the English text; one that is not there is shown in English.
Numbers, units and the keys of the model file are the same in every language. The messages of the
check are in :mod:`~omphys_gui.model.messages`.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from importlib.resources import files

ENGLISH = "en"
SYSTEM = "system"
"""The choice to follow the language of the system."""

LANGUAGES = {ENGLISH: "English", "es": "Español", "pt_BR": "Português"}
"""The languages of the interface, each by its own name."""

INCOMPLETE: frozenset[str] = frozenset()
"""Languages with texts still in English: chosen by hand, never because the system has them. The
tests of the translations let no text be missing in the others."""

_now: dict[str, Mapping[str, str]] = {ENGLISH: {}}


def choose(choice: str, system: Sequence[str]) -> str:
    """Return the language to use for a stored choice.

    Parameters
    ----------
    choice : str
        One of :data:`LANGUAGES`, or :data:`SYSTEM`. Anything else is read as the latter.
    system : sequence of str
        The languages of the system, the preferred one first (``pt-BR``, ``pt_PT``, ``de``).

    Examples
    --------
    >>> choose("pt_BR", ["de-DE"]), choose("system", ["de-DE", "en-US"])
    ('pt_BR', 'en')
    """
    if choice in LANGUAGES:
        return choice
    for wanted in system:
        for language in LANGUAGES:
            if language.split("_")[0] == wanted.replace("-", "_").split("_")[0]:
                return ENGLISH if language in INCOMPLETE else language
    return ENGLISH


def texts_of(language: str) -> dict[str, str]:
    """Return the translation of each text of the interface that has one."""
    file = files("omphys_gui").joinpath("locales", f"{language}.json")
    if language not in LANGUAGES or not file.is_file():
        return {}
    found: dict[str, str] = json.loads(file.read_text(encoding="utf-8"))
    return found


def use(language: str) -> None:
    """Show the texts of this process in a language, from now on."""
    texts = texts_of(language)
    _now.clear()
    _now[language] = texts


def current() -> str:
    """Return the language in use: English until another is asked for."""
    return next(iter(_now))


def later(text: str) -> str:
    """Mark a text to translate when it is shown, with ``tr(...)`` of what holds it.

    For the constants of a module, made before the language is known. The text comes back as it
    is; the tests find it by this name.
    """
    return text


def translation(text: str) -> str | None:
    """Return a text in the language in use, or ``None`` if it is not translated."""
    return next(iter(_now.values())).get(text)


def tr(text: str) -> str:
    """Return a text of the interface in the language in use.

    Write the English text itself in the call, with ``{}`` for what goes in it: the tests read
    the code to find what there is to translate.

    Examples
    --------
    >>> tr("{0} of {1}").format("Source", "Heat transfer")
    'Source of Heat transfer'
    """
    return translation(text) or text
