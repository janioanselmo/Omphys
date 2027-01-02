"""All the names that a field may take at once, and those that nothing else has yet.

A field of a condition, a source or a material names places of the geometry. :func:`together`
says what *All* gives it, and what is left: the boundaries that no other condition of the same
physics has, the regions that no other source of it or no other material has. What is written is
a plain list of names, so a place that gets its name later is not in it.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from omphys_gui.model.conditions import items, names_of_item
from omphys_gui.model.document import KeyPath
from omphys_gui.model.forms import known_names, names_of
from omphys_gui.model.nodes import CONDITIONS, MATERIALS, PHYSICS, SOURCES, names_in

PLACES = ("regions", "boundaries", "interfaces")
"""The kinds of names of the geometry, those that a field can take together."""


@dataclass(frozen=True, slots=True)
class Together:
    """The names that a field can take at once.

    Parameters
    ----------
    every : tuple of str
        All that it may have.
    left : tuple of str, optional
        Those that nothing else like it has; ``None`` where the question has no meaning.
    """

    every: tuple[str, ...] = ()
    left: tuple[str, ...] | None = None


def together(
    data: Any,
    path: KeyPath,
    kind: str,
    beside: Mapping[str, Collection[str]] | None = None,
) -> Together:
    """Return the names that the field at a key path can take at once.

    Parameters
    ----------
    data : Any
        The model.
    path : KeyPath
        The field.
    kind : str
        What it names: one of :data:`PLACES`; anything else has no names to take together.
    beside : Mapping, optional
        The regions that each boundary is of, as the preview has them. Without it, a boundary
        where the physics is not solved cannot be told.

    Examples
    --------
    >>> model = {
    ...     "geometry": {"regions": ["core", "shell", "air"]},
    ...     "materials": {"copper": {"regions": "core"}, "steel": {"regions": []}},
    ... }
    >>> together(model, ("materials", "steel", "regions"), "regions")
    Together(every=('core', 'shell', 'air'), left=('shell', 'air'))
    """
    if kind not in PLACES or path[:1] == ("geometry",):
        return Together()
    every = known_names(data, kind)
    if path[:1] == MATERIALS and len(path) == 3:
        taken = {
            name
            for other in names_in(data, MATERIALS)
            if other != path[1]
            for name in _names(data["materials"][other], "regions")
        }
        return Together(every, tuple(name for name in every if name not in taken))
    if path[:1] != PHYSICS or len(path) != 5 or path[2] not in (CONDITIONS, SOURCES):
        return Together(every)
    physics, block = str(path[1]), str(path[2])
    every = _where_solved(data, physics, kind, every, beside or {})
    taken = set()
    for owner, place, item in items(data, block):
        if owner == physics and place != path[:4]:
            named = names_of_item(item, block)
            taken.update(named or (every if block == SOURCES else ()))  # none named: everywhere
    return Together(every, tuple(name for name in every if name not in taken))


def _where_solved(
    data: Any,
    physics: str,
    kind: str,
    names: Sequence[str],
    beside: Mapping[str, Collection[str]],
) -> tuple[str, ...]:
    """Leave out the places that are of no region of a physics."""
    only = {*_names(data["physics"][physics], "regions")}
    if not only:
        return tuple(names)
    if kind == "regions":
        return tuple(name for name in names if name in only)
    if kind == "interfaces":
        known = data["geometry"]["interfaces"]
        of = {
            str(name): _names(item, "between")
            for name, item in (known.items() if isinstance(known, Mapping) else ())
        }
    else:
        of = {name: tuple(regions) for name, regions in beside.items()}
    return tuple(name for name in names if not of.get(name) or only & {*of[name]})


def _names(entry: Any, key: str) -> tuple[str, ...]:
    return names_of(entry.get(key)) if isinstance(entry, Mapping) else ()
