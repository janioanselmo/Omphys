"""Schema versions and chained migrators (ADR 0056)."""

from __future__ import annotations

from collections.abc import MutableMapping
from typing import Any

import pytest

from omphys.application.dto.migration import (
    CORE_CHAIN,
    CORE_SCHEMA_VERSION,
    MigrationChain,
    MigrationError,
    Migrator,
    check_examples,
)


def _rename_size(doc: MutableMapping[str, Any]) -> list[str]:
    mesh = doc.get("mesh")
    if isinstance(mesh, dict) and "size" in mesh:
        mesh["default_size"] = mesh.pop("size")
        return ["mesh.size is now mesh.default_size"]
    return []


def _drop_legacy(doc: MutableMapping[str, Any]) -> list[str]:
    doc.pop("legacy", None)
    return []


RENAME = Migrator(
    "demo",
    1,
    "rename mesh.size",
    _rename_size,
    examples=(
        ({"mesh": {"size": "1 mm"}}, {"mesh": {"default_size": "1 mm"}}),
        ({"name": "x"}, {"name": "x"}),
    ),
)
DROP = Migrator("demo", 2, "drop legacy", _drop_legacy, examples=(({"legacy": 1}, {}),))


def test_core_is_at_version_one_with_no_migrator() -> None:
    assert CORE_SCHEMA_VERSION == 1
    assert CORE_CHAIN.migrators == ()
    doc: dict[str, Any] = {"schema_version": 1, "name": "m"}
    result = CORE_CHAIN.upgrade(doc)
    assert not result.migrated
    assert result.notes == ()
    assert doc == {"schema_version": 1, "name": "m"}


def test_chain_runs_each_step_in_order_and_sets_the_version() -> None:
    chain = MigrationChain("demo", 3, (DROP, RENAME))
    doc: dict[str, Any] = {"schema_version": 1, "mesh": {"size": "2 mm"}, "legacy": True}
    result = chain.upgrade(doc)
    assert doc == {"schema_version": 3, "mesh": {"default_size": "2 mm"}}
    assert (result.read, result.current, result.migrated) == (1, 3, True)
    assert result.notes == (
        "demo 1 -> 2: rename mesh.size",
        "mesh.size is now mesh.default_size",
        "demo 2 -> 3: drop legacy",
    )


def test_chain_starts_at_the_version_read() -> None:
    chain = MigrationChain("demo", 3, (RENAME, DROP))
    doc: dict[str, Any] = {"schema_version": 2, "mesh": {"size": "2 mm"}, "legacy": 0}
    chain.upgrade(doc)
    assert doc == {"schema_version": 3, "mesh": {"size": "2 mm"}}


def test_upgraded_copy_leaves_the_original() -> None:
    chain = MigrationChain("demo", 2, (RENAME,))
    original = {"schema_version": 1, "mesh": {"size": "1 mm"}}
    data, result = chain.upgraded_copy(original)
    assert original == {"schema_version": 1, "mesh": {"size": "1 mm"}}
    assert data["mesh"] == {"default_size": "1 mm"}
    assert result.migrated


def test_module_scope_uses_its_own_key() -> None:
    chain = MigrationChain("demo", 2, (RENAME,))
    doc: dict[str, Any] = {"demo_version": 1, "mesh": {"size": "1 mm"}}
    chain.upgrade(doc, key="demo_version")
    assert doc["demo_version"] == 2


def test_keys_keep_their_place_when_the_version_is_set() -> None:
    chain = MigrationChain("demo", 2, (RENAME,))
    doc: dict[str, Any] = {"schema_version": 1, "name": "m", "mesh": {"size": "1 mm"}}
    chain.upgrade(doc)
    assert list(doc) == ["schema_version", "name", "mesh"]


@pytest.mark.parametrize("version", [None, 0, -1, "1", 1.0, True])
def test_bad_version_is_refused(version: object) -> None:
    with pytest.raises(MigrationError, match="positive integer"):
        CORE_CHAIN.upgrade({"schema_version": version})


def test_newer_version_is_refused() -> None:
    with pytest.raises(MigrationError, match="newer version"):
        CORE_CHAIN.upgrade({"schema_version": 2})


@pytest.mark.parametrize(
    ("current", "migrators", "match"),
    [
        (3, (RENAME,), "expected sources"),
        (2, (RENAME, RENAME), "expected sources"),
        (2, (RENAME, DROP), "expected sources"),
        (1, (RENAME,), "expected sources"),
        (0, (), ">= 1"),
    ],
)
def test_chain_with_a_gap_or_extra_step_is_refused(
    current: int, migrators: tuple[Migrator, ...], match: str
) -> None:
    with pytest.raises(MigrationError, match=match):
        MigrationChain("demo", current, migrators)


def test_migrator_of_another_scope_is_refused() -> None:
    with pytest.raises(MigrationError, match="given to the chain"):
        MigrationChain("core", 2, (RENAME,))


def test_migrator_source_must_be_positive() -> None:
    with pytest.raises(MigrationError, match=">= 1"):
        Migrator("demo", 0, "x", _drop_legacy)


@pytest.mark.parametrize("migrator", [RENAME, DROP])
def test_examples_of_each_migrator_pass(migrator: Migrator) -> None:
    assert check_examples(migrator) == []


def test_check_examples_reports_a_wrong_example_and_a_missing_one() -> None:
    wrong = Migrator("demo", 1, "x", _drop_legacy, examples=(({"legacy": 1}, {"legacy": 1}),))
    assert "example 0" in check_examples(wrong)[0]
    bare = Migrator("demo", 1, "x", _drop_legacy)
    assert check_examples(bare) == ["demo 1 -> 2: no examples"]


def test_every_core_migrator_has_passing_examples() -> None:
    failures = [line for m in CORE_CHAIN.migrators for line in check_examples(m)]
    assert failures == []
