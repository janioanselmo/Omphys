"""Use case: list the installed modules and their problems."""

from __future__ import annotations

from dataclasses import dataclass

from omphys.application.dto.migration import MigrationError, ModuleSchemaSource
from omphys.application.ports.catalogs import (
    CoSimulationCatalog,
    CouplingCatalog,
    PhysicsCatalog,
)
from omphys.application.ports.module_source import ModuleSource
from omphys.domain.cosimulation import CoSimulationType
from omphys.domain.coupling import CouplingInterface
from omphys.domain.modules.manifest import ModuleManifest
from omphys.domain.modules.registry import ModuleRegistry
from omphys.domain.physics import ConfigurablePhysics, PhysicsInterface
from omphys.domain.shared.errors import InvariantViolationError, UnknownEntityError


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


def list_modules(source: ModuleSource, schemas: ModuleSchemaSource | None = None) -> ModuleReport:
    """Discover modules, register them and check their dependencies and migrators.

    Parameters
    ----------
    source : ModuleSource
        Where to look for modules (an adapter such as entry points).
    schemas : ModuleSchemaSource, optional
        Their schema versions and migrators, to check that each forms a chain (ADR 0056).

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

    if schemas is not None:
        for name, schema in schemas.schemas(tuple(loaded)).items():
            try:
                schema.chain()
            except MigrationError as error:
                problems[name].append(str(error))

    statuses = [
        ModuleStatus(loaded[manifest.name], manifest, tuple(problems[manifest.name]))
        for manifest in registry.modules
    ]
    return ModuleReport((*statuses, *failed))


@dataclass(frozen=True, slots=True)
class InterfaceReport:
    """Result of :func:`list_interfaces`: what the installed modules publish.

    Parameters
    ----------
    physics : tuple of PhysicsInterface or ConfigurablePhysics
        The physics interfaces that loaded, sorted by name; a physics
        configured by the model (ADR 0026) has no fixed interface.
    couplings : tuple of CouplingInterface
        The coupling interfaces that loaded, sorted by name (ADR 0018).
    problems : tuple of str
        One message per entry point that failed to load.
    co_simulations : tuple of CoSimulationType, optional
        The kinds of co-simulation that loaded, sorted by name (ADR 0053).
    """

    physics: tuple[PhysicsInterface | ConfigurablePhysics, ...]
    couplings: tuple[CouplingInterface, ...]
    problems: tuple[str, ...]
    co_simulations: tuple[CoSimulationType, ...] = ()

    @property
    def ok(self) -> bool:
        """Whether every published interface loaded."""
        return not self.problems


def list_interfaces(
    physics: PhysicsCatalog,
    couplings: CouplingCatalog,
    co_simulations: CoSimulationCatalog | None = None,
) -> InterfaceReport:
    """Load every physics and coupling interface the installed modules publish.

    Parameters
    ----------
    physics : PhysicsCatalog
        Where the physics interfaces are published.
    couplings : CouplingCatalog
        Where the coupling interfaces are published.
    co_simulations : CoSimulationCatalog, optional
        Where the kinds of co-simulation are published; none are listed without it.

    Returns
    -------
    InterfaceReport
        The interfaces that loaded and a problem for each one that did not.
    """
    problems: list[str] = []
    loaded_physics: list[PhysicsInterface | ConfigurablePhysics] = []
    for name in physics.names():
        try:
            loaded_physics.append(physics.get(name))
        except UnknownEntityError as error:
            problems.append(str(error))
    loaded_couplings: list[CouplingInterface] = []
    for name in couplings.names():
        try:
            loaded_couplings.append(couplings.get(name))
        except UnknownEntityError as error:
            problems.append(str(error))
    loaded_types: list[CoSimulationType] = []
    if co_simulations is not None:
        for name in co_simulations.cosimulation_names():
            try:
                loaded_types.append(co_simulations.cosimulation(name))
            except UnknownEntityError as error:
                problems.append(str(error))
    return InterfaceReport(
        tuple(loaded_physics), tuple(loaded_couplings), tuple(problems), tuple(loaded_types)
    )
