"""The conditions and sources of a model, by the place of the geometry where they are.

:func:`can_have` says what goes in a place, and :func:`shown` what a drawing shows there.

The physics of the model say what each place can have (:class:`~omphys_gui.model.nodes.Catalog`):
nothing here knows a physics or a condition by name.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from omphys_gui.model.document import KeyPath
from omphys_gui.model.nodes import CONDITIONS, PHYSICS, SOURCES, Catalog, Offer, names_in
from omphys_gui.model.schema import Schema, SchemaIndex
from omphys_gui.model.symbols import ARROWS, NO_WAY, symbol_of
from omphys_gui.model.units import pointed

Vector = tuple[float, float, float]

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


@dataclass(frozen=True, slots=True)
class Shown:
    """A condition as a drawing shows it.

    Parameters
    ----------
    path : KeyPath
        Where it is in the model.
    title : str
        What its type is called.
    symbol : str
        Its symbol (:data:`~omphys_gui.model.symbols.SYMBOLS`).
    names : tuple of str
        The boundaries and interfaces where it is.
    along : tuple of float, optional
        The way it points in the axes of the drawing, a unit vector, where it is the same
        everywhere.
    inwards : int, optional
        1 where it points into the body, -1 where it points out of it, 0 when it does not
        follow the face. Without ``along`` too, the direction is not known: the value is
        missing, is zero or changes with the place or the time.
    """

    path: KeyPath
    title: str
    symbol: str
    names: tuple[str, ...]
    along: Vector | None = None
    inwards: int = 0


def shown(data: Any, index: SchemaIndex) -> tuple[Shown, ...]:
    """Return the conditions of a model that are somewhere, to be drawn."""
    found = []
    for _, path, item in items(data, CONDITIONS):
        if names := names_of_item(item, CONDITIONS):
            rule = index.at(data, path)
            symbol = symbol_of(rule)
            along, inwards = _direction(data, item, rule) if symbol in ARROWS else (None, 0)
            if along is None and not inwards:
                symbol = NO_WAY.get(symbol, symbol)
            title = index.type_title(data, path)
            found.append(Shown(path, title, symbol, names, along, inwards))
    return tuple(found)


def _direction(data: Any, item: Mapping[str, Any], rule: Schema) -> tuple[Vector | None, int]:
    """Return where a condition points: along the axes, or into the body (1) or out of it (-1).

    The axes r and z of a section are drawn as x and y.
    """
    vector = [0.0, 0.0, 0.0]
    geometry = data.get("geometry")
    turned = isinstance(geometry, Mapping) and geometry.get("space") == "2d_axisymmetric"
    places = {"r": 0, "z": 1} if turned else {"x": 0, "y": 1, "z": 2}
    for key, about in rule.get("properties", {}).items():
        unit = about.get("x-omphys-unit")
        if unit is None or item.get(key) is None:
            continue
        value = _number(item[key], str(unit), data)
        if value is None:
            return None, 0
        _, _, axis = key.rpartition("_")
        if len(axis) > 1:
            return None, (value > 0) - (value < 0)
        if axis in places:
            vector[places[axis]] = value
    size = sum(each**2 for each in vector) ** 0.5
    if not size:
        return None, 0
    x, y, z = (each / size for each in vector)
    return (x, y, z), 0


def _number(value: Any, unit: str, data: Any) -> float | None:
    """Return a value in a unit, calculated from the parameters where it is; none if it varies."""
    from omphys.interfaces.api import constant_in

    value = pointed(value) if isinstance(value, str) else value
    return constant_in(value, unit, data.get("parameters"))


def _goes(placement: str, *, interface: bool) -> bool:
    return placement in ("", "any") or (placement == "interface") == interface


def _listed(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,) if value else ()
    return tuple(map(str, value)) if isinstance(value, Sequence) else ()
