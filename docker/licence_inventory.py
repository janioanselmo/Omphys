"""Licence inventory of the Omphys engine image and WSL distribution (ADR 0030, section 5).

Run inside the image (standard library only); writes Markdown to standard output::

    /opt/omphys/bin/python /usr/share/omphys/licence_inventory.py --version X.Y.Z

Three tables: the conda packages of ``/opt/omphys`` (``conda-meta/*.json``: name, version,
build, licence and the exact package file), the Python packages installed there by pip
(wheel metadata), and the Debian packages of the base system (``dpkg-query`` and the
``License:`` fields of ``/usr/share/doc/<package>/copyright``).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from collections.abc import Sequence
from importlib import metadata
from pathlib import Path

PREFIX = Path("/opt/omphys")
DOC = Path("/usr/share/doc")
LICENSE_FIELD = re.compile(r"^License:\s*(\S.*?)\s*$", re.MULTILINE)

HEADER = """\
# Licence inventory: Omphys {version} engine image and WSL distribution

Generated inside the image by `licence_inventory.py` (ADR 0030, section 5). Omphys itself
(`omphys`, `omphys-*`) is BSD-3-Clause. The image bundles third-party software under its own
licences, listed below; among them Gmsh (GPL-2.0-or-later) and the GPL parts of the Debian
base system. This list is informative, not legal advice.

**Licence texts:** conda packages in `/opt/omphys/share/licenses/conda/<package>/`, Python
packages in their `*.dist-info` folders, Debian packages in
`/usr/share/doc/<package>/copyright`.

**Sources:** every conda-forge package file (column *Package file*) carries its recipe,
with the upstream source URL and checksum, under `info/recipe/`; the recipes are on
<https://github.com/conda-forge> (`<name>-feedstock`). Debian sources:
<https://snapshot.debian.org/package/<source>/<version>/>. Omphys:
<https://github.com/janioanselmo/Omphys> at tag `v{version}`. For the GPL-licensed
components, the corresponding source is also available on request through
<https://github.com/janioanselmo/Omphys/issues> for at least three years after this
release.
"""


def _cell(text: str) -> str:
    """Text safe inside a Markdown table cell."""
    return " ".join(text.replace("|", "\\|").split()) or "-"


def conda_rows() -> list[tuple[str, str, str, str, str]]:
    """Name, version, build, licence and package URL of each conda package."""
    rows = []
    for path in sorted((PREFIX / "conda-meta").glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        rows.append(
            (
                record.get("name", path.stem),
                record.get("version", ""),
                record.get("build", ""),
                record.get("license", ""),
                record.get("url", ""),
            )
        )
    return rows


def pip_rows() -> list[tuple[str, str, str]]:
    """Name, version and licence of each package that pip (not conda) installed."""
    rows = []
    site_packages = [str(path) for path in PREFIX.glob("lib/python3*/site-packages")]
    for dist in metadata.distributions(path=site_packages):
        if (dist.read_text("INSTALLER") or "").strip() != "pip":
            continue
        meta = dist.metadata
        classifiers = [
            c.removeprefix("License :: ").removeprefix("OSI Approved :: ")
            for c in meta.get_all("Classifier") or []
            if c.startswith("License ::")
        ]
        free_text = (meta.get("License") or "").strip().splitlines()
        licence = (
            meta.get("License-Expression")
            or "; ".join(classifiers)
            or (free_text[0] if free_text else "")
        )
        rows.append((meta["Name"], dist.version, licence))
    return sorted(rows, key=lambda row: row[0].lower())


def debian_rows() -> list[tuple[str, str, str, str]]:
    """Package, version, source package and licences of each Debian package."""
    query = ["dpkg-query", "-W", "-f", "${Package}\t${Version}\t${source:Package}\n"]
    output = subprocess.run(query, check=True, capture_output=True, text=True).stdout
    rows = []
    for line in output.splitlines():
        package, version, source = line.split("\t")
        copyright_file = DOC / package / "copyright"
        licences: list[str] = []
        if copyright_file.is_file():
            text = copyright_file.read_text(encoding="utf-8", errors="replace")
            for match in LICENSE_FIELD.findall(text):
                if match not in licences:
                    licences.append(match)
        rows.append((package, version, source, ", ".join(licences) or "see copyright file"))
    return rows


def table(header: tuple[str, ...], rows: Sequence[tuple[str, ...]]) -> str:
    """Format ``rows`` as a Markdown table."""
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    lines += ["| " + " | ".join(_cell(value) for value in row) + " |" for row in rows]
    return "\n".join(lines)


def main() -> None:
    """Print the inventory."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--version", default="dev", help="Omphys version of the image")
    version = parser.parse_args().version
    conda = conda_rows()
    pip = pip_rows()
    debian = debian_rows()
    print(HEADER.format(version=version))
    print(f"## Conda packages ({len(conda)}, `/opt/omphys`, from `conda-lock.yml`)\n")
    print(table(("Package", "Version", "Build", "Licence", "Package file"), conda))
    print(f"\n## Python packages installed with pip ({len(pip)}, from `uv.lock`)\n")
    print(table(("Package", "Version", "Licence"), pip))
    print(f"\n## Debian base system ({len(debian)} packages)\n")
    print(table(("Package", "Version", "Source", "Licences"), debian))


if __name__ == "__main__":
    main()
