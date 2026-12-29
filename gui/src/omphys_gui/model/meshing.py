"""The mesh as the window shows it: the level chosen, how many cells and how good (ADR 0075).

No Qt. The mesh itself is made by :mod:`omphys_gui.model.preview_job` in a process of its own.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.geometry import source_kind

LEVELS = ("coarse", "normal", "fine", "very_fine")
BY_HAND = "by_hand"
"""The choice of who writes the sizes: ``mesh.max_size`` and the others of the form."""

MANY_CELLS = 1_000_000
"""Above about this many cells the window asks before it meshes or runs."""

GOOD, POOR = 0.3, 0.1
"""Worst cell (SICN, 1 is ideal) from which a mesh is good, and under which it is poor."""

_SIZES = ("max_size", "min_size")


@dataclass(frozen=True, slots=True)
class MeshFacts:
    """What the mesh of a model came to, or what is known before it is made.

    Parameters
    ----------
    cells : int, optional
        Cells of the mesh made; ``None`` before.
    estimated : int, optional
        About how many cells the sizes given by hand ask for.
    worst : float, optional
        Quality of the worst cell (SICN, 1 is ideal); ``None`` in 1D.
    poor_cells : int, optional
        How many cells are nearly flat.
    limited : bool, optional
        Whether the level left the small details coarser than it would.
    largest, smallest : float, optional
        Sizes that the level chose, in m.
    """

    cells: int | None = None
    estimated: int | None = None
    worst: float | None = None
    poor_cells: int = 0
    limited: bool = False
    largest: float | None = None
    smallest: float | None = None

    @classmethod
    def read(cls, report: Mapping[str, Any]) -> MeshFacts:
        """Read the report of a preview, with or without the full mesh."""
        mesh, level = report.get("mesh") or {}, report.get("level") or {}
        quality, estimate = mesh.get("quality") or {}, report.get("estimated_cells")
        return cls(
            cells=mesh.get("cells"),
            estimated=None if estimate is None else _about(estimate),
            worst=(quality.get("sicn") or {}).get("min"),
            poor_cells=int(quality.get("below_threshold", 0)),
            limited="limited" in level,
            largest=level.get("size_m"),
            smallest=level.get("smallest_size_m"),
        )

    @property
    def many(self) -> bool:
        """Whether there are so many cells that the computer may not take them."""
        return (self.estimated or 0) > MANY_CELLS


@dataclass(frozen=True, slots=True)
class MeshChoice:
    """What the model says of its cells, for the bar of the mesh step."""

    chosen: str = BY_HAND
    """One of :data:`LEVELS` or :data:`BY_HAND`; empty for a level that does not exist."""
    from_file: bool = False
    """Whether the mesh comes ready from a file, and nothing is to choose."""
    stiff_solid: bool = False
    """Whether a level meshes a solid of degree 1, too stiff where it bends (ADR 0075)."""


def _about(cells: int) -> int:
    """Return an estimate with the two digits that it is good for.

    Examples
    --------
    >>> _about(78_586_283_306), _about(4_321), _about(7)
    (79000000000, 4300, 7)
    """
    return round(cells, 2 - len(str(cells))) if cells > 99 else cells


def choice(document: ModelDocument) -> MeshChoice:
    """Read the choice of a model."""
    level = document.value(("mesh", "level"))
    if source_kind(document.value(("geometry", "source"))) == "mesh":
        return MeshChoice("", from_file=True)
    if level is None:
        return MeshChoice()
    return MeshChoice(level if level in LEVELS else "", stiff_solid=_stiff_solid(document))


def _stiff_solid(document: ModelDocument) -> bool:
    """Whether a solid has elements of degree 1, the degree of one that gives none."""
    physics = document.value(("physics",))
    return any(
        str(setup.get("type", "")).startswith("solid_mechanics")
        and document.value(("physics", str(name), "discretization", "degree")) in (None, 1)
        for name, setup in (physics.items() if isinstance(physics, Mapping) else ())
        if isinstance(setup, Mapping)
    )


def choose(document: ModelDocument, chosen: str, size: str | None = None) -> None:
    r"""Write a level in the model, or sizes by hand in its place.

    Parameters
    ----------
    document : ModelDocument
        The model; its other mesh settings stay.
    chosen : str
        One of :data:`LEVELS` or :data:`BY_HAND`.
    size : str, optional
        The ``max_size`` to begin with, by hand.

    Examples
    --------
    >>> model = ModelDocument("mesh:\n  max_size: 2 mm  # by hand\n  optimize: true\n")
    >>> choose(model, "fine")
    >>> model.value(("mesh",)) == {"level": "fine", "optimize": True}
    True
    >>> choose(model, BY_HAND, "1 mm")
    >>> model.value(("mesh",)) == {"max_size": "1 mm", "optimize": True}
    True
    """
    mesh = document.value(("mesh",))
    present = mesh if isinstance(mesh, Mapping) else {}
    if chosen in LEVELS:
        for key in _SIZES:
            if key in present:
                document.remove(("mesh", key))
        document.set_value(("mesh", "level"), chosen)
        return
    if "level" in present:
        document.remove(("mesh", "level"))
    if size is not None and "max_size" not in present:
        document.set_value(("mesh", "max_size"), size)


def first_size(points: Sequence[Sequence[float]], largest: float | None = None) -> str | None:
    """Return a round size to begin with by hand: that of the level, or a 30th of the body.

    Examples
    --------
    >>> first_size([(0, 0, 0), (0.1, 0.05, 0)])
    '5 mm'
    >>> first_size([], 3.7e-5)
    '50 um'
    """
    size = largest
    if size is None:
        if not points:
            return None
        ends = [(min(axis), max(axis)) for axis in zip(*points, strict=True)]
        size = math.dist([a for a, _ in ends], [b for _, b in ends]) / 30
    if not size > 0 or not math.isfinite(size):
        return None
    unit, scale = next(
        ((u, s) for u, s in (("m", 1.0), ("mm", 1e-3), ("um", 1e-6)) if size >= s), ("nm", 1e-9)
    )
    number = size / scale
    power = 10.0 ** math.floor(math.log10(number))
    round_one = min((1, 2, 5, 10), key=lambda k: abs(math.log(k * power / number)))
    return f"{round_one * power:g} {unit}"
