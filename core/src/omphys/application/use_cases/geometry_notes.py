"""Texts about a geometry that was built but may not be the one meant, for a run and the CLI."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def cut_warning(report: Mapping[str, Any]) -> str | None:
    """Return the warning of shapes that a difference takes away and that remove nothing.

    Parameters
    ----------
    report : mapping
        The report of the geometry (``MeshedGeometry.report``); ``cuts_nothing`` has the
        shapes, by region.
    """
    idle: Mapping[str, Any] = report.get("cuts_nothing", {})
    if not idle:
        return None
    listed = "; ".join(f"{', '.join(shapes)} (region {name})" for name, shapes in idle.items())
    return (
        f"shapes taken away in a difference that remove nothing: {listed}; they lie outside what "
        "they should cut: check their places and units"
    )
