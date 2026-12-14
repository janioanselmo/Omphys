"""The keys a block of the model file accepts, for "did you mean ..." on a misspelt key (RNF-11).

Pydantic reports a key that a block does not accept (``materails:``) as
``Extra inputs are not permitted``, at the key's location, without saying which
keys the block takes. :func:`accepted_keys` walks the schema classes along that
location to find the block's class and its keys; :func:`unknown_key_message`
adds the close ones (``did you mean materials?``) and, for a small block, the
whole list.
"""

from __future__ import annotations

import re
import types
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel

from omphys.application.dto.schema import ModelDoc
from omphys.domain.shared import did_you_mean

SMALL_BLOCK = 10
"""A block with at most this many keys has them all listed in the message."""

type LocPart = str | int

VALIDATOR_LABEL = re.compile(r"^function-(?:after|before|wrap|plain)\[.*?(?:, (\w+))?\]$")
"""How Pydantic names, in a location, a class checked by a validator
(``function-after[_check(), PropertyDoc]``); not a key of the file."""


def is_label(part: LocPart) -> bool:
    """Whether a part of a Pydantic location is a validator's label rather than a key."""
    return isinstance(part, str) and VALIDATOR_LABEL.match(part) is not None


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
        Pydantic's message, completed when the error is an unknown key.
    """
    message = str(item["msg"])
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
