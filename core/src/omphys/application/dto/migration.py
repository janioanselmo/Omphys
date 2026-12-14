"""Schema versions of model files and chained migrators (ADR 0056).

A *scope* (the core, or one module) has an integer schema version, raised only by an
incompatible change. A :class:`Migrator` turns a document of version ``n`` into version
``n + 1`` by mutating the parsed mapping in place, so the same function runs on a plain
``dict`` and on a comment-keeping round-trip mapping. A :class:`MigrationChain` checks
that the steps of a scope have no gap and runs ``k -> k+1 -> ... -> current``.

Only version 1 exists today, so the core's chain is empty (:data:`CORE_CHAIN`). This
module imports no YAML library and no Pydantic: migration runs before the shape check.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterable, Mapping, MutableMapping
from dataclasses import dataclass
from typing import Any

CORE_SCOPE = "core"
"""Scope of the core's own keys; modules use their manifest name."""

CORE_SCHEMA_VERSION = 1
"""Current schema version of the core's model and material files."""

VERSION_KEY = "schema_version"
"""Key that holds the core's schema version in a model or material file."""

MigrateStep = Callable[[MutableMapping[str, Any]], Iterable[str]]
"""Mutates a document of the source version in place; returns notes for the user."""


class MigrationError(ValueError):
    """A chain that cannot be built, or a document that cannot be migrated."""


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
        self, document: MutableMapping[str, Any], *, key: str = VERSION_KEY
    ) -> MigrationResult:
        """Migrate ``document`` in place to the current version.

        Parameters
        ----------
        document : mutable mapping
            The parsed file; a plain ``dict`` or a round-trip mapping.
        key : str, optional
            Key that holds this scope's version (``schema_version`` for the core).

        Returns
        -------
        MigrationResult
            Versions read and written, and the notes of the steps that ran.

        Raises
        ------
        MigrationError
            If the version is not a positive integer or is newer than ``current``.
        """
        read = document.get(key)
        if isinstance(read, bool) or not isinstance(read, int) or read < 1:
            msg = f"{key} of {self.scope!r} must be a positive integer, got {read!r}"
            raise MigrationError(msg)
        if read > self.current:
            msg = (
                f"the file has {key} {read} for {self.scope!r}, but this installation "
                f"reads up to {self.current}; it was written by a newer version, upgrade"
            )
            raise MigrationError(msg)
        notes: list[str] = []
        for m in self.migrators[read - 1 :]:
            notes.append(f"{self.scope} {m.source} -> {m.target}: {m.summary}")
            notes.extend(m.step(document))
            document[key] = m.target
        return MigrationResult(self.scope, read, self.current, tuple(notes))

    def upgraded_copy(
        self, document: Mapping[str, Any], *, key: str = VERSION_KEY
    ) -> tuple[dict[str, Any], MigrationResult]:
        """Return a migrated deep copy of ``document`` (the in-memory path of ADR 0056 §3)."""
        data = copy.deepcopy(dict(document))
        return data, self.upgrade(data, key=key)


CORE_CHAIN = MigrationChain(CORE_SCOPE, CORE_SCHEMA_VERSION)
"""The core's chain; empty while only ``schema_version: 1`` exists."""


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
