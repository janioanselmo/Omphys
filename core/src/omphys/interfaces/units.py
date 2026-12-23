"""The units of model files, for programs that convert values themselves, such as the GUI."""

from __future__ import annotations

from typing import TYPE_CHECKING

from omphys.infrastructure.io.unit_cache import cached_registry

if TYPE_CHECKING:
    import pint


def unit_registry() -> pint.UnitRegistry:  # type: ignore[type-arg,unused-ignore]  # generic in pint 0.25
    """Return a new pint registry with the units a model file may use.

    It is read from the same cache on disk as Omphys's own, which takes a small part of the
    time ``pint.UnitRegistry()`` needs. Importing this module does not import the rest of
    Omphys. Registries do not mix: keep one and use it for every value.

    Returns
    -------
    pint.UnitRegistry
        The registry, independent of the one Omphys uses.
    """
    return cached_registry()
