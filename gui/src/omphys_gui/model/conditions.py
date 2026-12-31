"""The conditions and sources of a model, by the place of the geometry where they are.

The physics of the model say what each place can have (:class:`~omphys_gui.model.nodes.Catalog`):
nothing here knows a physics or a condition by name.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from omphys_gui.model.document import KeyPath
from omphys_gui.model.nodes import CONDITIONS, PHYSICS, SOURCES, Catalog, Offer, names_in

_PLACES = {CONDITIONS: "boundaries", SOURCES: "regions"}
"""The key that says where a condition or a source is."""


@dataclass(frozen=True, slots=True)
class PhysicsHere:
    """What a physics of the model has, and can have, in one place.

    Parameters
    ----------
    name : str
        Its name in the model.
    present : tuple of KeyPath
        The conditions or sources that are there.
    offers : tuple of Offer
        Those that can be added.
    """

    name: str
    present: tuple[KeyPath, ...]
    offers: tuple[Offer, ...]


def names_of_item(item: Any, block: str) -> tuple[str, ...]:
    """Return the names of the geometry where a condition or a source is.

    Examples
    --------
    >>> names_of_item({"type": "fixed", "boundaries": "wall"}, "boundary_conditions")
    ('wall',)
    """
    return _listed(item.get(_PLACES[block])) if isinstance(item, Mapping) else ()


def items(data: Any, block: str) -> Iterable[tuple[str, KeyPath, Mapping[str, Any]]]:
    """Give the conditions, or the sources, of every physics: the physics, the place, the item."""
    for physics in names_in(data, PHYSICS):
        entry = data["physics"][physics]
        listed = entry.get(block) if isinstance(entry, Mapping) else None
        if not isinstance(listed, Sequence) or isinstance(listed, str):
            continue
        for place, item in enumerate(listed):
            if isinstance(item, Mapping):
                yield physics, (*PHYSICS, physics, block, place), item


def can_have(
    data: Any,
    catalog: Catalog,
    block: str,
    name: str,
    regions: Sequence[str],
    *,
    interface: bool = False,
) -> tuple[PhysicsHere, ...]:
    """Return what each physics that reaches a place has there, and what it can have.

    Parameters
    ----------
    data : Any
        The model.
    catalog : Catalog
        What the modules declare.
    block : str
        ``boundary_conditions`` for a face, ``sources`` for a region.
    name : str
        The name of the place; empty for a face that has none yet.
    regions : sequence of str
        The region, or those that the face is of.
    interface : bool, optional
        Whether the face is an interface between two regions.
    """
    found = []
    for physics in names_in(data, PHYSICS):
        entry = data["physics"][physics]
        only = _listed(entry.get("regions")) if isinstance(entry, Mapping) else ()
        if only and regions and not {*only} & {*regions}:
            continue
        present, kinds = [], set()
        for owner, path, item in items(data, block):
            names = names_of_item(item, block)
            everywhere = block == SOURCES and not names  # in every region of the physics
            if owner == physics and (everywhere or (name and name in names)):
                present.append(path)
                kinds.add(str(item.get("type")))
        offers = tuple(
            offer
            for offer in catalog.items(data, physics, block)
            if offer.name not in kinds and _goes(offer.placement, interface=interface)
        )
        if present or offers:
            found.append(PhysicsHere(physics, tuple(present), offers))
    return tuple(found)


def _goes(placement: str, *, interface: bool) -> bool:
    return placement in ("", "any") or (placement == "interface") == interface


def _listed(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,) if value else ()
    return tuple(map(str, value)) if isinstance(value, Sequence) else ()
