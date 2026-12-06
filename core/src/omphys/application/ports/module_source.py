"""Port for discovering installed modules."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from omphys.domain.modules.manifest import ModuleManifest


@dataclass(frozen=True, slots=True)
class DiscoveredModule:
    """A module found by a :class:`ModuleSource`.

    Parameters
    ----------
    origin : str
        Where the module came from, e.g. the entry point
        ``"heat = omphys_heat.manifest:MANIFEST"``.
    manifest : ModuleManifest or None
        The loaded manifest, or ``None`` if it could not be loaded.
    problems : tuple of str
        Loading or compatibility problems found by the source.
    """

    origin: str
    manifest: ModuleManifest | None
    problems: tuple[str, ...] = ()


class ModuleSource(Protocol):
    """Something that can find the modules available to this installation."""

    def discover(self) -> list[DiscoveredModule]:
        """Return every module found, including the ones that failed to load."""
        ...
