"""Package versions and commits recorded in the run manifest (RNF-02)."""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Iterable
from importlib.metadata import Distribution
from os import PathLike
from pathlib import Path
from typing import Any

import pytest

import omphys
from omphys.infrastructure.plugins.provenance import (
    PackageProvenance,
    checkout_commit,
    package_entry,
)


class FakeDistribution(Distribution):
    """A distribution with a name, a version and an optional ``direct_url.json``."""

    def __init__(self, name: str, version: str, direct_url: dict[str, Any] | None = None) -> None:
        self._files = {"METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"}
        if direct_url is not None:
            self._files["direct_url.json"] = json.dumps(direct_url)

    def read_text(self, filename: str) -> str | None:
        return self._files.get(filename)

    def locate_file(self, path: str | PathLike[str]) -> Path:
        return Path(path)


def _no_checkout(folder: Path) -> None:
    return None


def test_entry_has_the_installed_version() -> None:
    entry = package_entry(FakeDistribution("omphys-x", "1.2.3"), "omphys", commit_of=_no_checkout)
    assert entry == {"distribution": "omphys-x", "version": "1.2.3"}


def test_commit_of_a_checkout_is_recorded_with_dirty() -> None:
    entry = package_entry(
        FakeDistribution("omphys", "1.0.1"),
        "omphys",
        commit_of=lambda folder: ("a" * 40, True),
    )
    assert entry["commit"] == "a" * 40
    assert entry["dirty"] is True
    assert entry["source"] == "checkout"


def test_commit_of_a_git_install_comes_from_direct_url() -> None:
    vcs = {"vcs": "git", "commit_id": "b" * 40}
    direct = {"url": "https://example.org/x.git", "vcs_info": vcs}
    entry = package_entry(
        FakeDistribution("omphys", "1.0.1", direct), "omphys", commit_of=_no_checkout
    )
    assert entry["commit"] == "b" * 40
    assert entry["source"] == "vcs"
    assert "dirty" not in entry


def test_broken_direct_url_is_ignored() -> None:
    distribution = FakeDistribution("omphys", "1.0.1")
    distribution._files["direct_url.json"] = "{not json"
    entry = package_entry(distribution, "omphys", commit_of=_no_checkout)
    assert entry == {"distribution": "omphys", "version": "1.0.1"}


def test_unknown_package_has_no_commit() -> None:
    entry = package_entry(FakeDistribution("omphys", "1.0.1"), "no_such_package_omphys_test")
    assert entry == {"distribution": "omphys", "version": "1.0.1"}


def test_folder_outside_git_gives_no_commit(tmp_path: Path) -> None:
    assert checkout_commit(tmp_path) is None


def test_site_packages_is_never_asked_to_git(tmp_path: Path) -> None:
    assert checkout_commit(tmp_path / "lib" / "site-packages" / "omphys") is None


def _git(folder: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True)


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_commit_and_dirty_of_a_real_checkout(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    source = tmp_path / "pkg.py"
    source.write_text("x = 1\n", encoding="utf-8")
    _git(tmp_path, "add", "pkg.py")
    _git(
        tmp_path,
        "-c",
        "user.name=test",
        "-c",
        "user.email=test@example.org",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-q",
        "-m",
        "init",
    )
    found = checkout_commit(tmp_path)
    assert found is not None
    commit, dirty = found
    assert len(commit) == 40
    assert dirty is False
    source.write_text("x = 2\n", encoding="utf-8")
    checkout_commit.cache_clear()
    assert checkout_commit(tmp_path) == (commit, True)


def _names(entries: Iterable[dict[str, Any]]) -> list[str]:
    return [entry["distribution"] for entry in entries]


def test_installed_core_and_used_modules_are_described() -> None:
    described = PackageProvenance().describe(["heat_transfer"], [])
    assert described["core"]["distribution"] == "omphys"
    assert described["core"]["version"] == omphys.__version__
    [heat] = described["modules"]
    assert heat["distribution"] == "omphys-heat"
    assert heat["provides"] == ["heat_transfer"]


def test_unused_and_unknown_types_add_no_module() -> None:
    assert PackageProvenance().describe(["no_such_physics"], ["no_such_coupling"])["modules"] == []
