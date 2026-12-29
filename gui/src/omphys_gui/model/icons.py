"""Which drawing stands for what: the names of the files in ``icons/actions``, without Qt.

The interface knows no physics: the area of science that a module declares chooses the drawing of
its physics, and an area that is not here gets the general one.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from omphys_gui.model.document import KeyPath

GENERAL = "physics"
"""The drawing of a physics whose area has none of its own."""

VIEW_ICONS: Mapping[str, str] = {
    "line": "study",
    "picture": "results",
    "probes": "probe",
    "table": "table",
}
"""The drawing of each kind of view of the results: a curve, a picture, a probe, a table."""

AREA_ICONS: Mapping[str, str] = {
    "biology": "bio",
    "chemistry": "species",
    "electromagnetics": "electric",
    "fluid": "flow",
    "heat": "heat",
    "mathematics": "equation",
    "solid": "solid",
}

BLOCK_ICONS: Mapping[str, str] = {
    "boundary_conditions": "condition",
    "co_simulation": "coupling",
    "constraints": "condition",
    "couplings": "coupling",
    "events": "event",
    "geometry": "geometry",
    "global_variables": "equation",
    "library": "material",
    "materials": "material",
    "mesh": "mesh",
    "output": "results",
    "parameters": "equation",
    "physics": GENERAL,
    "probes": "probe",
    "sources": "source",
    "state_variables": "equation",
    "steps": "study",
    "studies": "study",
    "sweep": "sweep",
    "verification": "check",
    "views": "results",
}
"""The drawing of each section of the model, and of the lists inside an entry."""


def area_icon(area: str) -> str:
    """Return the drawing of the physics of an area of science.

    Examples
    --------
    >>> area_icon("heat"), area_icon("astronomy"), area_icon("")
    ('heat', 'physics', 'physics')
    """
    return AREA_ICONS.get(area, GENERAL)


def node_icon(data: Any, path: KeyPath, areas: Mapping[str, str]) -> str:
    """Return the drawing of what is at a key path of a model.

    Parameters
    ----------
    data : Any
        The model read as maps and lists.
    path : KeyPath
        Where the node is.
    areas : mapping of str to str
        The area of each type of physics (:meth:`~omphys_gui.model.nodes.Catalog.areas`).

    Examples
    --------
    >>> model = {"physics": {"wall": {"type": "heat_transfer", "sources": [{}]}}}
    >>> areas = {"heat_transfer": "heat"}
    >>> [node_icon(model, path, areas) for path in ((), ("mesh",), ("physics", "wall"))]
    ['model', 'mesh', 'heat']
    >>> node_icon(model, ("physics", "wall", "sources", 0), areas)
    'source'
    """
    if not path:
        return "model"
    if path[0] in ("physics", "views") and len(path) == 2:
        section = data.get(path[0]) if isinstance(data, Mapping) else None
        entry = section.get(path[1]) if isinstance(section, Mapping) else None
        kind = entry.get("type") if isinstance(entry, Mapping) else None
        if path[0] == "views":
            return VIEW_ICONS.get(str(kind), "results")
        return area_icon(areas.get(kind, "") if isinstance(kind, str) else "")
    block = path[2] if len(path) > 2 and path[0] in ("physics", "studies") else path[0]
    return BLOCK_ICONS.get(str(block), GENERAL)
