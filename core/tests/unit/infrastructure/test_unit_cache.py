"""The unit registry read from disk: same units, and never a reason to fail."""

from __future__ import annotations

from pathlib import Path

import pint
import pytest
from flexcache import DiskCache

from omphys.infrastructure.io import unit_cache
from omphys.infrastructure.io.unit_cache import CACHE_VARIABLE, cached_registry, unit_cache_folder

UNITS = ("mm", "degC", "W/(m*K)", "mS/cm", "kcal/hour", "psi", "eV", "lbf*ft", "rpm", "")


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(CACHE_VARIABLE, str(tmp_path / "cache"))
    found = unit_cache_folder()
    assert found is not None
    return found


def _in_si(registry: pint.UnitRegistry) -> list[str]:  # type: ignore[type-arg,unused-ignore]
    return [f"{registry.Quantity(3.7, unit).to_base_units():~C}" for unit in UNITS]


def test_the_cache_is_written_then_read(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first = cached_registry()
    assert list(folder.glob("*.pickle"))
    assert [p.name for p in folder.parent.iterdir()] == [folder.name]  # no staging folder left

    def refuse(*_: object, **__: object) -> None:
        pytest.fail("the registry was built again")

    monkeypatch.setattr(unit_cache, "_build", refuse)
    monkeypatch.setattr(DiskCache, "rawsave", refuse)
    second = cached_registry()
    assert _in_si(first) == _in_si(second) == _in_si(pint.UnitRegistry())
    with pytest.raises(pint.UndefinedUnitError):
        second.Quantity(1, "no_such_unit")


@pytest.mark.parametrize("damage", [b"", b"not a pickle"])
def test_a_damaged_cache_is_written_again(folder: Path, damage: bytes) -> None:
    cached_registry()
    for path in folder.glob("*.pickle"):
        path.write_bytes(damage)
    assert _in_si(cached_registry()) == _in_si(pint.UnitRegistry())
    assert all(p.read_bytes() != damage for p in folder.glob("*.pickle"))


def test_a_cache_written_meanwhile_by_another_process_is_kept(folder: Path) -> None:
    cached_registry()
    before = {p.name: p.stat().st_mtime_ns for p in folder.iterdir()}
    assert _in_si(unit_cache._build(folder)) == _in_si(pint.UnitRegistry())
    assert {p.name: p.stat().st_mtime_ns for p in folder.iterdir()} == before
    assert [p.name for p in folder.parent.iterdir()] == [folder.name]


def test_a_folder_that_cannot_be_written_still_gives_the_registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "file").write_text("", encoding="utf-8")
    monkeypatch.setenv(CACHE_VARIABLE, str(tmp_path / "file"))
    assert _in_si(cached_registry()) == _in_si(pint.UnitRegistry())


def test_a_disk_that_fills_up_still_gives_the_registry(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_: object, **__: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(DiskCache, "rawsave", full)
    assert _in_si(cached_registry()) == _in_si(pint.UnitRegistry())
    assert not folder.exists()


def test_the_cache_can_be_turned_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CACHE_VARIABLE, "off")
    monkeypatch.chdir(tmp_path)
    assert unit_cache_folder() is None
    assert cached_registry().cache_folder is None
    assert not list(tmp_path.iterdir())


def test_by_default_the_folder_is_in_the_users_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(CACHE_VARIABLE, raising=False)
    folder = unit_cache_folder()
    assert folder is not None
    assert "omphys" in folder.parts
    assert pint.__version__ in folder.name


def test_without_a_home_the_registry_is_built(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_home() -> None:
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(unit_cache, "unit_cache_folder", no_home)
    assert cached_registry().cache_folder is None
