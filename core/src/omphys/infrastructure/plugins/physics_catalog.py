"""``PhysicsCatalog`` adapter: physics interfaces published as entry points (ADR 0012)."""

from __future__ import annotations

from importlib.metadata import entry_points

from omphys.domain.physics import ConfigurablePhysics, PhysicsInterface
from omphys.domain.shared import UnknownEntityError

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

    def names(self) -> tuple[str, ...]:
        """Return the names of the published physics, sorted."""
        return tuple(sorted({ep.name for ep in entry_points(group=self._group)}))

    def get(self, name: str) -> PhysicsInterface | ConfigurablePhysics:
        """Load a physics interface, or a physics configured by the model, by name.

        Raises
        ------
        UnknownEntityError
            If no entry point has this name, or it is broken.
        """
        matches = [ep for ep in entry_points(group=self._group) if ep.name == name]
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
