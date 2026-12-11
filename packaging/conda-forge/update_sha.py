"""Keep the conda-forge recipes in step with the packages and fill their sha256 from PyPI.

One recipe per published package (``PACKAGES`` in ``scripts/release.py``), in
``packaging/conda-forge/<name>/recipe.yaml`` (rattler-build v1 format). For each recipe this
script

1. writes the package's version (from its ``pyproject.toml``) into ``context.version`` and the
   release-series pins of the internal dependencies (``omphys >=0.1,<0.2``), as
   ``scripts/release.py bump`` does for the packages;
2. unless ``--no-fetch``, reads the sha256 of that version's sdist from PyPI
   (``https://pypi.org/pypi/<name>/<version>/json``) and writes it into ``source.sha256``.

Usage (from the repository root)::

    uv run --no-project python packaging/conda-forge/update_sha.py             # after a release
    uv run --no-project python packaging/conda-forge/update_sha.py --no-fetch  # after bump
    uv run --no-project python packaging/conda-forge/update_sha.py --check     # nothing to do?

Standard library only. ``scripts/tests/test_conda_forge.py`` checks that the recipes match the
packages (names, versions, dependencies). How to submit: ``packaging/conda-forge/README.md``.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
PYPI_JSON = "https://pypi.org/pypi/{name}/{version}/json"
PLACEHOLDER = "0" * 64

RE_VERSION = re.compile(r'(?m)^(  version: )"[^"]*"$')
RE_SHA256 = re.compile(r"(?m)^(  sha256: )[0-9a-f]{64}$")


def _release_tool() -> ModuleType:
    """Load ``scripts/release.py`` (not a package) for ``PACKAGES`` and the version rules."""
    path = ROOT / "scripts" / "release.py"
    spec = importlib.util.spec_from_file_location("omphys_release_tool", path)
    if spec is None or spec.loader is None:  # pragma: no cover - the file is in the repository
        msg = "scripts/release.py not found"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


def recipe_path(name: str) -> Path:
    """Path of the recipe of the distribution ``name`` (``omphys-heat``)."""
    return HERE / name / "recipe.yaml"


def sync(text: str, version: str, internal: list[str], series: str) -> str:
    """Return ``text`` with ``version`` in the context and ``series`` on the internal pins.

    ``internal`` lists the distribution names of the published packages; a run requirement
    ``- <name> <spec>`` on one of them gets ``series`` (``>=0.1,<0.2``) as its spec.
    """
    text = RE_VERSION.sub(rf'\g<1>"{version}"', text, count=1)
    names = "|".join(re.escape(name) for name in internal)
    pin = re.compile(rf"(?m)^(    - (?:{names})) [^\s#]+$")
    return pin.sub(rf"\g<1> {series}", text)


def set_sha256(text: str, sha256: str) -> str:
    """Return ``text`` with ``sha256`` as the source checksum."""
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        msg = f"not a sha256: {sha256!r}"
        raise ValueError(msg)
    new, count = RE_SHA256.subn(rf"\g<1>{sha256}", text, count=1)
    if count != 1:
        msg = "no 'sha256:' line under 'source:'"
        raise ValueError(msg)
    return new


def sdist_sha256(name: str, version: str) -> str:
    """Read the sha256 of the sdist of ``name`` ``version`` from PyPI's JSON API."""
    url = PYPI_JSON.format(name=name, version=version)
    with urllib.request.urlopen(url, timeout=30) as response:  # fixed https URL
        data = json.load(response)
    for file in data["urls"]:
        if file["packagetype"] == "sdist":
            return str(file["digests"]["sha256"])
    msg = f"{name} {version} has no sdist on PyPI"
    raise LookupError(msg)


def main(argv: list[str] | None = None) -> int:
    """Command line: sync every recipe, fill the sha256 unless ``--no-fetch``."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-fetch", action="store_true", help="do not read PyPI")
    parser.add_argument(
        "--check", action="store_true", help="change nothing; exit 1 if a recipe would change"
    )
    args = parser.parse_args(argv)

    release = _release_tool()
    packages = release.packages()
    internal = [package.name for package in packages]
    stale: list[str] = []
    for package in packages:
        path = recipe_path(package.name)
        if not path.is_file():
            print(f"{package.name}: no recipe at {path.relative_to(ROOT)}", file=sys.stderr)
            return 1
        text = path.read_text(encoding="utf-8")
        new = sync(text, package.version, internal, release.compatible_range(package.version))
        if not args.no_fetch:
            try:
                new = set_sha256(new, sdist_sha256(package.name, package.version))
            except urllib.error.HTTPError as error:
                if error.code != 404:
                    raise
                # A package that joined PACKAGES after this version was released (omphys-bio
                # in 0.1.0): it keeps the placeholder until its first release.
                print(f"{package.name} {package.version}: not on PyPI, sha256 left as is")
        elif PLACEHOLDER in new:
            print(f"{package.name}: sha256 is still the placeholder (run without --no-fetch)")
        if new == text:
            continue
        stale.append(package.name)
        if not args.check:
            path.write_text(new, encoding="utf-8", newline="\n")
            print(f"{package.name}: updated to {package.version}")
    if args.check and stale:
        print("out of date: " + ", ".join(stale), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
