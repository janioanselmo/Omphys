"""Use case: list the installed modules and their problems."""

from __future__ import annotations

from dataclasses import dataclass

from omphys.application.ports.module_source import ModuleSource
from omphys.domain.modules.manifest import ModuleManifest
from omphys.domain.modules.registry import ModuleRegistry
from omphys.domain.shared.errors import InvariantViolationError


@dataclass(frozen=True, slots=True)
class ModuleStatus:
    """One line of the module report.

    Parameters
    ----------
    origin : str
        Where the module came from.
    manifest : ModuleManifest or None
        The manifest, when it could be loaded.
    problems : tuple of str
        Every problem found for this module; empty means the module is usable.
    """

    origin: str
    manifest: ModuleManifest | None
    problems: tuple[str, ...]

    @property
    def ok(self) -> bool:
        """Whether the module loaded and has no problems."""
        return self.manifest is not None and not self.problems


@dataclass(frozen=True, slots=True)
class ModuleReport:
    """Result of :func:`list_modules`."""

    statuses: tuple[ModuleStatus, ...]

    @property
    def ok(self) -> bool:
        """Whether every module is usable."""
        return all(status.ok for status in self.statuses)


def list_modules(source: ModuleSource) -> ModuleReport:
    """Discover modules, register them and check their dependencies.

    Parameters
    ----------
    source : ModuleSource
        Where to look for modules (an adapter such as entry points).

    Returns
    -------
    ModuleReport
        One status per discovered module, sorted by module name; modules that
        failed to load come last, in discovery order.
    """
    registry = ModuleRegistry()
    problems: dict[str, list[str]] = {}
    loaded: dict[str, str] = {}
    failed: list[ModuleStatus] = []

    for found in source.discover():
        if found.manifest is None:
            failed.append(ModuleStatus(found.origin, None, found.problems))
            continue
        try:
            registry.register(found.manifest)
        except InvariantViolationError as error:
            failed.append(
                ModuleStatus(found.origin, found.manifest, (*found.problems, str(error)))
            )
            continue
        loaded[found.manifest.name] = found.origin
        problems[found.manifest.name] = list(found.problems)

    for problem in registry.dependency_problems():
        problems[problem.module].append(problem.message)

    statuses = [
        ModuleStatus(loaded[manifest.name], manifest, tuple(problems[manifest.name]))
        for manifest in registry.modules
    ]
    return ModuleReport((*statuses, *failed))
