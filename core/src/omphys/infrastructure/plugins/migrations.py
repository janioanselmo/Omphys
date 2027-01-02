"""``ModuleSchemaSource`` adapter: the migrators that modules publish (ADR 0056 §5)."""

from __future__ import annotations

from collections.abc import Collection
from importlib.metadata import EntryPoint

from omphys.application.dto.migration import Migrator, ModuleSchema
from omphys.application.ports.module_source import ModuleSource
from omphys.infrastructure.plugins.coupling_catalog import (
    COSIMULATION_TYPE_ENTRY_POINT_GROUP,
    COUPLING_ENTRY_POINT_GROUP,
)
from omphys.infrastructure.plugins.installed import entry_points
from omphys.infrastructure.plugins.physics_catalog import PHYSICS_ENTRY_POINT_GROUP

MIGRATION_ENTRY_POINT_GROUP = "omphys.migrations"
"""Entry-point group where a module publishes its migrators, under its manifest name."""

_TYPE_GROUPS = (
    PHYSICS_ENTRY_POINT_GROUP,
    COUPLING_ENTRY_POINT_GROUP,
    COSIMULATION_TYPE_ENTRY_POINT_GROUP,
)


def installed_types() -> frozenset[str]:
    """Return the types of physics, couplings and co-simulation that the modules publish."""
    return frozenset(ep.name for group in _TYPE_GROUPS for ep in entry_points(group=group))


class EntryPointModuleSchemas:
    """Find migrators published in the ``omphys.migrations`` entry-point group.

    A module declares, in its ``pyproject.toml``::

        [project.entry-points."omphys.migrations"]
        heat = "omphys_heat.migrations:MIGRATORS"

    where ``MIGRATORS`` is a tuple of :class:`Migrator`, and its manifest has the
    ``schema_version`` they lead to.

    Parameters
    ----------
    modules : ModuleSource
        Finds the installed modules (their manifests).
    group : str, optional
        Entry-point group to read (tests use a different one).
    """

    def __init__(self, modules: ModuleSource, group: str = MIGRATION_ENTRY_POINT_GROUP) -> None:
        self._modules = modules
        self._group = group

    def schemas(self, named: Collection[str] = ()) -> dict[str, ModuleSchema]:
        """Return the modules that publish migrators and, if installed, those ``named``."""
        published = {ep.name: ep for ep in entry_points(group=self._group)}
        wanted = {*published, *named}
        if not wanted:  # no manifest is loaded to read a file that needs none
            return {}
        found = {}
        for module in self._modules.discover():
            manifest = module.manifest
            if manifest is None:  # it did not load: a model that uses it must not go on without
                name = module.origin.partition(" = ")[0]
                if name in published:
                    why = f"module {name} cannot be used: {'; '.join(module.problems)}"
                    found[name] = ModuleSchema(name, 1, (), _types(published[name]), why)
                continue
            if manifest.name not in wanted:
                continue
            name, version = manifest.name, manifest.schema_version
            entry = published.get(name)
            if entry is None:
                found[name] = ModuleSchema(name, version)
                continue
            migrators, problem = _load(entry)
            found[name] = ModuleSchema(name, version, migrators, _types(entry), problem)
        return found


def _load(entry: EntryPoint) -> tuple[tuple[Migrator, ...], str]:
    where = f"{MIGRATION_ENTRY_POINT_GROUP} entry {entry.name} = {entry.value}"
    try:
        loaded = entry.load()
    except Exception as error:  # noqa: BLE001 - any import error must be reported, not raised
        return (), f"{where} failed to load: {error}"
    if not isinstance(loaded, tuple) or not all(isinstance(m, Migrator) for m in loaded):
        return (), f"{where} is not a tuple of Migrator"
    return loaded, ""


def _types(entry: EntryPoint) -> frozenset[str]:
    """Physics, couplings and co-simulations published by the package of ``entry``."""
    package = entry.module.split(".")[0]
    return frozenset(
        ep.name
        for group in _TYPE_GROUPS
        for ep in entry_points(group=group)
        if ep.module.split(".")[0] == package
    )
