"""Module manifest: what a module is and what it offers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from omphys.domain.shared.errors import InvariantViolationError

_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
_RESOURCE_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*:[^:]+$")
_VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+([.+-]?[0-9A-Za-z][0-9A-Za-z.+-]*)?$")


class ModuleKind(Enum):
    """Kind of module; it constrains what the module may depend on.

    Attributes
    ----------
    PHYSICS
        One generic field equation (e.g. heat transfer). Depends on no other module.
    COUPLING
        Terms that link physics (e.g. Joule heating). Depends only on ``PHYSICS`` modules.
    APPLICATION
        Physics, couplings, materials and examples of one field (e.g. biomedical).
        Depends on ``PHYSICS`` or ``COUPLING`` modules.
    """

    PHYSICS = "physics"
    COUPLING = "coupling"
    APPLICATION = "application"


@dataclass(frozen=True, slots=True)
class ModuleManifest:
    """Immutable description of a module, published through an entry point.

    Parameters
    ----------
    name : str
        Short identifier in ``snake_case`` (e.g. ``"heat"``). Unique per installation.
    version : str
        Module version, ``MAJOR.MINOR.PATCH`` with an optional suffix (SemVer).
    kind : ModuleKind
        Physics, coupling or application module.
    core_compatibility : str
        PEP 440 version specifier for compatible core versions (e.g. ``">=1.0,<2"``).
        It is checked by the infrastructure layer, not here.
    summary : str, optional
        One-line human-readable description.
    physics : tuple of str, optional
        Identifiers of the physics interfaces the module provides.
    couplings : tuple of str, optional
        Identifiers of the couplings the module provides.
    materials : tuple of str, optional
        Identifiers of the material libraries the module provides.
    depends_on : tuple of str, optional
        Names of the modules this module requires.
    benchmarks : str, optional
        Where the module declares its benchmarks (RF-11, ADR 0047): a file in
        one of its packages, ``"<package>:<path>"``, e.g.
        ``"omphys_heat:benchmarks/benchmarks.yaml"``; empty when it declares none.
    locales : str, optional
        Where the module keeps its titles and descriptions in other languages (ADR 0073):
        a folder in one of its packages, ``"omphys_heat:locales"``, with a file for each
        language (``pt_BR.json``); empty when it has them in English only.
    schema_version : int, optional
        Version of the model-file blocks the module reads (ADR 0056). It is raised only
        by an incompatible change, with a migrator published under ``omphys.migrations``.

    Raises
    ------
    InvariantViolationError
        If any field is malformed or the dependencies break the kind rules.
    """

    name: str
    version: str
    kind: ModuleKind
    core_compatibility: str
    summary: str = ""
    physics: tuple[str, ...] = ()
    couplings: tuple[str, ...] = ()
    materials: tuple[str, ...] = ()
    depends_on: tuple[str, ...] = ()
    benchmarks: str = ""
    schema_version: int = 1
    locales: str = ""

    def __post_init__(self) -> None:
        """Validate the manifest invariants."""
        if not _NAME_PATTERN.match(self.name):
            msg = f"invalid module name {self.name!r}: use snake_case, starting with a letter"
            raise InvariantViolationError(msg)
        if not _VERSION_PATTERN.match(self.version):
            msg = (
                f"invalid version {self.version!r} for module {self.name!r}: use MAJOR.MINOR.PATCH"
            )
            raise InvariantViolationError(msg)
        if not self.core_compatibility.strip():
            msg = f"module {self.name!r} must declare core_compatibility"
            raise InvariantViolationError(msg)
        if self.benchmarks and not _RESOURCE_PATTERN.match(self.benchmarks):
            msg = (
                f"module {self.name!r}: benchmarks must be '<package>:<path>', "
                f"got {self.benchmarks!r}"
            )
            raise InvariantViolationError(msg)
        if self.locales and not _RESOURCE_PATTERN.match(self.locales):
            msg = (
                f"module {self.name!r}: locales must be '<package>:<folder>', got {self.locales!r}"
            )
            raise InvariantViolationError(msg)
        if self.schema_version < 1:
            msg = f"module {self.name!r}: schema_version must be >= 1, got {self.schema_version}"
            raise InvariantViolationError(msg)
        if self.name in self.depends_on:
            msg = f"module {self.name!r} cannot depend on itself"
            raise InvariantViolationError(msg)
        if len(set(self.depends_on)) != len(self.depends_on):
            msg = f"module {self.name!r} lists a dependency more than once"
            raise InvariantViolationError(msg)
        if self.kind is ModuleKind.PHYSICS and self.depends_on:
            msg = (
                f"physics module {self.name!r} must not depend on other modules; "
                "put cross-physics terms in a coupling module"
            )
            raise InvariantViolationError(msg)
