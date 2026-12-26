"""``PhysicsCatalog`` adapter: physics interfaces published as entry points (ADR 0012)."""

from __future__ import annotations

from importlib.metadata import EntryPoints

from omphys.domain.physics import ConfigurablePhysics, PhysicsInterface, PropertyLaw
from omphys.domain.shared import UnknownEntityError
from omphys.infrastructure.plugins.installed import entry_points
from omphys.infrastructure.plugins.law_catalog import property_law

PHYSICS_ENTRY_POINT_GROUP = "omphys.physics"
"""Entry-point group where modules publish their :class:`PhysicsInterface` objects.

A physics configured by the model publishes a :class:`ConfigurablePhysics` there
instead (ADR 0026).
"""


class EntryPointPhysicsCatalog:
    """Find physics interfaces in the ``omphys.physics`` entry-point group.

    Interfaces are loaded on first use. An entry point that fails to load,
    does not point to a ``PhysicsInterface`` (or a ``ConfigurablePhysics``) or
    whose name differs from the
    interface's name is reported when that physics is requested.

    Parameters
    ----------
    group : str, optional
        Entry-point group to read (tests use a different one).
    """

    def __init__(self, group: str = PHYSICS_ENTRY_POINT_GROUP) -> None:
        """Store the entry-point group."""
        self._group = group
        self._found: EntryPoints | None = None

    def _entry_points(self) -> EntryPoints:
        """Entry points of the group, read once: each search opens every installed package."""
        if self._found is None:
            self._found = entry_points(group=self._group)
        return self._found

    def names(self) -> tuple[str, ...]:
        """Return the names of the published physics, sorted."""
        return tuple(sorted({ep.name for ep in self._entry_points()}))

    def get(self, name: str) -> PhysicsInterface | ConfigurablePhysics:
        """Load a physics interface, or a physics configured by the model, by name.

        Raises
        ------
        UnknownEntityError
            If no entry point has this name, or it is broken.
        """
        matches = [ep for ep in self._entry_points() if ep.name == name]
        if not matches:
            available = ", ".join(self.names()) or "(none installed)"
            msg = f"unknown physics type {name!r}; installed: {available}"
            raise UnknownEntityError(msg)
        entry_point = matches[0]
        try:
            loaded = entry_point.load()
        except Exception as error:
            msg = f"physics {name!r} failed to load from {entry_point.value}: {error}"
            raise UnknownEntityError(msg) from error
        if not isinstance(loaded, PhysicsInterface | ConfigurablePhysics):
            msg = f"entry point {name!r} does not point to a PhysicsInterface"
            raise UnknownEntityError(msg)
        if str(loaded.name) != name:
            msg = f"entry point {name!r} points to physics {loaded.name}; the names must match"
            raise UnknownEntityError(msg)
        return loaded

    def property_law(self, name: str) -> PropertyLaw:
        """Load a law of a material property by name (ADR 0068).

        Raises
        ------
        UnknownEntityError
            If no entry point has this name, or it is broken.
        """
        return property_law(name)
