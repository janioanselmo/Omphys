"""The messages of the check in the language of the interface (ADR 0073).

The check answers with finished sentences in English, the same that ``omphys validate`` writes.
Each package has beside its other texts a file for each language, ``pt_BR.messages.json``, with
a translation of each kind of sentence::

    "region {0} has no material": "a região {0} não tem material"

The names of the results are there too, in words: ``"electric potential"``.

A message is recognised by the whole sentence and what stands in the places is copied as it is.
Of two sentences that read it in different ways, the one with more words of its own is right. One
without a sentence here, or with two as good, stays in English; it is never half translated. A
place says what may stand in it, so that a part still in English is not taken for a name:

=============  ==================================================================
``{0}``        a name: one word, or anything between quotes
``{0:names}``  names separated by commas, or that there is none
``{0:any}``    names separated by commas, the last after *or*
``{0:order}``  names joined by ``+``, commas and *then*
``{0:value}``  a number with its unit, a list, a map or a text between quotes
``{0:said}``   a message by itself, which must be recognised too
``{0:hint}``   nothing, or ``; `` and a message
``{0:all}``    several messages with ``; `` between them
``{0:pairs}``  names in pairs, ``a -> b``, separated by commas
``{0:unit}``   units, or a product of names, separated by commas
``{0:path}``   the path of a file
``{0:file}``   what was given as the name of a file, whatever it is
=============  ==================================================================
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cache, lru_cache
from importlib.resources import files
from string import Formatter
from typing import TYPE_CHECKING

from omphys_gui.model import language

if TYPE_CHECKING:
    from omphys_gui.model.validation import Finding

_QUOTED = r"""'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*\""""
_NAME = rf"""(?:{_QUOTED}|[^\s;:,()'"]*[^\s;:,()'".?])"""
_NAMED = rf"{_NAME}(?: \({_NAME}\))?"
_UNIT = r"[\w*/^().%-]+(?: [*/] [\w*/^().%-]+)*"
_NUMBER = r"[+-]?(?:\d[\d.]*(?:e[+-]?\d+)?|\.\d+|inf|nan)"
_KINDS = {
    "": _NAME,
    "names": rf"\(none\)|{_NAMED}(?:, {_NAMED})*",
    "any": rf"{_NAME}(?:, {_NAME})*(?: or {_NAME})?",
    "order": rf"{_NAME}(?:(?: \+ |, then |, ){_NAME})*",
    "value": rf"{_QUOTED}|{_NUMBER}(?: ?[^\s;,'\"]+)?|\[[^\n]*\]|\{{[^\n]*\}}|\(\)"
    r"|None|True|False",
    "said": r".+",
    "all": r".+",
    "pairs": rf"{_NAME} -> {_NAME}(?:, {_NAME} -> {_NAME})*",
    "unit": rf"{_UNIT}(?:, {_UNIT})*",
    "path": r"[^\n;\"<>|*?]+\.\w+",
    "file": r"(?:[A-Za-z]:)?[^\n:\"]+",
    "hint": r"(?:; .+)?",
}
_JOINT = re.compile(rf"({_QUOTED})|(, then | or )")
_JOINTS = {", then ": language.later(", then "), " or ": language.later(" or ")}
_NONE = language.later("there are none")
_POWER = re.compile(r"\\\*\\\*|\\\^")
_DEEPEST = 6
"""Messages inside one another; more than this is not a message of the check."""


@dataclass(frozen=True, slots=True)
class _Sentence:
    """One kind of message: how to recognise it, what is in its places and its translation."""

    pattern: re.Pattern[str]
    clue: str
    weight: int
    kinds: tuple[str, ...]
    translation: str


def _sentence(english: str, translation: str) -> _Sentence:
    pattern, clue, weight = "", "", 0
    kinds: list[str] = []
    for text, place, kind, _ in Formatter().parse(english):
        # The interface writes the powers of the units with ^ and the check with **.
        pattern += _POWER.sub(lambda _: r"(?:\*\*|\^)", re.escape(text))
        weight += len(text)
        if "*" not in text and "^" not in text:
            clue = max(clue, text, key=len)
        if place is None:
            continue
        if place != str(len(kinds)):
            msg = f"the places must be {{0}}, {{1}}... in this order: {english!r}"
            raise ValueError(msg)
        pattern += f"({_KINDS[kind or '']})"
        kinds.append(kind or "")
    return _Sentence(re.compile(pattern), clue, weight, tuple(kinds), translation)


class Messages:
    """Translates messages of the check.

    Parameters
    ----------
    texts : mapping
        The translation of each sentence, as in the files.
    words : callable
        Translates the few words between names, such as *or*.

    Raises
    ------
    ValueError, KeyError
        If a sentence is not written as it should.

    Examples
    --------
    >>> said = Messages({"no {0} in {1:names}": "{1} sem {0}"}, lambda word: word)
    >>> said.translate("no 'a b' in x, y"), said.translate("no a b in x")
    ("x, y sem 'a b'", None)
    """

    def __init__(self, texts: Mapping[str, str], words: Callable[[str], str]) -> None:
        self._sentences = tuple(_sentence(*pair) for pair in texts.items())
        self._words = words
        self.translate = lru_cache(maxsize=8192)(self._translate)

    def _translate(self, message: str, depth: int = 0) -> str | None:
        """Return a message in the language, or ``None`` if not all of it is known."""
        if depth > _DEEPEST:
            return None
        found: dict[str, int] = {}
        for sentence in self._sentences:
            if sentence.clue not in message:
                continue
            match = sentence.pattern.fullmatch(message)
            if match is None:
                continue
            parts = [
                self._part(kind, text or "", depth)
                for kind, text in zip(sentence.kinds, match.groups(), strict=True)
            ]
            if None not in parts:
                text = sentence.translation.format(*parts)
                found[text] = max(found.get(text, 0), sentence.weight)
        most = max(found.values(), default=0)
        best = [text for text, weight in found.items() if weight == most]
        return best[0] if len(best) == 1 else None

    def _part(self, kind: str, text: str, depth: int) -> str | None:
        if kind == "hint":
            if not text:
                return ""
            said = self.translate(text[2:], depth + 1)
            return None if said is None else f"; {said}"
        if kind == "said":
            return self.translate(text, depth + 1)
        if kind == "all":
            return self._all(text, depth)
        if kind in ("names", "any", "order"):
            if kind == "names" and text in ("none", "(none)"):
                return self._words(_NONE)
            return _JOINT.sub(lambda m: m[1] or self._words(_JOINTS[m[2]]), text)
        return text

    def _all(self, text: str, depth: int) -> str | None:
        """Translate messages in a row; one may have a ``; `` of its own."""
        pieces = text.split("; ")
        done: dict[int, str] = {0: ""}
        for end in range(1, len(pieces) + 1):
            for start in sorted(done):
                said = self.translate("; ".join(pieces[start:end]), depth + 1)
                if said is not None:
                    done[end] = f"{done[start]}; {said}" if start else said
                    break
        return done.get(len(pieces))


def read(folders: Iterable[str], code: str) -> dict[str, str]:
    """Return the sentences of a language in folders such as ``omphys_heat:locales``.

    A file that is not there, or that cannot be read, leaves its messages in English.
    """
    texts: dict[str, str] = {}
    for folder in folders:
        package, _, relative = folder.partition(":")
        try:
            file = files(package).joinpath(relative, f"{code}.messages.json")
            found = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
            for english, translation in found.items():
                _sentence(english, translation)
        except (ImportError, OSError, AttributeError, KeyError, TypeError, ValueError):
            continue
        texts = {**found, **texts}  # the core's own come first
    return texts


@cache
def _messages(code: str) -> Messages:
    from omphys.interfaces.api import installed_modules

    manifests = (status.manifest for status in installed_modules().statuses)
    folders = ["omphys:locales", *(m.locales for m in manifests if m is not None and m.locales)]
    return Messages(read(folders, code), language.tr)


def prepare() -> None:
    """Read the messages of the language in use, so that the first ones shown do not wait."""
    if language.current() != language.ENGLISH:
        _messages(language.current())


def translated(findings: Sequence[Finding]) -> tuple[Finding, ...]:
    """Return the findings with their messages in the language of the interface.

    Call it last: what reads a message to know what it is about reads it in English. What the
    check said stays in :attr:`~.validation.Finding.detail`.
    """
    code = language.current()
    if code == language.ENGLISH:
        return tuple(findings)
    said = _messages(code)
    return tuple(_shown(item, said) for item in findings)


def in_language(message: str) -> str:
    """Return a message of the check in the language of the interface, or as it is."""
    code = language.current()
    return message if code == language.ENGLISH else _told(message, _messages(code))


def field_words(name: str) -> str:
    """Return the name of a result in words, in the language of the interface.

    Examples
    --------
    >>> field_words("electric_potential")
    'electric potential'
    """
    return in_language(name.replace("_", " "))


def _told(message: str, messages: Messages) -> str:
    said = message.strip()
    text = messages.translate(said)
    return message if text is None else message.replace(said, text)  # it stays indented


def _shown(item: Finding, messages: Messages) -> Finding:
    text = _told(item.message, messages)
    if text == item.message:
        return item
    detail = "\n".join(filter(None, (item.message.strip(), item.detail)))
    return replace(item, message=text, detail=detail)
