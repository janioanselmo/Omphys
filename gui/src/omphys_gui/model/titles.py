"""Names of the model file in words: ``heat_transfer`` reads "Heat transfer".

The file keeps its names; only what the interface shows changes, and the tooltips say what the
file calls it. The schema tells the titles (``x-omphys-title``, ``x-omphys-titles``); where it has
none, they are made from the name, by the rule of the core (``omphys.domain.shared.titles``).
No type is listed here, so a new module reads well without a change of the GUI.
The names the user gives (regions, materials, a physics' own name) are never put through this.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from typing import Any

from omphys_gui.model.language import tr

TITLE = "x-omphys-title"
"""What a person reads for a key or a type."""
TITLES = "x-omphys-titles"
"""What a person reads for each value of a choice."""

AREAS = "x-omphys-areas"
"""The area of science of each type of physics."""

SYNONYMS = "x-omphys-synonyms"
"""Other words that find something in a search."""

_DECISION = re.compile(r" \(ADR \d+[^()]*\)")
_NAME = re.compile(r" \(``\w+(?:\.\w+)*``\)")
_AXIS = re.compile(r"(.+)_([xyzr])")
_VOWELS = frozenset("aeiouy")
_SHORT_WORD = re.compile(r"[^aeiouy][aeiouy][^aeiouy]")


def in_words(name: str) -> str:
    """Return a name of the model file in words, with a capital at the start.

    A component gets its axis apart; a word with a digit or without vowels is an abbreviation;
    one letter is a symbol, and a name with capitals of its own is kept.

    Examples
    --------
    >>> [in_words(name) for name in ("heat_transfer", "velocity_x", "2d_axisymmetric", "bdf2")]
    ['Heat transfer', 'Velocity, x', '2D axisymmetric', 'BDF2']
    >>> [in_words(name) for name in ("e1", "k", "SPMe", "Heat loss")]
    ['E1', 'k', 'SPMe', 'Heat loss']
    """
    if name != name.lower() or " " in name:
        return name
    if component := _AXIS.fullmatch(name):
        return f"{in_words(component[1])}, {component[2]}"
    words = [_word(word) for word in name.split("_") if word]
    if not words:
        return name
    first = words[0]
    return " ".join((first[:1].upper() + first[1:] if len(first) > 1 else first, *words[1:]))


def choice_text(value: Any, titles: Mapping[str, str] | None = None) -> str:
    """Return a value of a list of choices in words: the title given for it, or its own.

    One of up to three letters is most often an abbreviation (``lu``, ``amg``), so it stays,
    unless a vowel between two consonants makes it a word (``box``). A flag reads yes or no.

    Examples
    --------
    >>> [choice_text(value) for value in ("quasi_static", "2d", "lu", "box", True, 2, None)]
    ['Quasi static', '2D', 'lu', 'Box', 'Yes', '2', '']
    """
    if value is None:
        return ""
    text = str(value)
    if titles and (given := titles.get(text.lower() if isinstance(value, bool) else text)):
        return given
    if text.lower() in ("true", "false"):
        return tr("Yes") if text.lower() == "true" else tr("No")
    short = len(text) <= 3 and text.isalpha() and not _SHORT_WORD.fullmatch(text)
    return text if short else in_words(text)


def field_title(key: str, schema: Mapping[str, Any]) -> str:
    """Return the label of a key: the module's title, the schema's own, or the key in words.

    A schema's title that only repeats the key with capitals was made by the schema's generator.
    """
    if given := schema.get(TITLE):
        return str(given)
    title = schema.get("title")
    if isinstance(title, str) and " " in title and title.lower() != key.replace("_", " "):
        return title
    return in_words(key)


def plain_letters(text: str) -> str:
    """Return a text in lowercase and without accents: ``condução`` is found by ``conducao``."""
    apart = unicodedata.normalize("NFKD", text.lower())
    return "".join(letter for letter in apart if not unicodedata.combining(letter))


def _word(word: str) -> str:
    if len(word) > 1 and (any(c.isdigit() for c in word) or not _VOWELS & set(word)):
        return word.upper()
    return word


def plain(text: str, *, names: bool = True) -> str:
    """Return a description without the marks and the decision numbers meant for developers.

    Without ``names``, a name of the file that only repeats what the text says goes too.

    Examples
    --------
    >>> plain("A probe (ADR 0019): a point (``point``) or a line.", names=False)
    'A probe: a point or a line.'
    """
    text = _DECISION.sub("", text)
    return (text if names else _NAME.sub("", text)).replace("``", "")
