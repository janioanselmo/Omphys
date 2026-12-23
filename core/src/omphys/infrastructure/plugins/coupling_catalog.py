"""``CouplingCatalog`` adapter: coupling interfaces published as entry points (ADR 0018)."""

from __future__ import annotations

from importlib.metadata import EntryPoints

from omphys.domain.coupling import CouplingInterface
from omphys.domain.shared import UnknownEntityError
from omphys.infrastructure.plugins.installed import entry_points

COUPLING_ENTRY_POINT_GROUP = "omphys.couplings"
"""Entry-point group where coupling modules publish their :class:`CouplingInterface` objects."""


class EntryPointCouplingCatalog:
    """Find coupling interfaces in the ``omphys.couplings`` entry-point group.

    Interfaces are loaded on first use. An entry point that fails to load,
    does not point to a ``CouplingInterface`` or whose name differs from the
    interface's name is reported when that coupling is requested.

    Parameters
    ----------
    group : str, optional
        Entry-point group to read (tests use a different one).
    """

    def __init__(self, group: str = COUPLING_ENTRY_POINT_GROUP) -> None:
        """Store the entry-point group."""
        self._group = group
        self._found: EntryPoints | None = None

    def _entry_points(self) -> EntryPoints:
        """Entry points of the group, read once: each search opens every installed package."""
        if self._found is None:
            self._found = entry_points(group=self._group)
        return self._found

    def names(self) -> tuple[str, ...]:
        """Return the names of the published couplings, sorted."""
        return tuple(sorted({ep.name for ep in self._entry_points()}))

    def get(self, name: str) -> CouplingInterface:
        """Load a coupling interface by name.

        Raises
        ------
        UnknownEntityError
            If no entry point has this name, or it is broken.
        """
        matches = [ep for ep in self._entry_points() if ep.name == name]
        if not matches:
            available = ", ".join(self.names()) or "(none installed)"
            msg = f"unknown coupling type {name!r}; installed: {available}"
            raise UnknownEntityError(msg)
        entry_point = matches[0]
        try:
            loaded = entry_point.load()
        except Exception as error:
            msg = f"coupling {name!r} failed to load from {entry_point.value}: {error}"
            raise UnknownEntityError(msg) from error
        if not isinstance(loaded, CouplingInterface):
            msg = f"entry point {name!r} does not point to a CouplingInterface"
            raise UnknownEntityError(msg)
        if str(loaded.name) != name:
            msg = f"entry point {name!r} points to coupling {loaded.name}; the names must match"
            raise UnknownEntityError(msg)
        return loaded
