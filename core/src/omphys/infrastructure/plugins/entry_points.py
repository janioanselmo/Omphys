"""``ModuleSource`` adapter based on ``importlib.metadata`` entry points."""

from __future__ import annotations

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

from omphys.application.ports.module_source import DiscoveredModule
from omphys.domain.modules.manifest import ModuleManifest
from omphys.infrastructure.plugins.installed import entry_points

ENTRY_POINT_GROUP = "omphys.modules"
"""Entry-point group where modules publish their :class:`ModuleManifest`."""


class EntryPointModuleSource:
    """Find modules published in the ``omphys.modules`` entry-point group.

    A module declares, in its ``pyproject.toml``::

        [project.entry-points."omphys.modules"]
        heat = "omphys_heat.manifest:MANIFEST"

    Parameters
    ----------
    core_version : str
        Version of the installed core, checked against each manifest's
        ``core_compatibility``.
    group : str, optional
        Entry-point group to read (tests use a different one).
    """

    def __init__(self, core_version: str, group: str = ENTRY_POINT_GROUP) -> None:
        """Store the core version and the entry-point group."""
        self._core_version = core_version
        self._group = group

    def discover(self) -> list[DiscoveredModule]:
        """Load every entry point of the group, sorted by entry-point name."""
        found: list[DiscoveredModule] = []
        for entry_point in sorted(entry_points(group=self._group), key=lambda ep: ep.name):
            origin = f"{entry_point.name} = {entry_point.value}"
            try:
                loaded = entry_point.load()
            except Exception as error:  # noqa: BLE001 - any import error must be reported, not raised
                found.append(DiscoveredModule(origin, None, (f"failed to load: {error}",)))
                continue
            if not isinstance(loaded, ModuleManifest):
                problem = (
                    f"entry point does not point to a ModuleManifest (got {type(loaded).__name__})"
                )
                found.append(DiscoveredModule(origin, None, (problem,)))
                continue
            found.append(
                DiscoveredModule(origin, loaded, tuple(self._compatibility_problems(loaded)))
            )
        return found

    def _compatibility_problems(self, manifest: ModuleManifest) -> list[str]:
        """Check the manifest's ``core_compatibility`` against the installed core."""
        try:
            specifier = SpecifierSet(manifest.core_compatibility)
        except InvalidSpecifier:
            return [f"invalid core_compatibility {manifest.core_compatibility!r}"]
        try:
            core = Version(self._core_version)
        except InvalidVersion:
            return [f"cannot check compatibility: invalid core version {self._core_version!r}"]
        if not specifier.contains(core, prereleases=True):
            return [f"requires core {specifier}, but core {core} is installed"]
        return []
