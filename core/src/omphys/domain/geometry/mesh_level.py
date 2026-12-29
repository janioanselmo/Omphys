"""Automatic mesh levels: how fine a mesh is, without a size written by hand (ADR 0075)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True, slots=True)
class LevelRule:
    """What a level asks for in one dimension; the mesher turns it into sizes.

    Every number is a count, so the same level serves a cell of a few micrometres and a
    building.

    Parameters
    ----------
    along : int
        Cells along the diagonal of the box around the body: the largest size.
    across : int
        Cells across a thin part: a wall, a layer, a narrow face.
    around : int
        Cells around a full circle of a curved side (a hole, a fillet).
    on_edge : int
        Cells on a short edge.
    growth : float
        Most growth of the size per unit of length away from a detail.
    max_cells : int
        Most cells, estimated before meshing, that the details may ask for; above it they
        are meshed coarser, and the report says so. Not used in 1D.
    """

    along: int
    across: int
    around: int
    on_edge: int
    growth: float
    max_cells: int


class MeshLevel(Enum):
    """How fine an automatic mesh is.

    A level is a starting point, not a promise of accuracy: it sees the shape of the
    body, not its physics (a boundary layer, a corner where the field is singular).
    """

    COARSE = "coarse"
    NORMAL = "normal"
    FINE = "fine"
    VERY_FINE = "very_fine"

    def rule(self, dimension: int) -> LevelRule:
        """Return the counts of this level for a body of ``dimension`` 1, 2 or 3."""
        return _RULES[dimension][self]


_RULES: Mapping[int, Mapping[MeshLevel, LevelRule]] = {
    1: {
        MeshLevel.COARSE: LevelRule(20, 5, 0, 1, 1.0, 100_000),
        MeshLevel.NORMAL: LevelRule(50, 10, 0, 1, 1.0, 100_000),
        MeshLevel.FINE: LevelRule(100, 20, 0, 1, 1.0, 100_000),
        MeshLevel.VERY_FINE: LevelRule(200, 40, 0, 1, 1.0, 100_000),
    },
    2: {
        MeshLevel.COARSE: LevelRule(15, 2, 12, 1, 0.5, 20_000),
        MeshLevel.NORMAL: LevelRule(30, 4, 24, 1, 0.3, 50_000),
        MeshLevel.FINE: LevelRule(60, 6, 48, 2, 0.25, 150_000),
        MeshLevel.VERY_FINE: LevelRule(120, 10, 96, 4, 0.2, 400_000),
    },
    3: {
        MeshLevel.COARSE: LevelRule(10, 1, 8, 1, 0.6, 30_000),
        MeshLevel.NORMAL: LevelRule(18, 2, 14, 1, 0.45, 100_000),
        MeshLevel.FINE: LevelRule(30, 3, 22, 2, 0.35, 300_000),
        MeshLevel.VERY_FINE: LevelRule(48, 4, 32, 3, 0.3, 800_000),
    },
}
