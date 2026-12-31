"""Titles: what a person reads for a name of the model file (ADR 0036).

A module may declare one; otherwise it comes from the name (``heat_transfer`` reads "Heat
transfer"). The model file, the commands and the results always use the name.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from omphys.domain.shared.errors import InvariantViolationError

MAX_TITLE_LENGTH = 40

_AXIS = re.compile(r"(.+)_([xyzr])")
_AREA = re.compile(r"[a-z][a-z0-9_]*")
_SHORT_WORD = re.compile(r"[^aeiouy][aeiouy][^aeiouy]")
_VOWELS = frozenset("aeiouy")


def title_from(name: str) -> str:
    """Return a name in words, with a capital at the start.

    A component gets its axis apart; a word with a digit or without vowels is an abbreviation;
    one letter is a symbol, and a name with capitals of its own is kept.

    Examples
    --------
    >>> [title_from(name) for name in ("heat_transfer", "velocity_x", "bdf2", "k", "SPMe")]
    ['Heat transfer', 'Velocity, x', 'BDF2', 'k', 'SPMe']
    """
    if name != name.lower() or " " in name:
        return name
    if component := _AXIS.fullmatch(name):
        return f"{title_from(component[1])}, {component[2]}"
    words = [_word(word) for word in name.split("_") if word]
    if not words:
        return name
    first = words[0]
    return " ".join((first[:1].upper() + first[1:] if len(first) > 1 else first, *words[1:]))


def choice_title(value: str) -> str:
    """Return a choice in words; a flag reads yes or no, a short abbreviation stays.

    Examples
    --------
    >>> [choice_title(value) for value in ("quasi_static", "true", "lu", "box")]
    ['Quasi static', 'Yes', 'lu', 'Box']
    """
    if value in ("true", "false"):
        return "Yes" if value == "true" else "No"
    short = len(value) <= 3 and value.isalpha() and not _SHORT_WORD.fullmatch(value)
    return value if short else title_from(value)


def check_title(title: str, owner: str) -> None:
    """Check a declared title: one line of up to 40 characters; empty means none.

    Raises
    ------
    InvariantViolationError
        If it is longer, has a line break or starts or ends with a space.
    """
    if title != title.strip() or len(title.splitlines()) > 1 or len(title) > MAX_TITLE_LENGTH:
        msg = (
            f"{owner}: a title is one line of up to {MAX_TITLE_LENGTH} characters, without "
            f"spaces around it, got {title!r}"
        )
        raise InvariantViolationError(msg)


def check_area(area: str, owner: str) -> None:
    """Check the area of a physics: a lowercase name such as ``heat``; empty means none.

    Raises
    ------
    InvariantViolationError
        If it is not such a name.
    """
    if area and not _AREA.fullmatch(area):
        msg = f"{owner}: an area is a lowercase name such as heat, got {area!r}"
        raise InvariantViolationError(msg)


def check_symbol(symbol: str, owner: str) -> None:
    """Check the symbol of a condition: a lowercase name such as ``fixed``; empty means none.

    Raises
    ------
    InvariantViolationError
        If it is not such a name.
    """
    if symbol and not _AREA.fullmatch(symbol):
        msg = f"{owner}: a symbol is a lowercase name such as fixed, got {symbol!r}"
        raise InvariantViolationError(msg)


def check_synonyms(synonyms: Sequence[str], owner: str, name: str, title: str) -> None:
    """Check the words that also find something: lowercase, once each, none of its title.

    Parameters
    ----------
    synonyms : sequence of str
        Words, or a few together (``heat loss``), that someone would type for it.
    owner : str
        What declares them, for the message.
    name, title : str
        Its name, and its title if it declares one.

    Raises
    ------
    InvariantViolationError
        If one is empty, is not in lowercase, is there twice or is a word of the title.
    """
    known = set(re.findall(r"[a-z0-9]+", (title or title_from(name)).lower()))
    for place, word in enumerate(synonyms):
        if not word or word != " ".join(word.lower().split()) or len(word) > MAX_TITLE_LENGTH:
            why = f"is one to a few lowercase words, up to {MAX_TITLE_LENGTH} characters"
        elif word in synonyms[:place]:
            why = "is given once"
        elif word in known:
            why = "is not a word of the title, which is searched too"
        else:
            continue
        raise InvariantViolationError(f"{owner}: a synonym {why}, got {word!r}")


def _word(word: str) -> str:
    if len(word) > 1 and (any(c.isdigit() for c in word) or not _VOWELS & set(word)):
        return word.upper()
    return word
