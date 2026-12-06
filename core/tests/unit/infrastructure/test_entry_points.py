from dataclasses import dataclass
from typing import Any

import pytest

from omphys.domain.modules import ModuleKind, ModuleManifest
from omphys.infrastructure.plugins import entry_points as ep_module
from omphys.infrastructure.plugins.entry_points import EntryPointModuleSource

GOOD = ModuleManifest(
    name="heat", version="0.1.0", kind=ModuleKind.PHYSICS, core_compatibility=">=0.1,<0.2"
)


@dataclass
class FakeEntryPoint:
    name: str
    value: str
    target: Any

    def load(self) -> Any:
        if isinstance(self.target, Exception):
            raise self.target
        return self.target


def install(monkeypatch: pytest.MonkeyPatch, *eps: FakeEntryPoint) -> None:
    monkeypatch.setattr(ep_module, "entry_points", lambda group: list(eps))


def test_loads_compatible_manifest(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, FakeEntryPoint("heat", "pkg.manifest:MANIFEST", GOOD))
    (found,) = EntryPointModuleSource("0.1.5").discover()
    assert found.manifest is GOOD
    assert found.problems == ()
    assert found.origin == "heat = pkg.manifest:MANIFEST"


def test_reports_incompatible_core(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, FakeEntryPoint("heat", "x:y", GOOD))
    (found,) = EntryPointModuleSource("0.2.0").discover()
    assert found.manifest is GOOD
    assert "requires core" in found.problems[0]


def test_reports_import_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, FakeEntryPoint("broken", "x:y", ImportError("no module named x")))
    (found,) = EntryPointModuleSource("0.1.0").discover()
    assert found.manifest is None
    assert "failed to load" in found.problems[0]


def test_reports_wrong_object(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, FakeEntryPoint("odd", "x:y", object()))
    (found,) = EntryPointModuleSource("0.1.0").discover()
    assert found.manifest is None
    assert "ModuleManifest" in found.problems[0]


def test_reports_invalid_specifier(monkeypatch: pytest.MonkeyPatch) -> None:
    bad = ModuleManifest(
        name="heat", version="0.1.0", kind=ModuleKind.PHYSICS, core_compatibility="newest"
    )
    install(monkeypatch, FakeEntryPoint("heat", "x:y", bad))
    (found,) = EntryPointModuleSource("0.1.0").discover()
    assert "invalid core_compatibility" in found.problems[0]
