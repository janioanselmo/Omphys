"""Known flaws in the locked packages: what ``conda-lock.yml`` gives to OSV-Scanner (ADR 0016).

OSV-Scanner reads ``uv.lock`` by itself. It does not read ``conda-lock.yml``, and the OSV database
has no conda packages, so this script says what each one is::

    python scripts/dependency_scan.py prepare build/osv-scanner.json
    osv-scanner scan source --config osv-scanner.toml --format json \
        --output-file build/found.json -L uv.lock -L osv-scanner:build/osv-scanner.json
    python scripts/dependency_scan.py check build/found.json

- A Python package is looked up by its name on PyPI.
- A library in C or C++ is looked up by the commit of its release (:data:`LIBRARIES`), which
  ``git ls-remote`` gives. A release without its tag is an error: the scanner would find nothing.
- The others are listed as not covered: programs that build, small libraries, those without a tag.

A flaw that conda-forge corrected with a patch, keeping the version, is still reported.

``check`` fails on a flaw of high or critical severity, or on an exception of ``osv-scanner.toml``
without its reason or its date. The scanner itself leaves out what an exception covers, until its
date. A flaw without a severity is shown, and does not fail.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
HIGH = 7.0
"""CVSS score from which a flaw is of high severity."""

SEVERITIES = {"low": 0.1, "medium": 4.0, "moderate": 4.0, "high": HIGH, "critical": 9.0}
"""Lowest CVSS score of each severity, for the records without a score."""

PYPI_NAMES = {
    "matplotlib-base": "matplotlib",
    "msgpack-python": "msgpack",
    "python-gmsh": "gmsh",
    "vtk-base": "vtk",
}
"""Names on PyPI of the conda packages that have another one there."""

LIBRARIES: dict[str, tuple[str, str]] = {
    "brotli": ("google/brotli", "v{v}"),
    "bzip2": ("libarchive/bzip2", "bzip2-{v}"),
    "c-ares": ("c-ares/c-ares", "v{v}"),
    "c-blosc2": ("Blosc/c-blosc2", "v{v}"),
    "blosc": ("Blosc/c-blosc", "v{v}"),
    "dbus": ("https://gitlab.freedesktop.org/dbus/dbus", "dbus-{v}"),
    "freetype": ("freetype/freetype", "VER-{v-}"),
    "harfbuzz": ("harfbuzz/harfbuzz", "{v}"),
    "hdf5": ("HDFGroup/hdf5", "hdf5_{v}"),
    "icu": ("unicode-org/icu", "release-{v}"),
    "jasper": ("jasper-software/jasper", "version-{v}"),
    "krb5": ("krb5/krb5", "krb5-{v}-final"),
    "libcups": ("OpenPrinting/cups", "v{v}"),
    "libcurl": ("curl/curl", "curl-{v_}"),
    "libexpat": ("libexpat/libexpat", "R_{v_}"),
    "libglib": ("https://gitlab.gnome.org/GNOME/glib", "{v}"),
    "libharu": ("libharu/libharu", "v{v}"),
    "libjpeg-turbo": ("libjpeg-turbo/libjpeg-turbo", "{v}"),
    "liblzma": ("tukaani-project/xz", "v{v}"),
    "libnetcdf": ("Unidata/netcdf-c", "v{v}"),
    "libnghttp2": ("nghttp2/nghttp2", "v{v}"),
    "libpng": ("pnggroup/libpng", "v{v}"),
    "libpq": ("postgres/postgres", "REL_{v_}"),
    "libraw": ("LibRaw/LibRaw", "{v}"),
    "libsqlite": ("sqlite/sqlite", "version-{v}"),
    "libssh2": ("libssh2/libssh2", "libssh2-{v}"),
    "libtiff": ("https://gitlab.com/libtiff/libtiff", "v{v}"),
    "libwebp-base": ("webmproject/libwebp", "v{v}"),
    "libxml2": ("https://gitlab.gnome.org/GNOME/libxml2", "v{v}"),
    "libzip": ("nih-at/libzip", "v{v}"),
    "libzlib": ("madler/zlib", "v{v}"),
    "lz4-c": ("lz4/lz4", "v{v}"),
    "mpich": ("pmodels/mpich", "v{v}"),
    "occt": ("Open-Cascade-SAS/OCCT", "V{v_}"),
    "openexr": ("AcademySoftwareFoundation/openexr", "v{v}"),
    "openjpeg": ("uclouvain/openjpeg", "v{v}"),
    "openssl": ("openssl/openssl", "openssl-{v}"),
    "pcre2": ("PCRE2Project/pcre2", "pcre2-{v}"),
    "proj": ("OSGeo/PROJ", "{v}"),
    "pugixml": ("zeux/pugixml", "v{v}"),
    "python": ("python/cpython", "v{v}"),
    "snappy": ("google/snappy", "{v}"),
    "tinyxml2": ("leethomason/tinyxml2", "{v}"),
    "ucx": ("openucx/ucx", "v{v}"),
    "yaml": ("yaml/libyaml", "{v}"),
    "zeromq": ("zeromq/libzmq", "v{v}"),
    "zlib-ng": ("zlib-ng/zlib-ng", "{v}"),
    "zstd": ("facebook/zstd", "v{v}"),
}
"""Repository and tag of the C and C++ libraries that read files or talk to a network.

The repository is on GitHub when it has no host. ``{v}`` is the version, and ``{v_}`` and
``{v-}`` are the version with underlines or dashes for its dots.
"""


class ScanError(RuntimeError):
    """The scan cannot be trusted: something it needs is missing."""


def locked(lock: Mapping[str, Any]) -> dict[tuple[str, str], bool]:
    """Return the packages of a conda lock, name and version, with whether each needs Python."""
    found: dict[tuple[str, str], bool] = {}
    for package in lock["package"]:
        key = (str(package["name"]), str(package["version"]))
        needs = set(package.get("dependencies") or ())
        found[key] = found.get(key, False) or bool(needs & {"python", "python_abi"})
    return found


def tag_of(name: str, version: str) -> tuple[str, str]:
    """Return the repository and the tag of a release of a library."""
    repository, form = LIBRARIES[name]
    tag = form.replace("{v}", version)
    tag = tag.replace("{v_}", version.replace(".", "_")).replace("{v-}", version.replace(".", "-"))
    return repository if "://" in repository else f"https://github.com/{repository}", tag


def remote_commit(repository: str, tag: str) -> str | None:
    """Return the commit of a tag, asked of its repository; ``None`` without that tag.

    Raises
    ------
    ScanError
        If the repository does not answer.
    """
    names = (f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}")
    done = subprocess.run(
        ["git", "ls-remote", repository, *names],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if done.returncode:
        msg = f"cannot ask {repository} for its tags: {done.stderr.strip()}"
        raise ScanError(msg)
    lines = (line.split("\t") for line in done.stdout.splitlines())
    commits = {name: commit for commit, name in lines}
    return commits.get(names[1]) or commits.get(names[0])  # the first one: an annotated tag


def scanner_input(
    lock: Mapping[str, Any], commit: Callable[[str, str], str | None] = remote_commit
) -> tuple[dict[str, Any], list[str]]:
    """Return the packages of a conda lock as OSV-Scanner reads them, and those not covered.

    Raises
    ------
    ScanError
        If a release has no such tag.
    """
    packages: list[dict[str, Any]] = []
    others: list[str] = []
    every = sorted(locked(lock).items())
    releases = {key: tag_of(*key) for key, _ in every if key[0] in LIBRARIES}
    with ThreadPoolExecutor(8) as pool:
        found_commits = pool.map(lambda release: commit(*release), releases.values())
        commits = dict(zip(releases, found_commits, strict=True))
    for (name, version), python in every:
        if name in LIBRARIES:
            repository, tag = releases[name, version]
            found = commits[name, version]
            if found is None:
                msg = f"{name} {version}: {repository} has no tag {tag}; correct LIBRARIES"
                raise ScanError(msg)
            packages.append({"package": {"name": name, "version": version, "commit": found}})
        elif python:
            known = PYPI_NAMES.get(name, name)
            entry = {"name": known, "version": version, "ecosystem": "PyPI"}
            packages.append({"package": entry})
        else:
            others.append(f"{name} {version}")
    return {"results": [{"packages": packages}]}, others


def exception_problems(config: Mapping[str, Any]) -> list[str]:
    """Return what is wrong with the exceptions: each has an id, a reason and a date."""
    others = sorted(config.keys() - {"IgnoredVulns"})
    problems = [f"{key}: only IgnoredVulns is used here" for key in others]
    for entry in config.get("IgnoredVulns", ()):
        name = entry.get("id") or "an exception without id"
        if not str(entry.get("reason", "")).strip():
            problems.append(f"{name}: write the reason")
        if not isinstance(entry.get("effectiveUntil"), date | datetime):
            problems.append(f"{name}: write the date it ends (effectiveUntil)")
        unknown = sorted(entry.keys() - {"id", "reason", "effectiveUntil"})
        problems += [f"{name}: unknown key {key}" for key in unknown]
    return problems


def findings(report: Mapping[str, Any]) -> list[tuple[float | None, str]]:
    """Return the severity and the description of each flaw found, the worst first."""
    found: dict[str, float | None] = {}
    for result in report.get("results") or ():
        for item in result["packages"]:
            package = item["package"]
            words = {one["id"]: _word(one) for one in item.get("vulnerabilities") or ()}
            for group in item.get("groups") or ():
                text = str(group.get("max_severity") or "")
                names = ", ".join(sorted({*group["ids"], *(group.get("aliases") or ())}))
                label = f"{package['name']} {package.get('version', '')}: {names}"
                if text:
                    found[label] = float(text)
                else:  # the curl project, for example, gives a word only
                    scores = [score for one in group["ids"] if (score := words.get(one))]
                    found[label] = max(scores) if scores else None
    return sorted(
        ((score, label) for label, score in found.items()),
        key=lambda one: (-(one[0] if one[0] is not None else -1.0), one[1]),
    )


def _word(flaw: Mapping[str, Any]) -> float | None:
    """Return the lowest CVSS score of the severity that a record gives as a word."""
    word = str((flaw.get("database_specific") or {}).get("severity") or "").lower()
    return SEVERITIES.get(word)


def prepare(target: Path) -> int:
    """Write what the scanner reads of ``conda-lock.yml``."""
    import yaml

    lock = yaml.safe_load((ROOT / "conda-lock.yml").read_text(encoding="utf-8"))
    data, others = scanner_input(lock)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(f"{len(data['results'][0]['packages'])} packages to look up")
    print(f"{len(others)} not covered: {', '.join(others)}")
    return 0


def check(report: Path, config: Path) -> int:
    """Print the flaws found; return 1 if one is high or critical, or an exception is not right."""
    problems = exception_problems(tomllib.loads(config.read_text(encoding="utf-8")))
    found = findings(json.loads(report.read_text(encoding="utf-8")))
    for score, label in found:
        print(f"{'  ? ' if score is None else f'{score:4.1f}'}  {label}")
    high = [label for score, label in found if score is not None and score >= HIGH]
    print(f"{len(found)} known flaws, {len(high)} of high or critical severity")
    _errors(problems)
    _errors(f"high or critical, without an exception in {config.name}: {one}" for one in high)
    return 1 if high or problems else 0


def _errors(lines: Iterable[str]) -> None:
    for line in lines:
        print(f"::error::{line}")


def main(arguments: list[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    first = commands.add_parser("prepare", help="write the packages of conda-lock.yml")
    first.add_argument("target", type=Path)
    second = commands.add_parser("check", help="judge the JSON report of OSV-Scanner")
    second.add_argument("report", type=Path)
    second.add_argument("--config", type=Path, default=ROOT / "osv-scanner.toml")
    given = parser.parse_args(arguments)
    try:
        if given.command == "prepare":
            return prepare(given.target)
        return check(given.report, given.config)
    except ScanError as error:
        _errors([str(error)])
        return 1


if __name__ == "__main__":
    sys.exit(main())
