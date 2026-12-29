"""Read the complete model schema (``api.model_schema(modules=True)``) at a place of a model.

The schema of a value often depends on the document: a physics' boundary conditions, options
and parameters depend on its ``type`` (``allOf`` of ``if``/``then``), a condition's fields on
its own ``type`` (``oneOf``), a study step's on its ``type`` (``oneOf`` with a
``discriminator``), the shape of ``geometry.source`` on the keys it has (``anyOf``).
:class:`SchemaIndex` follows the references and those choices for a key path, with the
document's values, and gives the schema that applies there.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from omphys_gui.model.document import KeyPath
from omphys_gui.model.titles import TITLE, TITLES, choice_text

Schema = dict[str, Any]
"""A JSON Schema object (a plain ``dict``)."""

_CHOICE_KEYS = ("anyOf", "oneOf")
_MISSING = object()


class SchemaIndex:
    """The complete model schema, read at any key path of a model.

    Parameters
    ----------
    schema : Mapping
        The JSON Schema of the model file, as ``omphys.interfaces.api.model_schema``
        returns it (best with ``modules=True``).
    """

    def __init__(self, schema: Mapping[str, Any]) -> None:
        self.root: Schema = dict(schema)
        self.definitions: Mapping[str, Any] = schema.get("$defs", {})

    # ------------------------------------------------------------------ public
    def at(self, data: Any, path: KeyPath) -> Schema:
        """Return the schema of the value at ``path`` of ``data``, choices resolved.

        An unknown place gives ``{}`` (anything goes).
        """
        schema, value = self.raw_at(data, path)
        return self.resolve(schema, value)

    def raw_at(self, data: Any, path: KeyPath) -> tuple[Schema, Any]:
        """Return the schema at ``path`` before its own choices are resolved, and the value."""
        schema: Schema = self.root
        value: Any = data
        for key in path:
            schema = self.child(schema, value, key)
            value = _child(value, key)
        return schema, (None if value is _MISSING else value)

    def child(self, schema: Schema, value: Any, key: str | int) -> Schema:
        """Return the schema of ``key`` inside a value whose schema is ``schema``."""
        resolved = self.resolve(schema, value)
        if isinstance(key, int):
            items = resolved.get("items")
            return dict(items) if isinstance(items, Mapping) else {}
        properties = resolved.get("properties", {})
        if key in properties:
            return dict(properties[key])
        extra = resolved.get("additionalProperties")
        return dict(extra) if isinstance(extra, Mapping) else {}

    def variants(self, schema: Schema) -> dict[str, Schema]:
        """Return the alternatives of a choice discriminated by ``type``, by type name.

        Empty when ``schema`` is not such a choice (e.g. a quantity's ``anyOf``).
        """
        schema = self.deref(schema)
        found: dict[str, Schema] = {}
        for key in _CHOICE_KEYS:
            for alternative in schema.get(key, ()):
                option = self.deref(alternative)
                name = type_constant(option)
                if name is not None:
                    found[name] = option
        return found

    def type_title(self, data: Any, path: KeyPath) -> str:
        """Return what a person reads for the ``type`` of the entry or item at ``path``."""
        raw, value = self.raw_at(data, path)
        kind = value.get("type") if isinstance(value, Mapping) else None
        if not isinstance(kind, str):
            return ""
        variant = self.variants(raw).get(kind)
        if variant is not None:
            return str(variant.get(TITLE) or choice_text(kind))
        rule = self.deref(raw).get("properties", {}).get("type", {})
        return choice_text(kind, rule.get(TITLES))

    def deref(self, schema: Mapping[str, Any]) -> Schema:
        """Follow ``$ref`` (keeping the keys written next to it)."""
        result = dict(schema)
        seen: set[str] = set()
        while "$ref" in result:
            reference = str(result.pop("$ref"))
            if reference in seen:
                break
            seen.add(reference)
            name = reference.rsplit("/", 1)[-1]
            target = self.definitions.get(name, {}) if reference.startswith("#/$defs/") else {}
            result = merge(dict(target), result)
        return result

    def resolve(self, schema: Mapping[str, Any], value: Any) -> Schema:
        """Resolve references, conditionals and object choices of ``schema`` for ``value``.

        The choices between a value and an object form (a quantity's text, expression or
        table) are kept: they are the field's own, and the form shows them.
        """
        result = self.deref(schema)
        if "x-omphys-kind" in result:
            return result
        for key in _CHOICE_KEYS:
            if key not in result:
                continue
            alternatives = [
                self.deref(a) for a in result[key] if self.deref(a).get("type") != "null"
            ]
            rest = {k: v for k, v in result.items() if k not in (*_CHOICE_KEYS, "discriminator")}
            objects = [a for a in alternatives if is_object(a)]
            if objects and (len(objects) == len(alternatives) or "properties" in rest):
                chosen = self._pick(objects, value)
                if chosen is not None:
                    result = merge(self.resolve(chosen, value), rest)
            elif len(alternatives) == 1:
                result = merge(self.resolve(alternatives[0], value), rest)
            break
        parts = result.pop("allOf", ())
        for part in parts:
            if "if" in part:
                if matches(part["if"], value):
                    result = merge(result, self.resolve(part.get("then", {}), value))
            else:
                result = merge(result, self.resolve(part, value))
        return result

    def _pick(self, objects: Sequence[Schema], value: Any) -> Schema | None:
        if len(objects) == 1:
            return objects[0]
        if not isinstance(value, Mapping):
            return None
        kind = value.get("type")
        for option in objects:
            if kind is not None and type_constant(option) == kind:
                return option
        keys = set(value)
        fitting = [
            option
            for option in objects
            if set(option.get("required", ())) <= keys
            and (
                option.get("additionalProperties") is not False
                or keys <= set(option.get("properties", {}))
            )
        ]
        return fitting[0] if len(fitting) == 1 else None


def is_object(schema: Mapping[str, Any]) -> bool:
    """Whether a schema describes a map with named keys."""
    return schema.get("type") == "object" or "properties" in schema


def type_constant(schema: Mapping[str, Any]) -> str | None:
    """Return the fixed value of the ``type`` key of an object schema, if it has one."""
    kind = schema.get("properties", {}).get("type", {})
    if "const" in kind:
        return str(kind["const"])
    values = kind.get("enum")
    if isinstance(values, list) and len(values) == 1:
        return str(values[0])
    return None


def matches(condition: Mapping[str, Any], value: Any) -> bool:
    """Whether ``value`` meets an ``if`` of the schema (constants of properties, required keys)."""
    if not isinstance(value, Mapping):
        return False
    if not set(condition.get("required", ())) <= set(value):
        return False
    for key, rule in condition.get("properties", {}).items():
        if key not in value:
            continue
        if "const" in rule and value[key] != rule["const"]:
            return False
        if "enum" in rule and value[key] not in rule["enum"]:
            return False
    return True


def merge(base: Mapping[str, Any], extra: Mapping[str, Any]) -> Schema:
    """Merge two schemas: properties key by key, ``required`` and the titles of choices united.

    The rest is from ``extra``.
    """
    result = dict(base)
    for key, value in extra.items():
        if key == "properties" and isinstance(result.get(key), Mapping):
            properties = dict(result[key])
            for name, rule in value.items():
                properties[name] = (
                    merge(properties[name], rule)
                    if isinstance(properties.get(name), Mapping)
                    else rule
                )
            result[key] = properties
        elif key == "required" and isinstance(result.get(key), list):
            result[key] = list(dict.fromkeys([*result[key], *value]))
        elif key == TITLES and isinstance(result.get(key), Mapping):
            result[key] = {**result[key], **value}  # one names some choices, the other the rest
        else:
            result[key] = value
    return result


def _child(value: Any, key: str | int) -> Any:
    if isinstance(value, Mapping):
        return value.get(key, _MISSING) if isinstance(key, str) else _MISSING
    if isinstance(value, Sequence) and not isinstance(value, str) and isinstance(key, int):
        return value[key] if -len(value) <= key < len(value) else _MISSING
    return _MISSING
