"""The symbols of the conditions of a model: which one each has, and how each is drawn.

A module says the symbol of a condition (``x-omphys-symbol``), by what it does and not by its
name; one that says none gets that of its kind (``x-omphys-kind``). Each is a few polygons in a
square from -1 to 1, y upwards, so that the 3D view and the legend draw the same thing.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

Points = tuple[tuple[float, float], ...]

GENERAL = "condition"
"""The symbol of a condition of which nothing is known."""

ARROWS = frozenset({"force", "pressure", "velocity"})
"""Those drawn as arrows. Where the direction is not known, :data:`NO_WAY` has the symbol."""

NO_WAY: Mapping[str, str] = {name: f"{name}_no_way" for name in sorted(ARROWS)}
"""The symbols of the same with no direction: the letters F, p and v, which mislead nobody."""

_BY_KIND = {
    "dirichlet": "value",
    "neumann": "flux",
    "robin": "exchange",
    "contact": "contact",
}


def _bar(x: float, y: float, width: float, height: float) -> Points:
    """Return a rectangle by its middle."""
    a, b = width / 2, height / 2
    return ((x - a, y - b), (x + a, y - b), (x + a, y + b), (x - a, y + b))


def _dot(x: float, y: float, radius: float, sides: int = 20) -> Points:
    turns = [2 * math.pi * i / sides for i in range(sides)]
    return tuple((x + radius * math.cos(t), y + radius * math.sin(t)) for t in turns)


def _arrow(x: float, y: float, way: tuple[float, float], length: float, thick: float) -> Points:
    """Return an arrow by its tip and the way it points, a unit vector."""
    (a, b), head = way, 2.6 * thick
    outline = (
        *((0.0, 0.0), (-head, head * 0.8), (-head, thick / 2), (-length, thick / 2)),
        *((-length, -thick / 2), (-head, -thick / 2), (-head, -head * 0.8)),
    )
    return tuple((x + u * a - v * b, y + u * b + v * a) for u, v in outline)


def _bowl(x: float, y: float, radius: float, thick: float) -> Points:
    """Return a ring open on the left, where the stroke of a letter closes it."""
    turns = [math.radians(angle) for angle in range(-160, 161, 20)]
    outer = [(x + radius * math.cos(t), y + radius * math.sin(t)) for t in turns]
    inner = radius - thick
    return (*outer, *((x + inner * math.cos(t), y + inner * math.sin(t)) for t in turns[::-1]))


def _hatch(y: float) -> tuple[Points, ...]:
    """Return the strokes of what does not move, under a line."""
    return tuple(((x, y), (x + 0.16, y), (x - 0.1, y - 0.3), (x - 0.26, y - 0.3)) for x in _HATCH)


_HATCH = (-0.46, -0.08, 0.3, 0.62)
_DOWN = (0.0, -1.0)

SYMBOLS: Mapping[str, tuple[Points, ...]] = {
    "fixed": (((0, 0.75), (-0.6, -0.2), (0.6, -0.2)), _bar(0, -0.29, 1.5, 0.14), *_hatch(-0.38)),
    "guided": (
        ((0, 0.75), (-0.55, -0.1), (0.55, -0.1)),
        _dot(-0.36, -0.32, 0.19),
        _dot(0.36, -0.32, 0.19),
        _bar(0, -0.62, 1.5, 0.14),
    ),
    "wall": (_bar(0, 0.2, 1.5, 0.22), *_hatch(0.07)),
    "force": (_arrow(0, -0.75, _DOWN, 1.5, 0.3),),
    "pressure": (
        *(_arrow(x, -0.4, _DOWN, 1.05, 0.15) for x in (-0.5, 0.0, 0.5)),
        _bar(0, -0.55, 1.4, 0.15),
    ),
    "velocity": tuple(
        ((x, 0.6), (x + 0.3, 0.6), (x + 0.8, 0), (x + 0.3, -0.6), (x, -0.6), (x + 0.5, 0))
        for x in (-0.75, -0.05)
    ),
    "force_no_way": (
        _bar(-0.35, 0, 0.3, 1.6),
        _bar(0.1, 0.67, 1.0, 0.26),
        _bar(0, 0.05, 0.8, 0.26),
    ),
    "pressure_no_way": (_bar(-0.4, -0.15, 0.27, 1.6), _bowl(0.05, 0.2, 0.52, 0.25)),
    "velocity_no_way": (
        (
            *((-0.65, 0.65), (-0.32, 0.65), (0, -0.25), (0.32, 0.65), (0.65, 0.65)),
            *((0.16, -0.65), (-0.16, -0.65)),
        ),
    ),
    "temperature": (
        _bar(-0.1, 0.25, 0.3, 1.0),
        _dot(-0.1, -0.45, 0.34),
        *(_bar(0.36, y, 0.3, 0.12) for y in (0.62, 0.3, -0.02)),
    ),
    "heat": (
        (
            *((0.05, 0.85), (0.2, 0.4), (0.5, 0.1), (0.55, -0.3), (0.35, -0.65), (0, -0.78)),
            *((-0.35, -0.65), (-0.55, -0.3), (-0.45, 0.1), (-0.25, 0.32), (-0.15, 0.05)),
            (0, 0.3),
        ),
    ),
    "voltage": (
        ((0.25, 0.85), (-0.5, -0.12), (-0.05, -0.12), (-0.25, -0.85), (0.5, 0.15), (0.05, 0.15)),
    ),
    "ground": (
        _bar(0, 0.42, 0.16, 0.75),
        _bar(0, 0.0, 1.4, 0.16),
        _bar(0, -0.32, 0.9, 0.16),
        _bar(0, -0.64, 0.4, 0.16),
    ),
    "concentration": (_dot(0, 0.4, 0.27), _dot(-0.4, -0.28, 0.27), _dot(0.4, -0.28, 0.27)),
    "value": (_bar(0, 0.25, 1.1, 0.24), _bar(0, -0.25, 1.1, 0.24)),
    "flux": (  # through a face, either way
        _bar(0, 0.58, 0.16, 0.6),
        _bar(0, -0.58, 0.16, 0.6),
        _arrow(0.85, 0, (1, 0), 0.9, 0.2),
        _arrow(-0.85, 0, (-1, 0), 0.9, 0.2),
    ),
    "exchange": (_arrow(0.75, 0.32, (1, 0), 1.5, 0.2), _arrow(-0.75, -0.32, (-1, 0), 1.5, 0.2)),
    "contact": (
        _bar(-0.42, 0, 0.3, 1.4),
        _bar(0.42, 0, 0.3, 1.4),
        *(_bar(0, y, 0.24, 0.16) for y in (0.45, 0.0, -0.45)),
    ),
    GENERAL: (_dot(0, 0, 0.45),),
}
"""The polygons of each symbol. ``pressure`` and ``force`` point down, ``velocity`` right."""

_FAMILIES = {
    "fixed": "held",
    "guided": "held",
    "wall": "held",
    "force": "load",
    "pressure": "load",
    "velocity": "flow",
    "temperature": "heat",
    "heat": "heat",
    "voltage": "electric",
    "ground": "electric",
}
OTHER = "other"


def family(symbol: str) -> str:
    """Return the family of a symbol, by which it is coloured.

    Examples
    --------
    >>> family("guided"), family("exchange")
    ('held', 'other')
    """
    return _FAMILIES.get(symbol.removesuffix("_no_way"), OTHER)


def symbol_of(schema: Mapping[str, Any]) -> str:
    """Return the symbol of a condition from its schema.

    Examples
    --------
    >>> symbol_of({"x-omphys-symbol": "force"}), symbol_of({"x-omphys-kind": "robin"})
    ('force', 'exchange')
    >>> symbol_of({"x-omphys-symbol": "from a newer module"}), symbol_of({})
    ('condition', 'condition')
    """
    declared = str(schema.get("x-omphys-symbol", ""))
    kind = _BY_KIND.get(str(schema.get("x-omphys-kind", "")), GENERAL)
    return declared if declared in SYMBOLS else kind
