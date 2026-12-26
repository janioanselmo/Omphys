"""Laws of material properties published as entry points (ADR 0068)."""

from __future__ import annotations

from omphys.domain.physics import PropertyLaw
from omphys.domain.shared import UnknownEntityError, did_you_mean
from omphys.infrastructure.plugins.installed import entry_points

PROPERTY_LAW_ENTRY_POINT_GROUP = "omphys.property_models"
"""Entry-point group where modules publish their :class:`PropertyLaw` objects."""


def property_law(name: str, group: str = PROPERTY_LAW_ENTRY_POINT_GROUP) -> PropertyLaw:
    """Load a law by name.

    Raises
    ------
    UnknownEntityError
        If no entry point has this name, or it is broken.
    """
    found = {ep.name: ep for ep in entry_points(group=group)}
    if name not in found:
        available = ", ".join(sorted(found)) or "(none installed)"
        hint = did_you_mean(name, sorted(found))
        msg = f"unknown property model {name!r}; installed: {available}"
        raise UnknownEntityError(f"{msg}; {hint}" if hint else msg)
    try:
        loaded = found[name].load()
    except Exception as error:
        msg = f"property model {name!r} failed to load from {found[name].value}: {error}"
        raise UnknownEntityError(msg) from error
    if not isinstance(loaded, PropertyLaw) or str(loaded.name) != name:
        msg = f"entry point {name!r} does not point to a PropertyLaw of that name"
        raise UnknownEntityError(msg)
    return loaded
