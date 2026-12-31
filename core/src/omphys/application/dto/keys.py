"""The keys a block of the model file accepts, for "did you mean ..." on a misspelt key (RNF-11).

Pydantic reports a key that a block does not accept (``materails:``) as
``Extra inputs are not permitted``, at the key's location, without saying which
keys the block takes. :func:`accepted_keys` walks the schema classes along that
location to find the block's class and its keys; :func:`unknown_key_message`
adds the close ones (``did you mean materials?``) and, for a small block, the
whole list. :func:`described_errors` does so for every error of a document and
leaves one message per mistake: a misspelt required key is not also reported as
missing, and a block with a wrong key is not also refused as the text or the
number it could have been.
"""

from __future__ import annotations

import re
import types
from collections.abc import Iterable, Mapping, Sequence
from typing import Annotated, Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel

from omphys.application.dto.schema import ModelDoc
from omphys.domain.shared import did_you_mean
from omphys.domain.shared.quantity import decimal_comma
from omphys.domain.shared.suggest import close_names

SMALL_BLOCK = 10
"""A block with at most this many keys has them all listed in the message."""

type LocPart = str | int

VALIDATOR_LABEL = re.compile(r"^function-(?:after|before|wrap|plain)\[.*?(?:, (\w+))?\]+$")
"""How Pydantic names, in a location, a class checked by a validator
(``function-after[_check(), PropertyDoc]``); not a key of the file."""


KIND_ERRORS = frozenset(
    {
        "bool_type",
        "dict_type",
        "float_type",
        "int_type",
        "list_type",
        "literal_error",
        "model_type",
        "string_type",
    }
)
"""Pydantic's errors on a value of another kind (a mapping where text is expected)."""


def is_label(part: LocPart) -> bool:
    """Whether a part of a Pydantic location is a validator's label rather than a key."""
    return isinstance(part, str) and VALIDATOR_LABEL.match(part) is not None


TYPE_LABEL = re.compile(
    r"^(?:str|int|float|bool|\[key\]|(?:list|dict|tuple|union|nullable|literal|is-instance"
    r"|lax-or-strict|json-or-python|constrained-str)\[.*\]|[A-Z]\w*Doc)$"
)
"""How Pydantic names, in a location, a type that is not a class checked by a validator."""


def in_document(raw: Sequence[LocPart], data: Any) -> tuple[LocPart, ...]:
    """Return a location of Pydantic with only what is in the document.

    Pydantic also puts there the alternatives it tried (``str``, ``ExpressionDoc``, the ``type``
    of a step) and the fields that a class makes for itself (``law_keys``). The key that is
    missing, which ends the location, stays. A key that is no text is as YAML has it: ``null``.

    Parameters
    ----------
    raw : sequence of str or int
        Pydantic's ``loc``.
    data : Any
        The document.
    """
    location: list[LocPart] = []
    value = data
    for position, part in enumerate(raw):
        if isinstance(value, Mapping):
            key = part if isinstance(part, str) and part in value else _own_key(value, part)
            if key is not _NOT_THERE:
                location.append(shown_key(key))
                value = value[key]
                continue
        elif isinstance(value, list) and isinstance(part, int) and 0 <= part < len(value):
            location.append(part)
            value = value[part]
            continue
        last = position == len(raw) - 1
        if last and not is_label(part) and not TYPE_LABEL.match(str(part)):
            location.append(part)
    return tuple(location)


_NOT_THERE = object()


def _own_key(value: Mapping[Any, Any], part: LocPart) -> Any:
    """Return the key that is no text that Pydantic calls ``part``: ``None`` is ``'None'``."""
    for key in value:
        if not isinstance(key, str) and (key == part or str(key) == str(part)):
            return key
    return _NOT_THERE


def shown_key(key: Any) -> str:
    """Return a key that is no text as YAML has it: ``null``, ``true``, ``1.5``."""
    if key is None:
        return "null"
    return str(key).lower() if isinstance(key, bool) else str(key)


def key_message(item: Mapping[str, Any], shown: LocPart) -> str | None:
    """Return the message of a key that is no text, or ``None`` if the error is another one."""
    if item["type"] != "invalid_key" and "[key]" not in item["loc"][-1:]:
        return None
    return f"a key must be text, got {shown}: write it in quotes, as in '{shown}'"


def accepted_keys(
    location: Sequence[LocPart], root: type[BaseModel] = ModelDoc
) -> tuple[str, ...]:
    """Return the keys accepted by the block at ``location`` (Pydantic's ``loc``, raw).

    Parameters
    ----------
    location : sequence of str or int
        Where the block is, as Pydantic gives it: keys, list indices and the
        tag of a discriminated union (e.g. ``('studies', 'main', 'steps', 0,
        'transient')``).
    root : type of BaseModel, optional
        The class of the whole document.

    Returns
    -------
    tuple of str
        The block's keys (by their name in the file, aliases included), in
        the order of the class; empty when the block is not a fixed set of
        keys (a mapping of names) or cannot be found.
    """
    current: list[Any] = [root]
    for part in location:
        current = [found for annotation in current for found in _step(annotation, part)]
        if not current:
            return ()
    keys: dict[str, None] = {}
    for annotation in current:
        for model in _models(annotation):
            keys.update(dict.fromkeys(_names(model)))
    return tuple(keys)


def described_errors(
    items: Iterable[Mapping[str, Any]], root: type[BaseModel] = ModelDoc, data: Any = None
) -> list[tuple[tuple[LocPart, ...], str]]:
    """Return where each mistake of a document is and what to say, one message per mistake.

    Pydantic reports some mistakes several times, and only the useful report is kept:

    - a misspelt required key (``regoins:``) is an unknown key and a missing
      one: the unknown key stays, completed with the key it stands for. This is
      done only when the missing key is the closest valid one, and once per
      missing key, so a key that is really absent is still reported;
    - a value of several alternatives (text, number or block) is refused by each
      of them: when one was entered (it reports its content), the others, which
      only say the value is of another kind, are left out.

    Parameters
    ----------
    items : iterable of mapping
        ``ValidationError.errors()``.
    root : type of BaseModel, optional
        The class that was validated.
    data : Any, optional
        The document, to show a key that is no text as it is there.

    Returns
    -------
    list of tuple
        Pydantic's location, raw, and the message (:func:`error_message`), in
        Pydantic's order.
    """
    errors = _of_the_alternative_entered(
        [(tuple(p for p in item["loc"] if isinstance(p, str | int)), item) for item in items],
        root,
    )
    missing_for = _misspelt_required(errors, root)
    renamed = {(*unknown[:-1], missing) for unknown, missing in missing_for.items()}
    described = []
    for location, item in errors:
        if item["type"] == "missing" and location in renamed:
            continue
        written = in_document(location, data) or ("",)
        message = key_message(item, written[-1]) or error_message(item, root)
        if item["type"] == "extra_forbidden" and location in missing_for:
            link = " " if message.endswith("?") else ". "
            message += f"{link}Required key missing: {missing_for[location]}"
        described.append((location, message))
    return described


type _Error = tuple[tuple[LocPart, ...], Mapping[str, Any]]


def _of_the_alternative_entered(errors: list[_Error], root: type[BaseModel]) -> list[_Error]:
    """Leave out "of another kind" errors of a value for which one alternative was entered."""
    entered: set[tuple[LocPart, ...]] = set()
    refused: list[tuple[LocPart, ...] | None] = []
    for location, item in errors:
        outside = None
        for end in _alternatives(location, root):
            if item["type"] in KIND_ERRORS and _only_labels(location[end:]):
                outside = location[:end] if outside is None else outside
            else:
                entered.add(location[:end])
        refused.append(outside)
    return [e for e, outside in zip(errors, refused, strict=True) if outside not in entered]


def _alternatives(location: tuple[LocPart, ...], root: type[BaseModel]) -> list[int]:
    """Return the lengths of the prefixes of ``location`` that hold a value of alternatives.

    The part that follows such a prefix is the name of an alternative, not a key.
    """
    ends = []
    current: list[Any] = [root]
    for end, part in enumerate(location):
        if any(_is_choice(annotation) for annotation in current):
            ends.append(end)
        current = [found for annotation in current for found in _step(annotation, part)]
    return ends


def _is_choice(annotation: Any) -> bool:
    """Whether an annotation is a union of two or more alternatives, ``None`` left out."""
    annotation = _unwrap(annotation)
    if get_origin(annotation) not in (Union, types.UnionType):
        return False
    members = [a for a in get_args(annotation) if a is not type(None)]
    return len(members) > 1 or _is_choice(members[0])


def _only_labels(rest: tuple[LocPart, ...]) -> bool:
    """Whether what follows a value of alternatives names one of them and nothing inside it.

    A union nested in the alternatives takes two parts: ``union[str,int,float]``, ``str``.
    """
    return len(rest) == 1 or (len(rest) == 2 and str(rest[0]).startswith("union["))


def _misspelt_required(
    errors: list[_Error], root: type[BaseModel]
) -> dict[tuple[LocPart, ...], str]:
    """Return the required key each unknown key stands for, by the unknown key's location."""
    missing = {location for location, item in errors if item["type"] == "missing"}
    claims: dict[tuple[LocPart, ...], list[str]] = {}
    for location, item in errors:
        if item["type"] != "extra_forbidden" or not location:
            continue
        *block, key = location
        closest = close_names(key, accepted_keys(block, root))[:1]
        if closest and (*block, *closest) in missing:
            claims.setdefault((*block, *closest), []).append(str(key))
    found: dict[tuple[LocPart, ...], str] = {}
    for (*block, wanted), keys in claims.items():
        best = (*close_names(wanted, keys), *keys)[0]
        found[(*block, best)] = str(wanted)
    return found


def error_message(item: Mapping[str, Any], root: type[BaseModel] = ModelDoc) -> str:
    """Return the message of one Pydantic error, completed for an unknown key.

    Parameters
    ----------
    item : mapping
        One of ``ValidationError.errors()``.
    root : type of BaseModel, optional
        The class that was validated.

    Returns
    -------
    str
        Pydantic's message, completed when the error is an unknown key; for a number written
        with a comma, what to write.
    """
    message = str(item["msg"])
    if item.get("type") in ("float_parsing", "int_parsing"):
        return decimal_comma(str(item.get("input"))) or message
    if item.get("type") != "extra_forbidden":
        return message
    location = tuple(p for p in item.get("loc", ()) if isinstance(p, str | int))
    return unknown_key_message(message, location, root)


def unknown_key_message(
    message: str, location: Sequence[LocPart], root: type[BaseModel] = ModelDoc
) -> str:
    """Add to Pydantic's message on an unknown key the close keys and, for a small block, all.

    Parameters
    ----------
    message : str
        Pydantic's message (``Extra inputs are not permitted``), kept as is.
    location : sequence of str or int
        Pydantic's ``loc`` of the unknown key (the key is the last part).
    root : type of BaseModel, optional
        The class that was validated.

    Returns
    -------
    str
        For example ``Extra inputs are not permitted; did you mean materials?``,
        or ``...; valid keys: max_size, min_size, ...`` for a block of a few keys; the
        message unchanged when the block cannot be found.
    """
    if not location:
        return message
    *parent, key = location
    valid = accepted_keys(parent, root)
    if not valid:
        return message
    hint = did_you_mean(key, valid)
    text = f"{message}; {hint}" if hint else message
    if len(valid) <= SMALL_BLOCK:
        text += f"{' V' if hint else '; v'}alid keys: {', '.join(valid)}"
    return text


def _step(annotation: Any, part: LocPart) -> list[Any]:
    """Return the annotations reached from ``annotation`` by one part of a location."""
    annotation = _unwrap(annotation)
    label = VALIDATOR_LABEL.match(part) if isinstance(part, str) else None
    if label is not None:  # names the class checked, not a key: stay at this level
        named = [m for m in _models(annotation) if m.__name__ == label.group(1)]
        return named or [annotation]
    origin = get_origin(annotation)
    if origin in (Union, types.UnionType):
        members = [_unwrap(a) for a in get_args(annotation) if a is not type(None)]
        tagged = [m for m in members if isinstance(part, str) and part in _labels(m)]
        if tagged:  # the tag Pydantic puts in the location of a union member
            return tagged
        return [found for member in members for found in _step(member, part)]
    if origin in (list, tuple, set, frozenset) or _is_sequence(origin):
        args = get_args(annotation)
        return [args[0]] if isinstance(part, int) and args else []
    if origin is dict or _is_mapping(origin):
        args = get_args(annotation)
        return [args[1]] if isinstance(part, str) and len(args) == 2 else []
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        for name, field in annotation.model_fields.items():
            if part in {name, field.alias}:
                return [field.annotation]
    return []


def _models(annotation: Any) -> list[type[BaseModel]]:
    """Return the schema classes an annotation may be (members of a union, ``None`` left out)."""
    annotation = _unwrap(annotation)
    if get_origin(annotation) in (Union, types.UnionType):
        return [m for a in get_args(annotation) for m in _models(a)]
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    return []


def _names(model: type[BaseModel]) -> list[str]:
    """Return the keys of a schema class as written in the file (the alias when there is one)."""
    return [field.alias or name for name, field in model.model_fields.items()]


def _labels(member: Any) -> set[str]:
    """Return how Pydantic names a union member in a location: its tag (``type``) or class name."""
    if not (isinstance(member, type) and issubclass(member, BaseModel)):
        return set()
    labels = {member.__name__}
    field = member.model_fields.get("type")
    if field is not None and get_origin(field.annotation) is Literal:
        labels.update(str(value) for value in get_args(field.annotation))
    return labels


def _unwrap(annotation: Any) -> Any:
    """Strip ``Annotated`` (and the type aliases of ``type X = ...``)."""
    while True:
        value = getattr(annotation, "__value__", None)  # a ``type`` statement alias
        if value is not None:
            annotation = value
        elif get_origin(annotation) is Annotated:
            annotation = get_args(annotation)[0]
        else:
            return annotation


def _is_sequence(origin: Any) -> bool:
    return isinstance(origin, type) and issubclass(origin, Sequence) and origin is not str


def _is_mapping(origin: Any) -> bool:
    return isinstance(origin, type) and issubclass(origin, Mapping)
