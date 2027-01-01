"""Release tooling: the list of published packages, their checks, version bump and build.

``PACKAGES`` below is the only list of what a release publishes to PyPI (ADR 0016, section 6).
The release workflow (``.github/workflows/release.yml``), the tests and the how-to all read it;
to publish a new module, add its folder here and a pending trusted publisher on PyPI for its
name (``docs/how-to/make-a-release.md``).

Usage (from the repository root)::

    uv run python scripts/release.py list              # folder and name of each package
    uv run python scripts/release.py check             # metadata and version consistency
    uv run python scripts/release.py check --tag v1.0.0  # ... and the tag matches the version
    uv run python scripts/release.py bump 0.2.0        # one version everywhere
    uv run python scripts/release.py bump 2.0.0rc1     # ... or a candidate for it
    uv run python scripts/release.py next-major        # 2.0.0 after any 1.x, and after 2.0.0rc1
    uv run python scripts/release.py build <out-dir>   # sdist and wheel of every package

All packages share one version (lockstep): one tag releases them together, and each module
requires the others from its own version on (``omphys>=1.1,<2`` in 1.1.0, ``omphys>=1.1.2,<2``
in 1.1.2): it may use what they gained in that very release. A candidate is written as PyPI writes
it, ``2.0.0rc1``, in the packages, the tag (``v2.0.0rc1``) and the names of the files. The FreeCAD
add-on is not on PyPI but follows the same version (``ADDON_VERSION_FILES``): its *Check Omphys
engine* warns when its major.minor differs from the engine's. Standard library only, so CI runs it
with ``uv run --no-project``.
"""

from __future__ import annotations

import argparse
import filecmp
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

# Published packages, by folder. The core comes first: the modules depend on it.
PACKAGES: tuple[str, ...] = (
    "core",
    "modules/heat",
    "modules/electric",
    "modules/solid",
    "modules/species",
    "modules/pde",
    "modules/multiphysics",
    "modules/bio",
    # Laminar flow (ADR 0033).
    "modules/flow",
    # Previews too. Their partners are optional, never in the image or the installers: PyBaMM and
    # Cantera (extras, ADRs 0065 and 0064), preCICE (from conda-forge, ADR 0053).
    "modules/battery",
    "modules/chemistry",
    "modules/cosim",
    # The engine runner of the FreeCAD add-on and the GUI (ADR 0036, section 5): standard
    # library only, it depends on no other package.
    "runner",
    # The desktop GUI (ADR 0036): same version as the others, beta since the results view
    # (milestone M2). It depends on the core and runner.
    "gui",
)

# Not on PyPI (FreeCAD's Addon Manager installs it), but in lockstep with the packages: the
# add-on writes the model file the engine reads, and *Check Omphys engine* compares the two
# versions (ADR 0030, section 3.4). Each file and the pattern whose group 2 is the version.
ADDON_VERSION_FILES: tuple[tuple[str, str], ...] = (
    ("integrations/freecad_workbench/pyproject.toml", r'(?m)^(version = ")([^"]*)(")'),
    (
        "integrations/freecad_workbench/omphys_freecad/__init__.py",
        r'(?m)^(__version__ = ")([^"]*)(")',
    ),
    ("package.xml", r"(<version>)([^<]*)(</version>)"),
)
# The branch that FreeCAD's Addon Manager installs the add-on from: the last final version, never
# a candidate nor the main branch. The author moves it after a release is published (the how-to).
ADDON_BRANCH = "stable"

LICENSE = "BSD-3-Clause"
PRIVATE_CLASSIFIER = "Private :: Do Not Upload"
REQUIRED_URLS = ("Homepage", "Documentation", "Source", "Issues", "Changelog")
CITATION = ROOT / "CITATION.cff"

# PEP 440 in its normal form, which the wheels have in their names: with "2.0.0-rc1" the tag and
# the files would not have the same text. conda orders it well too.
RE_VERSION = re.compile(r"\d+\.\d+\.\d+(rc[1-9]\d*)?")
RE_TAG = re.compile(rf"v({RE_VERSION.pattern})")
# A Markdown link or image whose target is a path, not a URL or an anchor: broken on PyPI.
RE_RELATIVE_LINK = re.compile(r"\]\((?!https?://|#|mailto:)([^)\s]+)\)")
RE_INTERNAL_DEP = re.compile(r"^(omphys(?:-[a-z]+)?)(.*)$")


@dataclass(frozen=True, slots=True)
class Package:
    """A published package: its folder and the ``[project]`` table of its ``pyproject.toml``."""

    folder: str
    project: dict[str, Any]

    @property
    def name(self) -> str:
        """Distribution name (``omphys-heat``)."""
        return str(self.project["name"])

    @property
    def version(self) -> str:
        """Version string."""
        return str(self.project["version"])

    @property
    def path(self) -> Path:
        """Absolute path of the package folder."""
        return ROOT / self.folder

    @property
    def manifest(self) -> Path | None:
        """Module manifest file (``src/omphys_<name>/manifest.py``); ``None`` for the core."""
        candidate = self.path / "src" / self.name.replace("-", "_") / "manifest.py"
        return candidate if candidate.is_file() else None


def load(folder: str) -> Package:
    """Read the package in ``folder`` (relative to the repository root)."""
    with (ROOT / folder / "pyproject.toml").open("rb") as stream:
        return Package(folder, tomllib.load(stream)["project"])


def packages() -> list[Package]:
    """Every published package, in ``PACKAGES`` order."""
    return [load(folder) for folder in PACKAGES]


def is_candidate(version: str) -> bool:
    """Whether a version is a candidate for a release (``2.0.0rc1``)."""
    return "rc" in version


def final_version(version: str) -> str:
    """Return the version without the number of a candidate: 2.0.0 for ``2.0.0rc1``."""
    return version.partition("rc")[0]


def next_major(version: str) -> str:
    """Return the next version that may break compatibility, after a final one or a candidate."""
    if is_candidate(version):
        return final_version(version)
    return f"{int(version.partition('.')[0]) + 1}.0.0"


def compatible_range(version: str) -> str:
    """Return the range a package of ``version`` requires of the others.

    From its own version, the oldest one it was tested with, to the next release that may
    break compatibility (ADR 0016; in 0.x a minor release may): ``0.1.3`` gives
    ``>=0.1.3,<0.2``, ``1.4.0`` gives ``>=1.4,<2``. A candidate is named whole, ``2.0.0rc1`` gives
    ``>=2.0.0rc1,<3``: it comes before 2.0, and pip takes a candidate where one is named.
    """
    major, minor, patch = (int(part) for part in final_version(version).split("."))
    oldest = f"{major}.{minor}.{patch}" if patch else f"{major}.{minor}"
    if is_candidate(version):
        oldest = version
    return f">={oldest},<0.{minor + 1}" if major == 0 else f">={oldest},<{major + 1}"


def accepted_ranges(version: str, *, releasing: bool) -> tuple[str, ...]:
    """Return the ranges ``check`` accepts, the right one first.

    Between releases also the one from the start of the series, which 1.0.1 was published
    with: ``bump`` writes the right one, and a tag without it is refused.
    """
    expected = compatible_range(version)
    if is_candidate(version):
        return (expected,)
    start = compatible_range(".".join((*version.split(".")[:2], "0")))
    return (expected,) if releasing else tuple(dict.fromkeys((expected, start)))


def current_range() -> str:
    """Return the range the published packages require of each other now."""
    names = {package.name for package in packages()}
    for package in packages():
        for dependency in package.project.get("dependencies", []):
            match = RE_INTERNAL_DEP.match(dependency.replace(" ", ""))
            if match and match.group(1) in names:
                return match.group(2)
    msg = "no published package requires another"
    raise ValueError(msg)


def workspace_members() -> list[str]:
    """Folders of the uv workspace members, from the root ``pyproject.toml``."""
    with (ROOT / "pyproject.toml").open("rb") as stream:
        members = tomllib.load(stream)["tool"]["uv"]["workspace"]["members"]
    return [str(member) for member in members]


def unpublished() -> list[Package]:
    """Workspace members that no release publishes yet.

    Their ranges follow the releases like the others: they are tested only with the core of the
    repository, and may use what it gained since the last release.
    """
    return [load(member) for member in workspace_members() if member not in PACKAGES]


# ----------------------------------------------------------------------------------------- checks
def check_package(package: Package, version: str, *, releasing: bool = False) -> list[str]:
    """Problems with one package's metadata, files and pins; ``version`` is the shared one."""
    problems: list[str] = []
    where = package.folder
    project = package.project
    if package.version != version:
        problems.append(f"{where}: version {package.version}, the others have {version}")
    for key in ("description", "readme", "requires-python", "authors", "keywords"):
        if not project.get(key):
            problems.append(f"{where}: [project] lacks {key!r}")
    if project.get("license") != LICENSE:
        problems.append(f"{where}: license must be {LICENSE!r}")
    if "LICENSE" not in project.get("license-files", []):
        problems.append(f"{where}: license-files must list 'LICENSE'")
    license_file = package.path / "LICENSE"
    same = license_file.is_file() and filecmp.cmp(license_file, ROOT / "LICENSE", shallow=False)
    if not same:
        problems.append(f"{where}: LICENSE must be a copy of the repository's LICENSE")
    classifiers = project.get("classifiers", [])
    if PRIVATE_CLASSIFIER in classifiers:
        problems.append(f"{where}: published package marked {PRIVATE_CLASSIFIER!r}")
    if not any(c.startswith("Programming Language :: Python :: 3.") for c in classifiers):
        problems.append(f"{where}: classifiers lack the supported Python versions")
    missing_urls = [key for key in REQUIRED_URLS if key not in project.get("urls", {})]
    if missing_urls:
        problems.append(f"{where}: [project.urls] lacks {', '.join(missing_urls)}")
    readme = package.path / str(project.get("readme", "README.md"))
    if readme.is_file():
        for target in RE_RELATIVE_LINK.findall(readme.read_text(encoding="utf-8")):
            problems.append(f"{where}: README link {target!r} is relative (broken on PyPI)")
    problems.extend(check_ranges(package, version, releasing=releasing))
    manifest = package.manifest
    if manifest is not None and f'version="{version}"' not in manifest.read_text(encoding="utf-8"):
        problems.append(f"{where}: manifest.py version differs from {version}")
    return problems


def check_ranges(package: Package, version: str, *, releasing: bool) -> list[str]:
    """Problems with the versions of the published packages that one package accepts."""
    problems: list[str] = []
    where = package.folder
    names = {load(folder).name for folder in PACKAGES}
    ranges = accepted_ranges(version, releasing=releasing)
    for dependency in package.project.get("dependencies", []):
        match = RE_INTERNAL_DEP.match(dependency.replace(" ", ""))
        if match and match.group(1) in names and match.group(2) not in ranges:
            wanted = f"{match.group(1)}{ranges[0]}"
            problems.append(f"{where}: dependency {dependency!r} must be {wanted} (run bump)")
    manifest = package.manifest
    if manifest is not None:
        text = manifest.read_text(encoding="utf-8")
        if not any(f'core_compatibility="{accepted}"' in text for accepted in ranges):
            problems.append(
                f"{where}: manifest.py core_compatibility must be {ranges[0]!r} (run bump)"
            )
    return problems


def check_addon(version: str) -> list[str]:
    """Problems with the FreeCAD add-on: its branch, and ``version`` in every file."""
    problems: list[str] = []
    for relative, pattern in ADDON_VERSION_FILES:
        match = re.search(pattern, (ROOT / relative).read_text(encoding="utf-8"))
        if match is None:
            problems.append(f"{relative}: no version found")
        elif match.group(2) != version:
            problems.append(
                f"{relative}: FreeCAD add-on version {match.group(2)}, the packages have "
                f"{version} (run scripts/release.py bump)"
            )
    repository = f'<url type="repository" branch="{ADDON_BRANCH}">'
    if repository not in (ROOT / "package.xml").read_text(encoding="utf-8"):
        problems.append(f"package.xml: the repository's branch must be {ADDON_BRANCH!r}")
    return problems


def check(tag: str | None = None) -> list[str]:
    """Every problem that would make a release fail or publish something wrong."""
    found = packages()
    version = found[0].version
    problems: list[str] = []
    if not RE_VERSION.fullmatch(version):
        problems.append(f"core: version {version!r} is not X.Y.Z or X.Y.ZrcN")
    if tag is not None:
        match = RE_TAG.fullmatch(tag)
        if match is None:
            problems.append(f"tag {tag!r} is not vX.Y.Z or vX.Y.ZrcN")
        elif match.group(1) != version:
            problems.append(f"tag {tag} does not match the packages' version {version}")
    for package in found:
        problems.extend(check_package(package, version, releasing=tag is not None))
    if tag is not None:
        for package in unpublished():
            problems.extend(check_ranges(package, version, releasing=True))
    members = workspace_members()
    for folder in PACKAGES:
        if folder not in members:
            problems.append(f"{folder}: listed in PACKAGES but not a uv workspace member")
    for member in members:
        if member in PACKAGES:
            continue
        classifiers = load(member).project.get("classifiers", [])
        if PRIVATE_CLASSIFIER not in classifiers:
            problems.append(
                f"{member}: workspace member neither in scripts/release.py PACKAGES nor marked "
                f"{PRIVATE_CLASSIFIER!r}"
            )
    problems.extend(check_addon(version))
    if f'version: "{version}"' not in CITATION.read_text(encoding="utf-8"):
        problems.append(f"CITATION.cff: version differs from {version}")
    return problems


# ------------------------------------------------------------------------------------------ bump
def bump(version: str) -> list[Path]:
    """Write ``version`` in every package, its pins, the manifests, the add-on and CITATION.cff.

    The members that are not published keep their version and get the new ranges.
    """
    if not RE_VERSION.fullmatch(version):
        msg = f"version {version!r} is not X.Y.Z or X.Y.ZrcN"
        raise ValueError(msg)
    names = "|".join(re.escape(load(folder).name) for folder in PACKAGES)
    pin = re.compile(rf'"({names})\s*[<>=!~][^"]*"')
    expected = compatible_range(version)
    changed: list[Path] = []

    def rewrite(path: Path, *edits: tuple[re.Pattern[str], str]) -> None:
        text = path.read_text(encoding="utf-8")
        new = text
        for pattern, replacement in edits:
            new = pattern.sub(replacement, new)
        if new != text:
            path.write_text(new, encoding="utf-8", newline="\n")
            changed.append(path)

    for package in packages():
        rewrite(
            package.path / "pyproject.toml",
            (re.compile(r'(?m)^version = "[^"]*"'), f'version = "{version}"'),
            (pin, rf'"\1{expected}"'),
        )
        if package.manifest is not None:
            rewrite(
                package.manifest,
                (re.compile(r'version="[^"]*"'), f'version="{version}"'),
                (re.compile(r'core_compatibility="[^"]*"'), f'core_compatibility="{expected}"'),
            )
    for package in unpublished():
        rewrite(package.path / "pyproject.toml", (pin, rf'"\1{expected}"'))
        if package.manifest is not None:
            rewrite(
                package.manifest,
                (re.compile(r'core_compatibility="[^"]*"'), f'core_compatibility="{expected}"'),
            )
    for relative, pattern in ADDON_VERSION_FILES:
        rewrite(ROOT / relative, (re.compile(pattern), rf"\g<1>{version}\g<3>"))
    rewrite(CITATION, (re.compile(r'(?m)^version: "[^"]*"'), f'version: "{version}"'))
    return changed


# ----------------------------------------------------------------------------------------- build
def expected_files(package: Package) -> tuple[str, str]:
    """File names of the sdist and the wheel of ``package`` (PEP 625 and PEP 427 names)."""
    stem = f"{package.name.replace('-', '_')}-{package.version}"
    return f"{stem}.tar.gz", f"{stem}-py3-none-any.whl"


def build(out_dir: Path) -> int:
    """Build the sdist and wheel of every package into ``out_dir`` and check they are all there.

    ``--no-sources`` builds each package as PyPI users will install it, without the workspace's
    path sources.
    """
    for package in packages():
        command = ["uv", "build", "--package", package.name, "--no-sources", "--out-dir"]
        result = subprocess.run([*command, str(out_dir)], cwd=ROOT, check=False)
        if result.returncode != 0:
            print(f"build of {package.name} failed", file=sys.stderr)
            return result.returncode
    expected = {name for package in packages() for name in expected_files(package)}
    present = {path.name for path in out_dir.iterdir() if path.suffix in {".gz", ".whl"}}
    if present != expected:
        print(f"missing: {sorted(expected - present)}; extra: {sorted(present - expected)}")
        return 1
    print(f"{len(present)} distributions in {out_dir}")
    return 0


# ------------------------------------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    """Run the command named in ``argv``."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="folder and name of each published package")
    commands.add_parser("next-major", help="the next version that may break compatibility")
    check_parser = commands.add_parser("check", help="metadata and version consistency")
    check_parser.add_argument(
        "--tag", help="release tag (vX.Y.Z or vX.Y.ZrcN) that must match the version"
    )
    bump_parser = commands.add_parser("bump", help="write one version everywhere")
    bump_parser.add_argument("version")
    build_parser = commands.add_parser("build", help="sdist and wheel of every package")
    build_parser.add_argument("out_dir", type=Path)
    args = parser.parse_args(argv)

    if args.command == "list":
        for package in packages():
            print(f"{package.folder}\t{package.name}")
        return 0
    if args.command == "next-major":
        print(next_major(packages()[0].version))
        return 0
    if args.command == "check":
        problems = check(args.tag)
        for problem in problems:
            print(f"::error::{problem}" if args.tag else problem)
        if not problems:
            print(f"{len(PACKAGES)} packages ready, version {packages()[0].version}")
        return 1 if problems else 0
    if args.command == "bump":
        for path in bump(args.version):
            print(path.relative_to(ROOT).as_posix())
        return 0
    return build(args.out_dir)


if __name__ == "__main__":
    sys.exit(main())
