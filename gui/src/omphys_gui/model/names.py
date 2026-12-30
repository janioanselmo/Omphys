"""Rename what expressions read by name: parameters, state and global variables; and probes.

The name changes in every place of the model that means that entry: its key, the ``$name`` and
``$(...)`` values, the expressions, the tables in a variable, ``sweep``, the events, the fields
aggregated over regions and the results asked for by name (``probe.<name>...``). In an
expression only a whole name changes, never a part of another one, a unit or a number.

The text of the file is edited in place (:meth:`ModelDocument.edit_scalars`), so comments, line
breaks and quotes stay. Where a text is an expression follows what Omphys reads as one when it
puts the parameters in (ADR 0031): as there, a parameter hides a variable of the same name.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from typing import Any

from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument, ScalarEdit
from omphys_gui.model.language import later, tr
from omphys_gui.model.messages import in_language
from omphys_gui.model.titles import plain_letters
from omphys_gui.model.validation import Finding, validate

PARAMETERS = "parameters"
PROBES = "probes"
STATES = "state_variables"
GLOBALS = "global_variables"

SECTIONS = (PROBES, PARAMETERS, STATES, GLOBALS)
"""The sections whose entries :func:`rename` renames."""

_READ = (PARAMETERS, STATES, GLOBALS)
"""Those whose names expressions read: one name cannot be in two of them."""

_NUMBER = r"(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?"
_PIECE = re.compile(rf"{_NUMBER}|\[[^\[\]]*\]|(?P<name>[A-Za-z_][A-Za-z0-9_]*)")
"""A number, a unit in brackets or a name of the expression language (ADR 0015)."""

_QUANTITY = re.compile(rf"\s*[+-]?{_NUMBER}\s*(?:$|[^\s*/^+\-<>=,)\[])")
"""A number alone or with a unit, ``0.1 S/m``: after a number, an expression has an operator."""

_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*")
NAME_RULE = later("a name has letters, digits, _, - and ., and starts with a letter: {0!r}")
_YAML_WORDS = frozenset({"true", "false", "null", "yes", "no", "on", "off"})


def names_in(expression: str) -> tuple[str, ...]:
    """Return the names of an expression, in order, functions and coordinates included.

    Examples
    --------
    >>> names_in("k*L_k + 2e3[k*L]*sin(k)")
    ('k', 'L_k', 'sin', 'k')
    """
    return tuple(m["name"] for m in _PIECE.finditer(expression) if m["name"])


def replace_name(expression: str, old: str, new: str) -> str:
    """Return an expression with a name changed, everything else as written.

    Examples
    --------
    >>> replace_name("k*L_k + 2e3[k*L]*sin(k)", "k", "conductivity")
    'conductivity*L_k + 2e3[k*L]*sin(conductivity)'
    """
    return _PIECE.sub(lambda m: new if m["name"] == old else m.group(), expression)


def rename(document: ModelDocument, path: KeyPath, name: str) -> KeyPath:
    """Rename an entry of a section of :data:`SECTIONS`, and what in the model names it.

    Raises
    ------
    DocumentError
        If the name is taken, is not one an expression can read, or the check finds
        a problem with it that the model did not have; the document stays as it was.
    """
    section, old = str(path[0]), str(path[-1])
    _check_name(document.data, section, name)
    changes = _Changes(document.data, section, old, name)
    wanted = changes.of(document.data)
    before = document.text
    found = _errors(document)
    try:
        document.edit_scalars(changes.edits)
        if _plain(document.data) != wanted:
            raise DocumentError(
                tr("{0} cannot be renamed here: change it in the YAML tab").format(old)
            )
        after = _errors(document)
        if len(after) > len(found):
            known = {item.message for item in found}
            new = next((e for e in after if e.message not in known), after[0])
            why = in_language(new.message)
            raise DocumentError(tr("{0} cannot be the name: {1}").format(name, why))
    except DocumentError:
        document.set_text(before)
        raise
    return (section, name)


def names_it(study: ModelDocument, model: ModelDocument, section: str, name: str) -> bool:
    """Whether a sensitivity study names an entry that its model has, or had before a rename."""
    changes = _Changes(model.data, section, name, f"{name}_")
    changes.of(study.data)
    return bool(changes.edits)


def _errors(document: ModelDocument) -> tuple[Finding, ...]:
    return validate(document.text, document.base_folder).errors


def file_name(document: ModelDocument) -> str:
    r"""Return the name to offer for the file of a model that has none: from the model's own.

    Examples
    --------
    >>> file_name(ModelDocument("name: Steel wall, 20 cm\n"))
    'steel_wall_20_cm.yaml'
    """
    name = str(document.value(("name",)) or "")
    words = re.findall(r"[a-z0-9.-]+", plain_letters(name if name != "untitled" else ""))
    return f"{'_'.join(words).strip('.-') or tr('model')}.yaml"


# ---------------------------------------------------------------------- the new name
def is_name(name: str) -> bool:
    """Whether a model file takes this as the name of a boundary, a region, a material..."""
    return _NAME.fullmatch(name) is not None


def _check_name(data: Any, section: str, name: str) -> None:
    if not _NAME.fullmatch(name) and section != PARAMETERS:
        raise DocumentError(tr(NAME_RULE).format(name))
    if name.lower() in _YAML_WORDS:
        raise DocumentError(tr("{0} is not a name in YAML: it reads it as a value").format(name))
    kinds = _READ if section in _READ else (section,)
    if any(name in _names(data, kind) for kind in kinds):
        raise DocumentError(tr("the name {0} is taken").format(name))
    if section not in _READ:
        return
    refusal = _refusal(name)
    if refusal:
        raise DocumentError(
            refusal
            if section == PARAMETERS
            else tr(
                "{0!r} cannot name a variable: an expression reads a name of "
                "letters, digits and _ that is not a coordinate, t, time, a "
                "constant, a function or and/or/not"
            ).format(name)
        )
    if name in _names_read(data):
        raise DocumentError(
            tr("the name {0} is taken: the model reads another value by it").format(name)
        )


def _refusal(name: str) -> str:
    """Return why Omphys does not take a name for a parameter; empty when it does."""
    from omphys.interfaces.api import validate_text

    report = validate_text(json.dumps({"schema_version": 1, PARAMETERS: {name: 1}}))
    place = (PARAMETERS, name)
    return next(
        (in_language(p.message) for p in report.problems if tuple(p.location) == place), ""
    )


def _names_read(data: Any) -> set[str]:
    """Return every name the values, expressions and tables of a model read."""
    found: set[str] = set()
    for path, parent, value in _strings(data, (), None):
        if _is_reference(value) or _is_expression(path, parent, value):
            found.update(names_in(value))
        elif path[:2] == ("output", "region_aggregates") and len(path) == 3:
            found.add(value)
    for path, parent in _keys(data, ()):
        if _is_variable(path, parent):
            found.add(str(path[-1]))
    return found


# ---------------------------------------------------------------------- the places
def _is_reference(value: str) -> bool:
    return value.lstrip().startswith("$")


def _is_expression(path: KeyPath, parent: Any, value: str) -> bool:
    """Whether the text at a place is an expression, by the rules of the parameters (ADR 0031)."""
    key = path[-1] if path else ""
    if key == "expression" or path == ("verification", "solution"):
        return True
    if len(path) == 3:
        return (path[0] == STATES and key in ("rate", "maximum")) or (
            path[0] == "events" and key == "value"
        )
    law = len(path) == 5 and path[0] == "materials" and path[2] == "properties"
    if law and isinstance(parent, Mapping) and "model" in parent:
        return key not in ("model", "reference") and not _QUANTITY.match(value)
    return False


def _is_variable(path: KeyPath, parent: Any) -> bool:
    """Whether a key is the variable of a table or of a validity range."""
    if len(path) < 2 or path[-1] == "value":
        return False
    if path[-2] == "table":
        return isinstance(parent, Mapping) and "value" in parent
    return path[-2] == "valid_for" and path[0] == "materials" and len(path) == 6


class _Changes:
    """What a new name changes in a model: the values it will have, and the edits of its text."""

    def __init__(self, data: Any, section: str, old: str, new: str) -> None:
        self._section, self._old, self._new = section, old, new
        self._probes = {*_names(data, PROBES), old}
        self._physics = _names(data, "physics")
        hidden = section != PARAMETERS and old in _names(data, PARAMETERS)
        self._in_expressions = section in _READ and not hidden
        self.edits: list[ScalarEdit] = []

    def of(self, value: Any, path: KeyPath = (), parent: Any = None) -> Any:
        """Return a copy of a value with the new name, noting the edits that give it."""
        if isinstance(value, Mapping):
            result = {}
            for key, item in value.items():
                where = (*path, key)
                name = str(key)
                if name == self._old and self._names_key(where, value):
                    self.edits.append(ScalarEdit(where, self._name, key=True))
                    name = self._new
                result[name] = self.of(item, where, value)
            return result
        if isinstance(value, Sequence) and not isinstance(value, str):
            return [self.of(item, (*path, place), value) for place, item in enumerate(value)]
        change = self._change(value, path, parent) if isinstance(value, str) else None
        if change is None or change(value) == value:
            return value
        self.edits.append(ScalarEdit(path, change))
        return change(value)

    def _names_key(self, path: KeyPath, parent: Any) -> bool:
        if path[:-1] in ((self._section,), ("sweep", self._section)):
            return True
        return self._section in (STATES, GLOBALS) and _is_variable(path, parent)

    def _change(self, value: str, path: KeyPath, parent: Any) -> Callable[[str], str] | None:
        """Return how the text at a place changes; none where it cannot name the entry."""
        section = self._section
        if self._in_expressions and _is_expression(path, parent, value):
            return self._tokens
        if section == PARAMETERS:
            return self._tokens if _is_reference(value) else None
        if path[:2] == ("sweep", "results") or path[:1] == ("results",):  # a study's
            return self._pattern
        named = (
            (section == PROBES and len(path) == 3 and path[::2] == ("events", "probe"))
            or (section == GLOBALS and len(path) == 3 and path[::2] == ("events", "set"))
            or (section == STATES and path[:-1] == ("output", "region_aggregates"))
        )
        return self._name if named and value == self._old else None

    def _tokens(self, text: str) -> str:
        return replace_name(text, self._old, self._new)

    def _name(self, text: str) -> str:
        """Change a name written alone: the last word of its text, which may have quotes."""
        head, _, tail = text.rpartition(self._old)
        return f"{head}{self._new}{tail}"

    def _pattern(self, text: str) -> str:
        """Change ``probe.<probe>.<physics>.<field>`` or ``field.<physics>.<field>``.

        The name must be written whole: ``probe.ti*`` stays as it is.
        """
        probe = rf"probe\.{_any_of(self._probes)}"
        if self._section == PROBES:
            held, name = r"probe\.", _any_of(self._probes, wild=False)
        elif self._section == STATES:
            physics = _any_of(self._physics)
            held, name = rf"(?:field|{probe})\.{physics}\.", re.escape(self._old)
        else:
            return text
        found = re.match(rf"(['\"]?{held})({name})(?=[.@'\"]|$)", text)
        if found is None or found[2] != self._old:
            return text
        return f"{found[1]}{self._new}{text[found.end() :]}"


def _any_of(names: Iterable[str], *, wild: bool = True) -> str:
    """Return a pattern of one of some names, the longest that fits, or of a part with ``*``."""
    options = [re.escape(name) for name in sorted(names, key=len, reverse=True)]
    if wild:
        options.append(r"[^.]*[*?\[][^.]*")
    return f"(?:{'|'.join(options)})"


# ---------------------------------------------------------------------- reading
def _strings(value: Any, path: KeyPath, parent: Any) -> Iterator[tuple[KeyPath, Any, str]]:
    if isinstance(value, str):
        yield path, parent, value
        return
    for key, item in _items(value):
        yield from _strings(item, (*path, key), value)


def _keys(value: Any, path: KeyPath) -> Iterator[tuple[KeyPath, Any]]:
    for key, item in _items(value):
        if isinstance(value, Mapping):
            yield (*path, key), value
        yield from _keys(item, (*path, key))


def _items(value: Any) -> Iterable[tuple[Any, Any]]:
    if isinstance(value, Mapping):
        return value.items()
    return enumerate(value) if isinstance(value, Sequence) and not isinstance(value, str) else ()


def _names(data: Any, section: str) -> tuple[str, ...]:
    found = data.get(section) if isinstance(data, Mapping) else None
    return tuple(map(str, found)) if isinstance(found, Mapping) else ()


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, str):
        return [_plain(item) for item in value]
    return value
