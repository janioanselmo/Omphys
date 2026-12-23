from importlib.metadata import EntryPoint
from typing import Any

import pytest

from omphys.domain.physics import FieldVariable, PhysicsInterface
from omphys.domain.shared import Identifier, UnknownEntityError
from omphys.infrastructure.plugins import physics_catalog
from omphys.infrastructure.plugins.physics_catalog import EntryPointPhysicsCatalog

GOOD = PhysicsInterface(Identifier("good"), (FieldVariable(Identifier("u"), ""),))
NOT_AN_INTERFACE = object()


@pytest.fixture
def catalog(monkeypatch: pytest.MonkeyPatch) -> EntryPointPhysicsCatalog:
    module = __name__
    eps = [
        EntryPoint("good", f"{module}:GOOD", "test.physics"),
        EntryPoint("renamed", f"{module}:GOOD", "test.physics"),
        EntryPoint("wrong_type", f"{module}:NOT_AN_INTERFACE", "test.physics"),
        EntryPoint("broken", "no_such_module_xyz:THING", "test.physics"),
    ]

    def fake_entry_points(group: str) -> list[EntryPoint]:
        return eps if group == "test.physics" else []

    monkeypatch.setattr(physics_catalog, "entry_points", fake_entry_points)
    return EntryPointPhysicsCatalog(group="test.physics")


def test_names(catalog: EntryPointPhysicsCatalog) -> None:
    assert catalog.names() == ("broken", "good", "renamed", "wrong_type")


def test_get(catalog: EntryPointPhysicsCatalog) -> None:
    assert catalog.get("good") is GOOD


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("missing", "unknown physics type 'missing'; installed: broken, good"),
        ("renamed", "points to physics good; the names must match"),
        ("wrong_type", "does not point to a PhysicsInterface"),
        ("broken", "failed to load"),
    ],
)
def test_problems(catalog: EntryPointPhysicsCatalog, name: str, message: str) -> None:
    with pytest.raises(UnknownEntityError, match=message):
        catalog.get(name)


def test_real_catalog_has_heat_transfer() -> None:
    real: Any = EntryPointPhysicsCatalog()
    assert "heat_transfer" in real.names()


def test_a_catalog_reads_the_entry_points_once(monkeypatch: pytest.MonkeyPatch) -> None:
    searches = []

    def search(group: str) -> list[object]:
        searches.append(group)
        return []

    monkeypatch.setattr(physics_catalog, "entry_points", search)
    catalog = EntryPointPhysicsCatalog()
    assert searches == []
    for _ in range(2):
        with pytest.raises(UnknownEntityError):
            catalog.get("heat_transfer")
    assert searches == [catalog._group]
