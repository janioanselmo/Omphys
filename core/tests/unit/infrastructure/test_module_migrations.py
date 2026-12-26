"""Schema versions and migrators of modules (ADR 0056 §5), with fictional ones."""

from __future__ import annotations

import sys
from collections.abc import MutableMapping
from importlib.metadata import EntryPoint
from types import ModuleType
from typing import Any

import pytest

from omphys.application.dto.migration import (
    MigrationChain,
    MigrationError,
    Migrator,
    SchemaMigrations,
)
from omphys.application.ports.documents import DocumentError
from omphys.application.ports.module_source import DiscoveredModule
from omphys.application.use_cases.list_modules import list_modules
from omphys.application.use_cases.migrating_reader import MigratingReader, migration_warnings
from omphys.domain.modules.manifest import ModuleKind, ModuleManifest
from omphys.domain.shared.errors import InvariantViolationError
from omphys.infrastructure.io.yaml_reader import YamlDocumentReader
from omphys.infrastructure.io.yaml_rewriter import RuamelRewriter
from omphys.infrastructure.plugins import migrations as plugin
from omphys.infrastructure.plugins.migrations import EntryPointModuleSchemas


def _rename(document: MutableMapping[str, Any]) -> list[str]:
    for block in document["physics"].values():
        if block["type"] == "demo_heat" and "flux" in block:
            block["heat_flux"] = block.pop("flux")
    return []


DEMO = Migrator("demo", 1, "flux is heat_flux", _rename)
MODEL = "schema_version: 1\nphysics:\n  a: {type: demo_heat, flux: 1}  # note\n"


def _manifest(name: str, version: int) -> ModuleManifest:
    return ModuleManifest(name, "1.0.0", ModuleKind.PHYSICS, ">=1", schema_version=version)


class Modules:
    def __init__(self, *manifests: ModuleManifest) -> None:
        self.manifests = manifests
        self.calls = 0

    def discover(self) -> list[DiscoveredModule]:
        self.calls += 1
        return [DiscoveredModule(m.name, m) for m in self.manifests]


@pytest.fixture
def published(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The objects of the package ``omphys_demo``; its entry points are in ``groups``."""
    package = ModuleType("omphys_demo")
    monkeypatch.setitem(sys.modules, "omphys_demo", package)
    groups = {
        "omphys.migrations": [EntryPoint("demo", "omphys_demo:MIGRATORS", "omphys.migrations")],
        "omphys.physics": [
            EntryPoint("demo_heat", "omphys_demo:HEAT", "omphys.physics"),
            EntryPoint("other_heat", "omphys_other:HEAT", "omphys.physics"),
        ],
    }
    monkeypatch.setattr(plugin, "entry_points", lambda group: groups.get(group, []))
    package.MIGRATORS = (DEMO,)  # type: ignore[attr-defined]
    return {"groups": groups, "package": package}


def _reader(*manifests: ModuleManifest, strict: bool = False) -> MigratingReader:
    schemas = EntryPointModuleSchemas(Modules(*manifests))
    return MigratingReader(YamlDocumentReader(), SchemaMigrations(modules=schemas), strict=strict)


@pytest.mark.usefixtures("published")
def test_a_module_migrates_its_blocks_and_records_its_version() -> None:
    document = _reader(_manifest("demo", 2)).parse(MODEL, "m.yaml")
    assert document.data == {
        "schema_version": 1,
        "physics": {"a": {"type": "demo_heat", "heat_flux": 1}},
        "schemas": {"demo": 2},
    }
    assert [(r.scope, r.read, r.current) for r in document.migrations] == [
        ("core", 1, 1),
        ("demo", 1, 2),
    ]
    [warning] = migration_warnings(document)
    assert warning.line == 1
    assert "written for schema version 1 of module demo, read as version 2" in warning.message
    with pytest.raises(DocumentError, match="--strict refuses"):
        _reader(_manifest("demo", 2), strict=True).parse(MODEL, "m.yaml")


@pytest.mark.usefixtures("published")
def test_the_rewritten_text_has_the_module_version() -> None:
    schemas = EntryPointModuleSchemas(Modules(_manifest("demo", 2)))
    text = RuamelRewriter().rewrite(MODEL, SchemaMigrations(modules=schemas).upgrade)
    assert text == (
        "schema_version: 1\nphysics:\n  a: {type: demo_heat, heat_flux: 1} # note\n"
        "schemas:\n  demo: 2\n"
    )
    again = _reader(_manifest("demo", 2)).parse(text, "m.yaml")
    assert migration_warnings(again) == ()


@pytest.mark.usefixtures("published")
def test_a_model_that_does_not_use_the_module_is_left_alone() -> None:
    text = MODEL.replace("demo_heat", "other_heat")
    document = _reader(_manifest("demo", 2)).parse(text, "m.yaml")
    assert [r.scope for r in document.migrations] == ["core"]
    assert "schemas" not in document.data


@pytest.mark.usefixtures("published")
@pytest.mark.parametrize(
    ("recorded", "message"),
    [
        ("{demo: 3}", "version 3 of this schema by a newer module demo"),
        ("{gone: 2}", "names module gone, which is not installed"),
        ("{quiet: 2}", "version 2 of this schema by a newer module quiet"),
    ],
)
def test_versions_the_installation_does_not_have_are_refused(recorded: str, message: str) -> None:
    reader = _reader(_manifest("demo", 2), _manifest("quiet", 1))
    with pytest.raises(DocumentError, match=message) as caught:
        reader.parse(f"{MODEL}schemas: {recorded}\n", "m.yaml")
    assert caught.value.line == 4


@pytest.mark.usefixtures("published")
@pytest.mark.parametrize("schemas", ["[1]", "{demo: two}", "{demo: 0}"])
def test_a_malformed_map_is_left_to_the_shape_check(schemas: str) -> None:
    document = _reader(_manifest("demo", 2)).parse(f"{MODEL}schemas: {schemas}\n", "m.yaml")
    assert [r.scope for r in document.migrations] == ["core"]


def test_no_manifest_is_loaded_when_no_module_migrates(published: dict[str, Any]) -> None:
    published["groups"].pop("omphys.migrations")
    modules = Modules(_manifest("demo", 1))
    assert EntryPointModuleSchemas(modules).schemas() == {}
    assert modules.calls == 0


@pytest.mark.parametrize(
    ("version", "migrators", "message"),
    [
        (1, (), None),
        (2, (DEMO,), None),
        (3, (DEMO,), "must cover each step from 1 to 3"),
        (2, (), "must cover each step from 1 to 2"),
        (2, [DEMO], "is not a tuple of Migrator"),
        (2, None, "failed to load"),
    ],
)
def test_omphys_modules_checks_the_chain(
    published: dict[str, Any], version: int, migrators: object, message: str | None
) -> None:
    if migrators is None:
        del published["package"].MIGRATORS
    else:
        published["package"].MIGRATORS = migrators
    modules = Modules(_manifest("demo", version))
    [status] = list_modules(modules, EntryPointModuleSchemas(modules)).statuses
    if message is None:
        assert status.ok, status.problems
    else:
        assert message in "; ".join(status.problems)


def test_a_version_without_migrators_is_a_problem(published: dict[str, Any]) -> None:
    published["groups"].pop("omphys.migrations")
    modules = Modules(_manifest("demo", 2))
    [status] = list_modules(modules, EntryPointModuleSchemas(modules)).statuses
    assert "must cover each step" in status.problems[0]


def test_the_manifest_refuses_a_version_below_one() -> None:
    with pytest.raises(InvariantViolationError, match="schema_version must be >= 1"):
        _manifest("demo", 0)


def test_a_step_that_fails_is_a_located_problem() -> None:
    def fail(document: MutableMapping[str, Any]) -> list[str]:
        raise KeyError("mesh")

    chain = MigrationChain("core", 2, (Migrator("core", 1, "breaks", fail),))
    with pytest.raises(MigrationError, match=r"from version 1 to 2 \(breaks\): KeyError"):
        chain.upgrade({"schema_version": 1})
