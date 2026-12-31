"""The transformations of a shape: rotate, mirror, move and repeat (ADR 0066, stage 2).

They are fields of a shape in ``geometry.source.shapes``, each optional, applied in this order
whatever the order they are written in. The form turns one on with a starting value and off by
taking its key out; these are the starting values and the edits of ``repeat``, which is one map
(copies along a line or around an axis) or a list of them (a grid).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from omphys_gui.model.document import KeyPath, ModelDocument
from omphys_gui.model.geometry import flow
from omphys_gui.model.language import later
from omphys_gui.model.units import convert, split_quantity

SWITCHED = ("rotate", "mirror", "repeat")
"""The transformations with fields of their own, turned on and off (``move`` is one line)."""

LINE = later("along a line")
AROUND = later("around an axis")
WAYS = (LINE, AROUND)
"""How the copies of one ``repeat`` are placed."""

WAY = "way"
DIRECTIONS = "directions"
"""Fields of the form of a ``repeat`` that are no key of the model: what they say is its shape."""

_OWN = {LINE: ("step",), AROUND: ("angle", "axis", "center")}
"""The keys of a ``repeat`` that only one way takes."""


def dimension(space: Any) -> int:
    """Return how many lengths a point has in a model's ``geometry.space`` (3 when unset)."""
    return {"1": 1, "2": 2}.get(str(space or "")[:1], 3)


def axes(space: Any) -> tuple[str, ...]:
    """Return the names of the coordinates of a model's ``geometry.space`` (3D when unset)."""
    if space == "2d_axisymmetric":
        return ("r", "z")
    return ("x", "y", "z")[: dimension(space)]


def repeats(value: Any) -> tuple[Mapping[str, Any], ...] | None:
    """Read a ``repeat`` as its maps, one or a list; ``None`` when it is something else."""
    items = [value] if isinstance(value, Mapping) else value
    if not isinstance(items, list) or not items:
        return None
    return tuple(items) if all(isinstance(item, Mapping) for item in items) else None


def way_of(repeat: Mapping[str, Any]) -> str:
    """Say how the copies of a ``repeat`` are placed (:data:`WAYS`)."""
    return AROUND if "step" not in repeat and any(k in repeat for k in _OWN[AROUND]) else LINE


def applies(key: str, way: str, space: Any) -> bool:
    """Whether a field of a transformation has a use in this space and way of repeating."""
    if key == "axis" and dimension(space) < 3:
        return False
    return not any(key in own for other, own in _OWN.items() if other != way)


def starting(key: str, space: Any) -> Any:
    """Return what a transformation starts with when it is turned on.

    A rotation starts with no turn, so nothing moves until it has an angle; a mirror at the
    origin, and a repeat with two copies, have to change something.
    """
    if key == "rotate":
        return flow({"angle": "0 deg"})
    if key == "mirror":  # in 2d_axisymmetric x is the radius: it cannot be reversed
        return flow({"normal": "y" if _axisymmetric(space) else "x"})
    return flow(_line(0, space))


def change_way(document: ModelDocument, path: KeyPath, way: str) -> None:
    """Place the copies of the ``repeat`` at ``path`` along a line or around an axis."""
    repeat = document.value(path)
    if way == way_of(repeat):
        return
    for other, own in _OWN.items():
        if other != way:
            for key in [key for key in own if key in repeat]:
                document.remove((*path, key))
    if way == LINE:
        place = path[-1] if isinstance(path[-1], int) else 0
        document.set_value((*path, "step"), flow(_line(place, document_space(document))["step"]))
        return
    count = repeat.get("count")
    copies = max(count, 2) if isinstance(count, int) else 12  # a parameter: any small angle
    document.set_value((*path, "angle"), f"{360 / copies:.6g} deg")


def change_directions(document: ModelDocument, path: KeyPath, number: int) -> None:
    """Repeat a shape in this many directions: one, or a list that makes a grid."""
    value = document.value(path)
    current = repeats(value) or ()
    if not current or number == len(current):
        return
    space = document_space(document)
    new = [_line(place, space) for place in range(len(current), number)]
    if isinstance(value, Mapping):
        document.set_value(path, flow([value, *new]))
        return
    if number == 1:
        document.set_value(path, current[0])
        return
    for item in new:
        document.set_value((*path, len(document.value(path))), flow(item))
    for place in reversed(range(number, len(current))):
        document.remove((*path, place))


def document_space(document: ModelDocument) -> Any:
    """Return the model's ``geometry.space``."""
    return document.value(("geometry", "space"))


def length_unit(value: Any) -> str:
    """Return the unit of the first length written in a shape; ``cm`` when it has none.

    Examples
    --------
    >>> length_unit({"primitive": "box", "size": ["$L", "20 mm", "1 cm"]}), length_unit({})
    ('mm', 'cm')
    """
    pending = [value]
    while pending:
        item = pending.pop(0)
        if isinstance(item, Mapping):
            pending = [*item.values(), *pending]
        elif isinstance(item, list | tuple):
            pending = [*item, *pending]
        elif (split := split_quantity(item)) and split.unit and convert("1", split.unit, "m"):
            return split.unit
    return "cm"


def _axisymmetric(space: Any) -> bool:
    return str(space or "").endswith("axisymmetric")


def _line(place: int, space: Any) -> dict[str, Any]:
    """Return two copies along the axis of a direction; the first is z in 2d_axisymmetric."""
    count = dimension(space)
    axis = (place + 1 if _axisymmetric(space) else place) % count
    return {"count": 2, "step": ["10 cm" if i == axis else "0 cm" for i in range(count)]}
