"""The solver's ``ExtraYaml``: model text merged into what the add-on writes (ADR 0039).

The escape hatch for whatever the analysis objects cannot say yet: a probe, a
material from the Omphys library, a physics option, a second study... The text
is a YAML mapping laid over the translated model:

- a mapping merges key by key, recursively (``physics: {bioheat: {options: ...}}``
  adds an option and keeps the rest of the physics);
- any other value (text, number, list) replaces the one the add-on wrote;
- ``null`` removes the key.

The merged model is checked by the engine (``omphys validate``, the same checks
as ``api.validate_text``) in the *Prepare* step, before a run.

FreeCAD ships PyYAML; without it, the text must be JSON (a subset of YAML).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any


class ExtraYamlError(ValueError):
    """``ExtraYaml`` text that is not a YAML mapping."""


def text_of(value: Any) -> str:
    """Return the text of the property: a string, or the lines of a string list."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return "\n".join(str(line) for line in value)


def parse(text: str) -> dict[str, Any]:
    """Read ``ExtraYaml`` text as a mapping; empty text gives an empty mapping.

    Raises
    ------
    ExtraYamlError
        If the text is not YAML (JSON without PyYAML), or not a mapping.
    """
    if not text.strip():
        return {}
    try:
        import yaml
    except ImportError:  # pragma: no cover - FreeCAD ships PyYAML
        try:
            data = json.loads(text)
        except json.JSONDecodeError as error:
            msg = f"PyYAML is missing, so ExtraYaml must be JSON: {error}"
            raise ExtraYamlError(msg) from error
    else:
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as error:
            msg = f"not valid YAML: {error}".replace("\n", " ")
            raise ExtraYamlError(msg) from error
    if data is None:
        return {}
    if not isinstance(data, dict):
        msg = f"expected a mapping of model keys, got {type(data).__name__}"
        raise ExtraYamlError(msg)
    return data


def merge(model: dict[str, Any], extra: Mapping[str, Any], path: str = "") -> list[str]:
    """Lay ``extra`` over ``model``, in place; return the dotted paths it set or removed.

    Examples
    --------
    >>> model = {"physics": {"heat": {"type": "heat_transfer"}}, "output": {"formats": ["vtk"]}}
    >>> merge(model, {"physics": {"heat": {"options": {"a": "b"}}}, "output": None})
    ['physics.heat.options', 'output (removed)']
    >>> model
    {'physics': {'heat': {'type': 'heat_transfer', 'options': {'a': 'b'}}}}
    """
    touched: list[str] = []
    for key, value in extra.items():
        name = f"{path}.{key}" if path else str(key)
        if value is None:
            if key in model:
                del model[key]
                touched.append(f"{name} (removed)")
            continue
        current = model.get(key)
        if isinstance(value, Mapping) and isinstance(current, dict):
            touched.extend(merge(current, value, name))
        else:
            model[key] = _plain(value)
            touched.append(name)
    return touched


def _plain(value: Any) -> Any:
    """Copy parsed data into plain dicts and lists (what the YAML writer takes)."""
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(item) for item in value]
    return value


__all__ = ["ExtraYamlError", "merge", "parse", "text_of"]
