"""What to write instead of a unit that does not exist: ``MPa`` for ``Mpa``, ``m^3`` for ``m3``.

A suggestion goes in the message and is never used in the place of what was written: ``mpa`` may
be megapascal or millipascal, and only who wrote it knows. Pure text; whether a unit exists is
asked to the caller.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from itertools import product

_PREFIXED = {
    "m": "n µ u m c k",
    "g": "µ u m k",
    "s": "n µ u m",
    "A": "n µ u m k",
    "K": "m",
    "mol": "n µ u m k",
    "Pa": "m k M G",
    "N": "m k M",
    "J": "m k M G",
    "W": "µ u m k M G",
    "V": "µ u m k M",
    "Hz": "k M G",
    "S": "µ u m k",
    "F": "p n µ u m",
    "H": "µ u m",
    "C": "n µ u m k",
    "T": "µ u m",
    "ohm": "m k M",
    "L": "µ u m",
    "bar": "m",
}
"""Usual symbols and the prefixes they are used with."""

_SYMBOLS = frozenset(
    prefix + symbol for symbol, prefixes in _PREFIXED.items() for prefix in ("", *prefixes.split())
) | {"rad", "deg", "rpm", "degC", "degF", "min", "h", "psi", "Wb", "cal", "kcal"}

_MEANT = {"Nm": "N*m", "k": "K"}
"""Read before the capitals are changed (``nm``), and before pint (``k``, Boltzmann's constant)."""

_DEGREES = re.compile(r"(?<![A-Za-z])[º°o]\s*(?P<scale>[CF])(?![a-z])")
"""``ºC`` (with the sign of ordinals), ``° C`` and ``oC``."""

_CLUMP = re.compile(r"[^\W\d_]+(?:-?\d+[^\W\d_]+)*(?:-?\d+)?")
"""Letters and the numbers stuck to them: ``m3``, ``kgK``, ``m2K``."""

_FACTOR = re.compile(r"(?P<word>[^\W\d_]+)(?P<power>-?\d+)?")

MOST = 2
"""Most units suggested at once."""


def suggested_units(unit: str, exists: Callable[[str], bool]) -> tuple[str, ...]:
    """Return units that ``unit`` may stand for, none if it resembles no usual one.

    Parameters
    ----------
    unit : str
        A unit that does not exist, as written.
    exists : callable
        Whether a unit does.

    Examples
    --------
    >>> known = {"m", "kg", "K", "J", "MPa", "mPa", "kg/m^3", "J/(kg*K)"}
    >>> suggested_units("kg/m3", known.__contains__)
    ('kg/m^3',)
    >>> suggested_units("J/kgK", known.__contains__)
    ('J/(kg*K)',)
    >>> suggested_units("mpa", known.__contains__)
    ('mPa', 'MPa')
    >>> suggested_units("bogons", known.__contains__)
    ()
    """
    text = _DEGREES.sub(lambda match: f"deg{match['scale']}", unit)
    pieces: list[tuple[str, ...]] = []
    end = 0
    for clump in _CLUMP.finditer(text):
        before = text[end : clump.start()]
        read = _readings(clump[0], exists)
        if not read:
            return ()
        divided = before.rstrip().endswith("/")
        pieces += [(before,), tuple(f"({r})" if divided and "*" in r else r for r in read)]
        end = clump.end()
    pieces.append((text[end:],))
    found = dict.fromkeys("".join(choice) for choice in product(*pieces))
    return tuple(each for each in found if each != unit and exists(each))[:MOST]


def _readings(clump: str, exists: Callable[[str], bool]) -> list[str]:
    """Return what letters and numbers stuck together may mean, as products of powers."""
    factors: list[list[str]] = []
    for factor in _FACTOR.finditer(clump):
        power = f"^{factor['power']}" if factor["power"] else ""
        words = _words(factor["word"], exists)
        factors.append([word + power for word in words])
    return ["*".join(choice) for choice in product(*factors)]


def _words(word: str, exists: Callable[[str], bool]) -> list[str]:
    """Return the units that a word is, or is with other capitals, or is made of."""
    if word in _MEANT:
        return [_MEANT[word]]
    if exists(word):
        return [word]
    same = sorted((s for s in _SYMBOLS if s.lower() == word.lower()), key=str.swapcase)
    if same:
        kept = [s for s in same if s[0] == word[0]]
        return kept if word[0].isupper() and kept else same  # M is not m, but m may be a slip
    split = _split(word.replace("Kg", "kg"))
    return ["*".join(split)] if split else []


def _split(word: str) -> list[str]:
    """Return the fewest usual symbols that written together give the word."""
    best: dict[int, list[str]] = {0: []}
    for end in range(1, len(word) + 1):
        ways = [
            [*best[start], word[start:end]]
            for start in range(end)
            if start in best and word[start:end] in _SYMBOLS
        ]
        if ways:
            best[end] = min(ways, key=len)
    return best.get(len(word), [])
