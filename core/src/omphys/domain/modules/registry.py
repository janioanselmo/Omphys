"""Registry of the modules available in one installation."""

from __future__ import annotations

from dataclasses import dataclass

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest
from omphys.domain.shared.errors import InvariantViolationError

_ALLOWED_DEPENDENCIES: dict[ModuleKind, frozenset[ModuleKind]] = {
    ModuleKind.PHYSICS: frozenset(),
    ModuleKind.COUPLING: frozenset({ModuleKind.PHYSICS}),
    ModuleKind.APPLICATION: frozenset({ModuleKind.PHYSICS, ModuleKind.COUPLING}),
}


@dataclass(frozen=True, slots=True)
class DependencyProblem:
    """A dependency of a registered module that cannot be satisfied.

    Parameters
    ----------
    module : str
        Name of the module that declares the dependency.
    message : str
        Human-readable explanation, suitable for the CLI.
    """

    module: str
    message: str


class ModuleRegistry:
    """Collection of module manifests with unique names.

    The registry checks names and dependency rules. Version compatibility with
    the core is an infrastructure concern and is checked when modules are loaded.
    """

    def __init__(self) -> None:
        """Create an empty registry."""
        self._modules: dict[str, ModuleManifest] = {}

    def register(self, manifest: ModuleManifest) -> None:
        """Add a module.

        Parameters
        ----------
        manifest : ModuleManifest
            Manifest of the module to add.

        Raises
        ------
        InvariantViolationError
            If a module with the same name is already registered.
        """
        if manifest.name in self._modules:
            msg = f"module {manifest.name!r} is already registered"
            raise InvariantViolationError(msg)
        self._modules[manifest.name] = manifest

    def __contains__(self, name: object) -> bool:
        """Return whether a module with this name is registered."""
        return name in self._modules

    def __len__(self) -> int:
        """Return the number of registered modules."""
        return len(self._modules)

    def get(self, name: str) -> ModuleManifest:
        """Return the manifest of a registered module.

        Raises
        ------
        KeyError
            If no module with this name is registered.
        """
        return self._modules[name]

    @property
    def modules(self) -> tuple[ModuleManifest, ...]:
        """Registered manifests, sorted by name."""
        return tuple(self._modules[name] for name in sorted(self._modules))

    def dependency_problems(self) -> list[DependencyProblem]:
        """Check every declared dependency.

        Returns
        -------
        list of DependencyProblem
            Missing dependencies and dependencies that break the kind rules
            (see :class:`ModuleKind`). Empty when everything is consistent.
        """
        problems: list[DependencyProblem] = []
        for manifest in self.modules:
            allowed = _ALLOWED_DEPENDENCIES[manifest.kind]
            for dependency in manifest.depends_on:
                if dependency not in self._modules:
                    problems.append(
                        DependencyProblem(
                            manifest.name,
                            f"requires module {dependency!r}, which is not installed",
                        )
                    )
                    continue
                dependency_kind = self._modules[dependency].kind
                if dependency_kind not in allowed:
                    problems.append(
                        DependencyProblem(
                            manifest.name,
                            f"{manifest.kind.value} module cannot depend on "
                            f"{dependency_kind.value} module {dependency!r}",
                        )
                    )
        return problems
