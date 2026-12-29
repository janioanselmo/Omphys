"""Texts about an automatic mesh level (``mesh.level``, ADR 0075), for a run and the CLI."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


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
