"""Suggestions for a misspelt name: ``did you mean ...?`` (RNF-11).

A model file with ``materails:`` or a condition with ``tempreature:`` should
say what was probably meant. :func:`did_you_mean` finds the close names among
the valid ones with :mod:`difflib`, and gives nothing when none is close, so
that a message never suggests a name unrelated to the one written.
"""

from __future__ import annotations

import difflib
from collections.abc import Iterable

MAX_SUGGESTIONS = 3
"""At most this many names are suggested."""

CUTOFF = 0.6
"""Similarity (``difflib`` ratio, 0 to 1) a name needs to be suggested."""


def close_names(wanted: object, valid: Iterable[object]) -> tuple[str, ...]:
    """Return the valid names closest to ``wanted``, best first (none when none is close).

    Parameters
    ----------
    wanted : object
        The name written (compared as text).
    valid : iterable of object
        The names accepted there (compared as text).

    Returns
    -------
    tuple of str
        Up to :data:`MAX_SUGGESTIONS` names with a similarity of at least
        :data:`CUTOFF`; when only the case differs (``Materials``), just
        that name. ``wanted`` itself is never among them.
    """
    text = str(wanted)
    names = list(dict.fromkeys(str(name) for name in valid if str(name) != text))
    same = [name for name in names if name.lower() == text.lower()]
    if same:  # only the case differs: that is the name meant
        return tuple(same[:MAX_SUGGESTIONS])
    found = difflib.get_close_matches(text, names, n=MAX_SUGGESTIONS, cutoff=CUTOFF)
    return tuple(found)


def did_you_mean(wanted: object, valid: Iterable[object]) -> str:
    """Return ``"did you mean a, b?"`` for the close names, or ``""`` when none is close.

    Parameters
    ----------
    wanted, valid
        As in :func:`close_names`.

    Returns
    -------
    str
        The suggestion, without leading punctuation, so callers join it as
        they need (``f"...; {hint}"``).
    """
    found = close_names(wanted, valid)
    return f"did you mean {', '.join(found)}?" if found else ""
