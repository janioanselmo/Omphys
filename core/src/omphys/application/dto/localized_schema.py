"""The complete model schema with its titles and descriptions in another language (ADR 0073).

A translation is looked up by the English text itself, so it can never stay with a text that
changed: that one is shown in English until it is translated again. Names, units, values and
everything else a model file may hold are left as they are.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from omphys.domain.shared.titles import choice_title, title_from

TITLE, TITLES = "x-omphys-title", "x-omphys-titles"
SYNONYMS = "x-omphys-synonyms"

_VALUES = frozenset({"default", "const", "enum", "examples", "required"})
"""Keywords that hold values of the model file, not schemas."""

Say = Callable[[str], str | None]


def localized_schema(schema: Mapping[str, Any], texts: Mapping[str, str]) -> dict[str, Any]:
    """Return a schema with its titles and descriptions translated.

    A key, a type or a choice without a title of its own gets one where ``texts`` has the title
    that its name gives. The English title of what gets another one joins its synonyms, so that
    a search finds it in both languages.

    Parameters
    ----------
    schema : Mapping
        The complete schema, in English. It is not changed.
    texts : Mapping
        The translation of each English text; one that is not there stays in English.
    """
    return _schema(schema, texts.get)


def schema_texts(schema: Mapping[str, Any]) -> frozenset[str]:
    """Return the English titles and descriptions of a schema: all there is to translate."""
    found: set[str] = set()

    def say(text: str) -> None:
        if any(letter.isalpha() for letter in text):
            found.add(text)

    _schema(schema, say)
    return frozenset(found)


def _schema(schema: Mapping[str, Any], say: Say, name: str = "") -> dict[str, Any]:
    """Translate one schema; ``name`` is the key it describes, if it is that of a key."""
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key == "description" and isinstance(value, str):
            out[key] = say(value) or value
        elif key in ("properties", "$defs"):
            named = key == "properties"
            out[key] = {k: _schema(v, say, k if named else "") for k, v in value.items()}
        elif key in _VALUES or key.startswith("x-omphys-"):
            out[key] = value
        else:
            out[key] = _any(value, say)
    _title(out, schema, say, name)
    _choices(out, schema, say)
    return out


def _any(value: Any, say: Say) -> Any:
    if isinstance(value, Mapping):
        return _schema(value, say)
    if isinstance(value, list):
        return [_any(item, say) for item in value]
    return value


def _title(out: dict[str, Any], schema: Mapping[str, Any], say: Say, name: str) -> None:
    kind = schema.get("properties", {}).get("type", {}).get("const")
    english = schema.get(TITLE) or _own_title(schema, name)
    if not english and isinstance(kind, str):
        english = choice_title(kind)
    if not english or not (title := say(english)):
        return
    out[TITLE] = title
    if isinstance(kind, str):
        out[SYNONYMS] = _with_english(schema.get(SYNONYMS, ()), english, title)


def _own_title(schema: Mapping[str, Any], name: str) -> str:
    """Return the title of a key: one written by hand, else its name in words."""
    title = schema.get("title")
    if isinstance(title, str) and " " in title and title.lower() != name.replace("_", " "):
        return title if name else ""
    return title_from(name) if name else ""


def _choices(out: dict[str, Any], schema: Mapping[str, Any], say: Say) -> None:
    given: Mapping[str, str] = schema.get(TITLES, {})
    english = {
        text: given.get(text) or choice_title(text)
        for text in (*map(_written, schema.get("enum", ())), *given)
    }
    titles = {text: say(title) for text, title in english.items()}
    if not any(titles.values()):
        return
    out[TITLES] = {**given, **{text: title for text, title in titles.items() if title}}
    if TITLES in schema:  # a list of types, or the choices of an option
        synonyms = schema.get(SYNONYMS, {})
        out[SYNONYMS] = {
            text: _with_english(synonyms.get(text, ()), english[text], title or english[text])
            for text, title in titles.items()
            if title or text in synonyms
        }


def _with_english(synonyms: Any, english: str, title: str) -> list[str]:
    more = [] if english == title else [english.lower()]
    return list(dict.fromkeys((*synonyms, *more)))


def _written(value: Any) -> str:
    return str(value).lower() if isinstance(value, bool) else str(value)
