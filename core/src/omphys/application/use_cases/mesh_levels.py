"""Texts about the cells a model asks for (``mesh.level``, ADR 0075), for a run and the CLI."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

MANY_CELLS = 1_000_000
"""Above about this many cells a run warns before it meshes; the window asks (ADR 0075)."""


def many_cells_warning(cells: int, *, level: bool) -> str | None:
    """Return the warning of sizes that ask for very many cells; ``None`` up to MANY_CELLS.

    Parameters
    ----------
    cells : int
        The estimate, before the mesh is made; it is good for two digits, which are said.
    level : bool
        Whether the model has ``mesh.level``, so that only the refinements can ask for so many.
    """
    about = round(cells, 2 - len(str(cells)))
    if about <= MANY_CELLS:
        return None
    asked = (
        f"the sizes of the mesh ask for about {about:,} cells, which may take very long, or more "
        "memory than the computer has"
    )
    if level:
        return f"{asked}; check the sizes of mesh.refinements and their units"
    return (
        f"{asked}; check mesh.max_size and mesh.refinements, and their units, or use mesh.level, "
        "which keeps to a limit"
    )


def level_summary(report: Mapping[str, Any]) -> str | None:
    """One line with the sizes the level became; ``None`` for a mesh without a level.

    Parameters
    ----------
    report : mapping
        The report of the geometry (``MeshedGeometry.report``).
    """
    level = report.get("level")
    if level is None:
        return None
    return (
        f"mesh level {level['name']}: cells from {level['smallest_size_m']:.3g} m at the details "
        f"to {level['size_m']:.3g} m"
    )


def level_warning(report: Mapping[str, Any]) -> str | None:
    """Return the warning of details meshed coarser than the level asks; ``None`` without any."""
    level = report.get("level", {})
    limited = level.get("limited")
    if limited is None:
        return None
    return (
        f"mesh level {level['name']}: the thin, curved or small parts ask for cells of "
        f"{limited['wanted_size_m']:.3g} m, about {limited['wanted_cells']:,} in all; the level "
        f"stops near {limited['max_cells']:,}, so they got {level['smallest_size_m']:.3g} m and "
        "may be poorly resolved: use mesh.refinements where it matters, or a finer level"
    )
