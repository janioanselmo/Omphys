"""Tests of the release tooling: the published packages are consistent and ready to release."""

import importlib
import importlib.util
import re
import shutil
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


@pytest.fixture
def copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The files ``check`` and ``bump`` use, in a folder that can be changed."""
    files = ["pyproject.toml", "LICENSE", "CITATION.cff"]
    files += [relative for relative, _ in release.ADDON_VERSION_FILES]
    for folder in {*release.PACKAGES, *release.workspace_members()}:
        files += [f"{folder}/{name}" for name in ("pyproject.toml", "LICENSE", "README.md")]
    every = [*release.packages(), *release.unpublished()]
    files += [p.manifest.relative_to(release.ROOT) for p in every if p.manifest]
    for file in map(Path, files):
        if (release.ROOT / file).is_file():
            (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(release.ROOT / file, tmp_path / file)
    monkeypatch.setattr(release, "ROOT", tmp_path)
    monkeypatch.setattr(release, "CITATION", tmp_path / "CITATION.cff")
    return tmp_path


@pytest.mark.parametrize("version", ["1.0.2", "1.1.0", "2.0.0rc1", "2.0.0", "2.3.4"])
def test_a_bumped_version_can_be_released(copy: Path, version: str) -> None:
    release.bump(version)
    assert release.check(f"v{version}") == []
    assert release.current_range() == release.compatible_range(version)


def test_a_candidate_and_then_its_release(copy: Path) -> None:
    release.bump("2.0.0rc1")
    assert release.next_major(release.packages()[0].version) == "2.0.0"
    gui = copy / "gui/pyproject.toml"
    assert '"omphys>=2.0.0rc1,<3"' in gui.read_text(encoding="utf-8")
    assert release.check() == []
    assert release.check("v2.0.0") != []
    release.bump("2.0.0")
    texts = [path.read_text(encoding="utf-8") for path in copy.rglob("*") if path.is_file()]
    assert not [t for t in texts if "rc1" in t or re.search(r'omphys[a-z-]*>=[^"]*<2"', t)]


def test_the_ranges_admit_the_candidate_only_where_it_is_named() -> None:
    """What pip and the core do with them, by PEP 440."""
    specifiers = pytest.importorskip("packaging.specifiers")
    asked = {
        version: specifiers.SpecifierSet(release.compatible_range(version))
        for version in ("1.7.0", "2.0.0rc1", "2.0.0")
    }
    versions = ("1.7.0", "1.7.1", "2.0.0rc1", "2.0.0rc2", "2.0.0", "2.1.0", "3.0.0rc1")
    accepted = {
        of: [v for v in versions if ranges.contains(v, prereleases=True)]
        for of, ranges in asked.items()
    }
    assert accepted == {
        "1.7.0": ["1.7.0", "1.7.1"],
        "2.0.0rc1": ["2.0.0rc1", "2.0.0rc2", "2.0.0", "2.1.0"],
        "2.0.0": ["2.0.0", "2.1.0"],
    }


@pytest.mark.parametrize(
    "version", ["2.0", "2.0.0-rc1", "2.0.0rc", "2.0.0rc0", "v2.0.0", "2.0.0b1"]
)
def test_a_version_written_another_way_is_refused(copy: Path, version: str) -> None:
    with pytest.raises(ValueError, match="is not X"):
        release.bump(version)


def test_a_release_that_accepts_older_packages_is_refused(copy: Path) -> None:
    """The GUI of 1.0.2 may call what the core gained in 1.0.2: 1.0.1 must not satisfy it."""
    release.bump("1.0.2")
    for file in ("gui/pyproject.toml", "modules/heat/src/omphys_heat/manifest.py"):
        path = copy / file
        text = path.read_text(encoding="utf-8")
        assert ">=1.0.2,<2" in text
        path.write_text(text.replace(">=1.0.2,<2", ">=1.0,<2"), encoding="utf-8")
    problems = release.check("v1.0.2")
    assert len(problems) == 3
    assert any("must be omphys-runner>=1.0.2,<2" in p for p in problems)
    assert any("core_compatibility must be '>=1.0.2,<2'" in p for p in problems)


def test_the_unpublished_modules_require_the_new_core(
    copy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """They may use what the core gained since the last release: that one must not satisfy them."""
    # Take a published one out, as if it were new; those in development are there already.
    published = tuple(f for f in release.PACKAGES if f != "modules/battery")
    monkeypatch.setattr(release, "PACKAGES", published)
    path = copy / "modules/battery/pyproject.toml"
    text = path.read_text(encoding="utf-8")
    private = f'classifiers = [\n    "{release.PRIVATE_CLASSIFIER}",'
    path.write_text(text.replace("classifiers = [", private), encoding="utf-8")
    # The FreeCAD add-on, also unpublished, follows the version of the packages.
    modules = [p.folder for p in release.unpublished() if p.folder.startswith("modules/")]
    versions = {folder: release.load(folder).version for folder in modules}
    assert "modules/battery" in versions
    release.bump("1.9.0")
    for package in map(release.load, modules):
        assert package.version == versions[package.folder]
        assert "omphys>=1.9,<2" in package.project["dependencies"]
        assert 'core_compatibility=">=1.9,<2"' in package.manifest.read_text(encoding="utf-8")
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace('"omphys>=1.9,<2"', '"omphys>=1.2,<2"'), encoding="utf-8")
    [problem] = release.check("v1.9.0")
    assert "must be omphys>=1.9,<2" in problem


def test_tag_must_match_the_version() -> None:
    version = release.packages()[0].version
    assert not any("tag" in p for p in release.check(f"v{version}"))
    assert any("does not match" in p for p in release.check("v99.0.0"))
    assert any("is not vX.Y.Z" in p for p in release.check("99.0.0"))


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("0.1.0", ">=0.1,<0.2"),
        ("0.12.3", ">=0.12.3,<0.13"),
        ("1.4.0", ">=1.4,<2"),
        ("1.4.2", ">=1.4.2,<2"),
        ("2.0.0rc1", ">=2.0.0rc1,<3"),
        ("2.0.0", ">=2.0,<3"),
    ],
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
        assert module.MANIFEST.core_compatibility == release.current_range()


def test_no_package_writes_its_version_where_bump_does_not() -> None:
    """The manifest and the metadata hold it: a second copy would keep the old number."""
    for package in release.packages():
        for init in package.path.glob("src/*/__init__.py"):
            text = init.read_text(encoding="utf-8")
            assert not re.search(r'(?m)^__version__ = "', text), init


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


def test_the_addon_comes_from_the_branch_of_the_final_versions(copy: Path) -> None:
    """From ``main``, who uses the add-on would get that of a candidate."""
    package = copy / "package.xml"
    text = package.read_text(encoding="utf-8")
    package.write_text(text.replace('branch="stable"', 'branch="main"'), encoding="utf-8")
    assert release.check() == ["package.xml: the repository's branch must be 'stable'"]
