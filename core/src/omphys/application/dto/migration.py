"""Schema versions of model files and chained migrators (ADR 0056).

A *scope* (the core, or one module) has an integer schema version, raised only by an
incompatible change. A :class:`Migrator` turns a document of version ``n`` into version
``n + 1`` by mutating the parsed mapping in place, so the same function runs on a plain
``dict`` and on a comment-keeping round-trip mapping. A :class:`MigrationChain` checks
that the steps of a scope have no gap and runs ``k -> k+1 -> ... -> current``.

Model files, material files and each module have their own chain; :class:`SchemaMigrations`
holds them all and migrates a parsed file. Only version 1 exists today, so the chains are
empty (:data:`CORE_CHAIN`, :data:`MATERIAL_CHAIN`). This module imports no YAML library and
no Pydantic: migration runs before the shape check.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Collection, Iterable, Mapping, MutableMapping
from dataclasses import dataclass
from typing import Any, Protocol, TypeGuard

CORE_SCOPE = "core"
"""Scope of the core's own keys; modules use their manifest name."""

CORE_SCHEMA_VERSION = 1
"""Current schema version of the core's model files."""

MATERIAL_SCOPE = "material"
"""Scope of the material files."""

MATERIAL_SCHEMA_VERSION = 1
"""Current schema version of the material files."""

VERSION_KEY = "schema_version"
"""Key that holds the core's schema version in a model or material file."""

MODULES_KEY = "schemas"
"""Key of a model file with the schema versions of modules that are not at 1."""

MigrateStep = Callable[[MutableMapping[str, Any]], Iterable[str]]
"""Mutates a document of the source version in place; returns notes for the user."""


class MigrationError(ValueError):
    """A chain that cannot be built, or a document that cannot be migrated.

    Parameters
    ----------
    message : str
        What went wrong.
    location : tuple of str, optional
        Key of the document at fault.
    """

    def __init__(self, message: str, location: tuple[str, ...] = (VERSION_KEY,)) -> None:
        super().__init__(message)
        self.location = location


@dataclass(frozen=True, slots=True)
class Migrator:
    """One step of a scope's chain: version ``source`` to ``source + 1``.

    Parameters
    ----------
    scope : str
        ``"core"`` or the name of the module whose blocks the step changes.
    source : int
        Version the step reads; it writes ``source + 1``.
    summary : str
        One line saying what changes, shown when the step runs.
    step : callable
        Mutates the document in place and returns notes (possibly none). It must not
        set the version: the chain does.
    examples : tuple of (mapping, mapping)
        Pairs (before, after) of small documents, checked by :func:`check_examples`.
        ``after`` is the document the step leaves, without the version update.
    """

    scope: str
    source: int
    summary: str
    step: MigrateStep
    examples: tuple[tuple[Mapping[str, Any], Mapping[str, Any]], ...] = ()

    def __post_init__(self) -> None:
        """Refuse a source version below 1."""
        if self.source < 1:
            msg = f"migrator of {self.scope!r}: source version must be >= 1, got {self.source}"
            raise MigrationError(msg)

    @property
    def target(self) -> int:
        """Version the step writes."""
        return self.source + 1


@dataclass(frozen=True, slots=True)
class MigrationResult:
    """What :meth:`MigrationChain.upgrade` did.

    Parameters
    ----------
    scope : str
        The chain's scope.
    read : int
        Version of the document as given.
    current : int
        Version of the document now.
    notes : tuple of str
        The summary of every step that ran, followed by its notes.
    """

    scope: str
    read: int
    current: int
    notes: tuple[str, ...] = ()

    @property
    def migrated(self) -> bool:
        """Whether any step ran."""
        return self.current != self.read

    @property
    def location(self) -> tuple[str, ...]:
        """Key of a model file that holds the scope's version."""
        return _location(self.scope)

    @property
    def of(self) -> str:
        """`` of module <name>`` for a module, empty for the file's own version."""
        return f" of module {self.scope}" if self.location[0] == MODULES_KEY else ""


def _location(scope: str) -> tuple[str, ...]:
    return (VERSION_KEY,) if scope in (CORE_SCOPE, MATERIAL_SCOPE) else (MODULES_KEY, scope)


@dataclass(frozen=True, slots=True)
class MigrationChain:
    """The migrators of one scope, checked to go from version 1 to ``current``.

    Parameters
    ----------
    scope : str
        ``"core"`` or a module name.
    current : int
        The scope's current schema version.
    migrators : tuple of Migrator, optional
        One per step (any order) ``n -> n + 1`` for ``n`` in ``1 .. current - 1``.

    Raises
    ------
    MigrationError
        If a migrator belongs to another scope, a step is missing or repeated, or a
        step starts at or after ``current``.
    """

    scope: str
    current: int
    migrators: tuple[Migrator, ...] = ()

    def __post_init__(self) -> None:
        """Sort the steps and check the chain (scope, no gap, no extra step)."""
        scope, current = self.scope, self.current
        steps = tuple(sorted(self.migrators, key=lambda m: m.source))
        if current < 1:
            msg = f"schema version of {scope!r} must be >= 1, got {current}"
            raise MigrationError(msg)
        for m in steps:
            if m.scope != scope:
                msg = f"migrator of {m.scope!r} given to the chain of {scope!r}"
                raise MigrationError(msg)
        sources = [m.source for m in steps]
        expected = list(range(1, current))
        if sources != expected:
            msg = (
                f"migrators of {scope!r} must cover each step from 1 to {current} once: "
                f"expected sources {expected}, got {sources}"
            )
            raise MigrationError(msg)
        object.__setattr__(self, "migrators", steps)

    def upgrade(
        self,
        document: MutableMapping[str, Any],
        *,
        key: str = VERSION_KEY,
        versions: MutableMapping[str, Any] | None = None,
    ) -> MigrationResult:
        """Migrate ``document`` in place to the current version.

        Parameters
        ----------
        document : mutable mapping
            The parsed file; a plain ``dict`` or a round-trip mapping.
        key : str, optional
            Key that holds this scope's version (``schema_version`` for the core).
        versions : mutable mapping, optional
            The mapping that has ``key``, when it is not the document itself (the
            ``schemas`` of a model, for a module).

        Returns
        -------
        MigrationResult
            Versions read and written, and the notes of the steps that ran.

        Raises
        ------
        MigrationError
            If the version is not a positive integer or is newer than ``current``, or
            a step fails on the document.
        """
        versions = document if versions is None else versions
        read = versions.get(key)
        location = _location(self.scope)
        if not is_version(read):
            msg = f"{key} of {self.scope!r} must be a positive integer, got {read!r}"
            raise MigrationError(msg, location)
        if read > self.current:
            module = location != (VERSION_KEY,)
            newer = f"module {self.scope}" if module else "Omphys"
            msg = (
                f"the file was written for version {read} of this schema by a newer {newer}; "
                f"the one installed reads up to version {self.current}: upgrade {newer}"
            )
            raise MigrationError(msg, location)
        notes: list[str] = []
        for m in self.migrators[read - 1 :]:
            notes.append(f"{self.scope} {m.source} -> {m.target}: {m.summary}")
            try:
                notes.extend(m.step(document))
            except Exception as error:  # steps run before the shape check, on any document
                msg = (
                    f"cannot migrate from version {m.source} to {m.target} ({m.summary}): "
                    f"{type(error).__name__}: {error}"
                )
                raise MigrationError(msg, location) from error
            versions[key] = m.target
        return MigrationResult(self.scope, read, self.current, tuple(notes))

    def upgraded_copy(
        self, document: Mapping[str, Any], *, key: str = VERSION_KEY
    ) -> tuple[dict[str, Any], MigrationResult]:
        """Return a migrated deep copy of ``document`` (the in-memory path of ADR 0056 §3)."""
        data = copy.deepcopy(dict(document))
        return data, self.upgrade(data, key=key)


CORE_CHAIN = MigrationChain(CORE_SCOPE, CORE_SCHEMA_VERSION)
"""The chain of model files; empty while only ``schema_version: 1`` exists."""

MATERIAL_CHAIN = MigrationChain(MATERIAL_SCOPE, MATERIAL_SCHEMA_VERSION)
"""The chain of material files; empty while only ``schema_version: 1`` exists."""


@dataclass(frozen=True, slots=True)
class ModuleSchema:
    """The schema version of an installed module and its migrators, not checked yet.

    Parameters
    ----------
    name : str
        The module's manifest name.
    current : int
        Version its manifest declares.
    migrators : tuple of Migrator, optional
        What it publishes under ``omphys.migrations``.
    types : frozenset of str, optional
        The physics, coupling and co-simulation types it provides.
    problem : str, optional
        Why its migrators could not be loaded.
    """

    name: str
    current: int
    migrators: tuple[Migrator, ...] = ()
    types: frozenset[str] = frozenset()
    problem: str = ""

    def chain(self) -> MigrationChain:
        """Return the module's chain, checked.

        Raises
        ------
        MigrationError
            If the migrators did not load or do not form a chain.
        """
        if self.problem:
            raise MigrationError(self.problem, _location(self.name))
        return MigrationChain(self.name, self.current, self.migrators)

    def used_by(self, document: Mapping[str, Any]) -> bool:
        """Whether a block of the model has a type of this module."""
        blocks: list[Any] = [document.get("co_simulation")]
        for key in ("physics", "couplings"):
            section = document.get(key)
            if isinstance(section, Mapping):
                blocks.extend(section.values())
        return any(isinstance(b, Mapping) and b.get("type") in self.types for b in blocks)


class ModuleSchemaSource(Protocol):
    """Something that finds the schema versions of the installed modules."""

    def schemas(self, named: Collection[str] = ()) -> Mapping[str, ModuleSchema]:
        """Return the modules that publish migrators and, if installed, those ``named``.

        A module in neither group is at version 1.
        """
        ...


@dataclass(frozen=True, slots=True)
class SchemaMigrations:
    """Every chain of an installation: what brings a parsed file to the current versions.

    Parameters
    ----------
    core, materials : MigrationChain, optional
        The chains of model and of material files.
    modules : ModuleSchemaSource, optional
        The modules' chains; without it, files that need them are refused.
    """

    core: MigrationChain = CORE_CHAIN
    materials: MigrationChain = MATERIAL_CHAIN
    modules: ModuleSchemaSource | None = None

    def upgrade(self, document: MutableMapping[str, Any]) -> tuple[MigrationResult, ...]:
        """Migrate a model or material file in place: the core's chain, then each module's.

        Returns
        -------
        tuple of MigrationResult
            The core's (or the material's) result, then one per module the model uses
            that publishes migrators or that ``schemas`` names.

        Raises
        ------
        MigrationError
            If a version is newer than installed, or a chain or a step fails.
        """
        if is_material(document):
            return (self.materials.upgrade(document),)
        results = [self.core.upgrade(document)]
        recorded = document.get(MODULES_KEY, {})
        if not isinstance(recorded, Mapping) or not all(map(is_version, recorded.values())):
            return tuple(results)  # the shape check reports it
        found = self.modules.schemas(tuple(recorded)) if self.modules is not None else {}
        for name in recorded:
            if name not in found:
                msg = f"the file names module {name}, which is not installed"
                raise MigrationError(msg, _location(name))
        for name in sorted(found):
            module = found[name]
            if name not in recorded and not module.used_by(document):
                continue
            versions = {name: recorded.get(name, 1)}
            result = module.chain().upgrade(document, key=name, versions=versions)
            if result.migrated:
                document.setdefault(MODULES_KEY, {})[name] = result.current
            results.append(result)
        return tuple(results)


def is_version(value: object) -> TypeGuard[int]:
    """Whether ``value`` can be a schema version: an integer from 1."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def is_material(document: Mapping[str, Any]) -> bool:
    """Whether a parsed file is a material (``properties``), not a model."""
    return "properties" in document and not {"geometry", "physics"} & set(document)


def rename_key(mapping: MutableMapping[str, Any], old: str, new: str) -> None:
    """Rename a key in its place, for migrators: ``pop`` and set would move it to the end.

    A round-trip mapping keeps the comments of a key apart (``ca.items``); they follow it,
    which they do not when the key is popped.
    """
    keys = list(mapping)
    later = keys[keys.index(old) + 1 :]
    mapping[new] = mapping.pop(old)
    for key in later:
        mapping[key] = mapping.pop(key)
    comments = getattr(getattr(mapping, "ca", None), "items", None)
    if isinstance(comments, dict) and old in comments:
        comments[new] = comments.pop(old)


def check_examples(migrator: Migrator) -> list[str]:
    """Run each example of ``migrator`` on a copy and list the mismatches.

    Parameters
    ----------
    migrator : Migrator
        The step to check.

    Returns
    -------
    list of str
        One line per example whose result differs from its ``after`` (empty if all
        match), and one line if the step has no example at all.
    """
    if not migrator.examples:
        return [f"{migrator.scope} {migrator.source} -> {migrator.target}: no examples"]
    failures = []
    for i, (before, after) in enumerate(migrator.examples):
        data = copy.deepcopy(dict(before))
        migrator.step(data)
        if data != dict(after):
            failures.append(
                f"{migrator.scope} {migrator.source} -> {migrator.target}, example {i}: "
                f"got {data!r}, expected {dict(after)!r}"
            )
    return failures
