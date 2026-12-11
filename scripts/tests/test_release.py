"""Tests of the release tooling: the published packages are consistent and ready to release."""

import importlib
import importlib.util
import sys
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parent.parent / "release.py"
_SPEC = importlib.util.spec_from_file_location("omphys_release_tool", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
release = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = release
_SPEC.loader.exec_module(release)


def test_repository_is_ready_to_release() -> None:
    assert release.check() == []


def test_tag_must_match_the_version() -> None:
    version = release.packages()[0].version
    assert release.check(f"v{version}") == []
    assert any("does not match" in p for p in release.check("v99.0.0"))
    assert any("is not vX.Y.Z" in p for p in release.check("99.0.0"))


@pytest.mark.parametrize(
    ("version", "expected"),
    [("0.1.0", ">=0.1,<0.2"), ("0.12.3", ">=0.12,<0.13"), ("1.4.2", ">=1.4,<2")],
)
def test_compatible_range(version: str, expected: str) -> None:
    assert release.compatible_range(version) == expected


def test_core_comes_first_and_names_are_unique() -> None:
    names = [package.name for package in release.packages()]
    assert names[0] == "omphys"
    assert len(set(names)) == len(names)


def test_installed_manifests_match_the_packages() -> None:
    """The manifest the core reads at run time carries the package version and core range."""
    for package in release.packages():
        if package.manifest is None:
            continue
        module = importlib.import_module(package.name.replace("-", "_") + ".manifest")
        assert module.MANIFEST.version == package.version
        assert module.MANIFEST.core_compatibility == release.compatible_range(package.version)


def test_relative_readme_links_are_found() -> None:
    text = "[a](../docs/x.md) [b](https://x.org) [c](#anchor) ![d](img.png)"
    assert release.RE_RELATIVE_LINK.findall(text) == ["../docs/x.md", "img.png"]


def test_freecad_addon_follows_the_packages_version() -> None:
    """*Check Omphys engine* warns on a major.minor mismatch: the add-on moves with the engine."""
    version = release.packages()[0].version
    assert release.check_addon(version) == []
    problems = release.check_addon("99.0.0")
    assert len(problems) == len(release.ADDON_VERSION_FILES)
    assert all("FreeCAD add-on version" in problem for problem in problems)
