"""The installed packages are read once per process, and again when the path changes."""

from __future__ import annotations

from importlib import metadata
from pathlib import Path

import pytest

from omphys.infrastructure.fenicsx.backend import load_formulation
from omphys.infrastructure.plugins import installed
from omphys.infrastructure.plugins.physics_catalog import EntryPointPhysicsCatalog


def test_the_packages_are_read_once(monkeypatch: pytest.MonkeyPatch) -> None:
    read = metadata.entry_points
    reads = []

    def counted() -> metadata.EntryPoints:
        reads.append(1)
        return read()

    monkeypatch.setattr(installed.metadata, "entry_points", counted)
    installed._installed.cache_clear()
    for _ in range(3):
        load_formulation("heat_transfer")
        EntryPointPhysicsCatalog().get("heat_transfer")
    assert len(reads) == 1


def test_the_groups_are_those_of_importlib() -> None:
    for group in ("omphys.physics", "omphys.fenicsx", "omphys.none"):
        assert set(installed.entry_points(group=group)) == set(metadata.entry_points(group=group))


def test_a_package_on_a_new_path_is_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert not installed.entry_points(group="omphys.test_group")
    info = tmp_path / "omphys_fake-1.0.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: omphys-fake\nVersion: 1.0.0\n")
    (info / "entry_points.txt").write_text("[omphys.test_group]\nthing = omphys_fake:THING\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    assert installed.entry_points(group="omphys.test_group").names == {"thing"}
