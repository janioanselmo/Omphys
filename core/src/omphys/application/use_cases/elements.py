"""Line on the finite elements of each physics, for ``omphys run`` and the run report.

The engine records them under ``engine.elements`` of ``manifest.json``, read from the spaces it
solved in: the family is the choice of the formulation of the physics, not of the model.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

LAGRANGE = "Lagrange"


def _name(group: Mapping[str, Any]) -> str:
    """``Lagrange P2 elements``, or ``Nédélec (first kind) elements of degree 2``."""
    if group["family"] == LAGRANGE:
        return f"{LAGRANGE} P{group['degree']} elements"
    return f"{group['family']} elements of degree {group['degree']}"


def _of(group: Mapping[str, Any]) -> str:
    """Return the fields of a group."""
    return ", ".join(group["fields"]) or "auxiliary unknown"


def element_lines(entries: Iterable[Mapping[str, Any]]) -> list[str]:
    """Return one line per physics of ``engine.elements``, without those in plain P1.

    ``heat: Lagrange P2 elements``; with several elements, the fields of each one:
    ``flow: Lagrange P2 elements (velocity), Lagrange P1 elements (pressure)``.
    """
    lines = []
    for entry in entries:
        groups = entry["elements"]
        if all(g["family"] == LAGRANGE and g["degree"] == 1 for g in groups):
            continue  # P1 goes without saying
        several = len(groups) > 1
        parts = [f"{_name(g)} ({_of(g)})" if several else _name(g) for g in groups]
        lines.append(f"{entry['physics']}: {', '.join(parts)}")
    return lines
