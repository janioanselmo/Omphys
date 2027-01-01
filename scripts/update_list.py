"""The files of a release and ``omphys-update.json``, the list the installed program reads.

The release workflow (``.github/workflows/release.yml``) runs ``assemble`` once every installer is
built, before anything is published: it refuses a release with a file missing, and writes the
lists that go with the files. The list it writes is **not valid yet**: the date and whether the
version corrects results are ``null`` until the author fills them, signs the list and publishes
(``scripts/sign_release.py``; ADR 0074). The format is fixed and described in
``docs/how-to/maintain-and-update.md``; the files other programs can test their reader with are in
``scripts/tests/data/update-list``.

Usage (the workflow; by hand only to try it)::

    python scripts/update_list.py assemble <folder-with-the-files> <out-dir> --version 1.5.0

Standard library only, so the workflow runs it with ``uv run --no-project``.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import datetime
import hashlib
import json
import re
import shutil
import sys
import tarfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import release

FORMAT = 1
PROGRAM = "omphys"
REPOSITORY = "janioanselmo/Omphys"
LIST_NAME = "omphys-update.json"
SIGNATURE_NAME = f"{LIST_NAME}.sig"
CHECKSUMS_NAME = "all-files.sha256"
NOTES_NAME = "notes-installers.md"
WINDOWS_SCRIPT = "Install-Omphys.ps1"
POLICY = "https://janioanselmo.github.io/Omphys/code-signing-policy.html"
MAX_LIST_BYTES = 65536
DISK_BLOCK = 4096  # of ext4, the file system of a WSL distribution

RE_SHA256 = re.compile(r"[0-9a-f]{64}")
RE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
# A candidate (X.Y.ZrcN) has a list too, for its own interface to install its engine. It is never
# the latest release, where the other versions look; those of 1.x refuse such a list.
RE_VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(rc[1-9][0-9]*)?")
RE_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class ListError(ValueError):
    """A list, a signature or a release that must not be used; the message says why."""


@dataclass(frozen=True, slots=True)
class Installer:
    """One installer of the list: what it installs (``part``), where, and its file name."""

    part: str
    system: str
    name: str

    @property
    def inventory(self) -> str:
        """Name of the licence inventory attached beside it."""
        return f"{self.name.rpartition('.')[0]}-licences.md"

    @property
    def size_file(self) -> str:
        """File in which the installer's workflow wrote the bytes it takes once installed."""
        return f"{self.name.rpartition('.')[0]}-installed-bytes.txt"

    @property
    def partial_sums(self) -> str:
        """File in which the installer's workflow wrote its SHA-256."""
        return f"{self.name.rpartition('.')[0]}-SHA256SUMS.txt"


def installers(version: str) -> tuple[Installer, ...]:
    """Return the installers every release has, in the order of the checksum file."""
    return (
        Installer("engine", "windows-x86_64", f"Omphys-{version}.wsl"),
        Installer("all", "linux-x86_64", f"Omphys-{version}-Linux-x86_64.sh"),
        Installer("all", "macos-arm64", f"Omphys-{version}-MacOSX-arm64.sh"),
        Installer("interface", "windows-x86_64", f"Omphys-GUI-{version}-Windows-x86_64.exe"),
    )


def distributions(version: str) -> dict[str, tuple[str, str]]:
    """Return, for each package on PyPI, the names of its sdist and wheel in this version."""
    names = [package.name for package in release.packages()]
    return {
        name: (
            f"{name.replace('-', '_')}-{version}.tar.gz",
            f"{name.replace('-', '_')}-{version}-py3-none-any.whl",
        )
        for name in names
    }


def release_files(version: str) -> tuple[str, ...]:
    """Every file of a release but the list and its signature."""
    names = [name for pair in distributions(version).values() for name in pair]
    for installer in installers(version):
        names += [installer.name, installer.inventory]
    return (*names, sums_name(version), WINDOWS_SCRIPT)


def sums_name(version: str) -> str:
    """Name of the checksum file for people, which ``Install-Omphys.ps1`` reads too."""
    return f"Omphys-{version}-SHA256SUMS.txt"


def file_sha256(path: Path) -> str:
    """SHA-256 of a file, in lowercase hexadecimal."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


# ------------------------------------------------------------------------------------- the list
def write_list(content: dict[str, Any]) -> bytes:
    """Return the bytes of a list: always the same ones for the same content."""
    return (json.dumps(content, indent=2, ensure_ascii=True) + "\n").encode("ascii")


def _no_repeated_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len({key for key, _ in pairs}) != len(pairs):
        msg = "a key is written twice"
        raise ListError(msg)
    return dict(pairs)


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise ListError(message)


def _whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value < 2**53


def read_list(data: bytes, *, signed: bool = True) -> dict[str, Any]:
    """Return the content of a list, or raise ``ListError`` if it does not follow the format.

    With ``signed=False`` it is the list of the workflow, whose date and ``corrects_results`` must
    still be ``null``. This never replaces the check of the signature, which comes first.
    """
    _require(len(data) <= MAX_LIST_BYTES, "the list is too large")
    try:
        content: Any = json.loads(data.decode("utf-8"), object_pairs_hook=_no_repeated_keys)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        msg = f"the list is not JSON: {error}"
        raise ListError(msg) from error
    _require(isinstance(content, dict), "the list is not a JSON object")
    assert isinstance(content, dict)
    _require(
        _whole(content.get("format")) and content["format"] == FORMAT,
        f"format {content.get('format')!r}, this program reads {FORMAT}",
    )
    program = content.get("program")
    _require(program == PROGRAM, f"the list is of another program: {program!r}")
    version = content.get("version")
    _require(
        isinstance(version, str) and RE_VERSION.fullmatch(version) is not None,
        f"version {version!r} is not X.Y.Z or X.Y.ZrcN",
    )
    date, corrects = content.get("date"), content.get("corrects_results")
    if signed:
        _require(
            isinstance(date, str) and RE_DATE.fullmatch(date) is not None,
            f"date {date!r} is not YYYY-MM-DD",
        )
        try:
            datetime.date.fromisoformat(str(date))
        except ValueError as error:
            msg = f"date {date!r} does not exist"
            raise ListError(msg) from error
        _require(isinstance(corrects, bool), "corrects_results is not true or false")
    else:
        _require(date is None and corrects is None, "the workflow's list is already filled in")
    _require(_address(content.get("notes")), "notes is not an https address")
    files = content.get("files")
    _require(isinstance(files, list) and bool(files), "the list has no files")
    assert isinstance(files, list)
    for entry in files:
        _check_entry(entry)
    places = [(entry["part"], entry["system"]) for entry in files]
    _require(len(set(places)) == len(places), "two files for the same part and system")
    return content


def _address(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"https://[!-~]+", value) is not None


def _check_entry(entry: object) -> None:
    _require(isinstance(entry, dict), "a file of the list is not an object")
    assert isinstance(entry, dict)
    name = entry.get("name")
    _require(
        isinstance(name, str) and RE_NAME.fullmatch(name) is not None,
        f"{name!r} is not a plain file name",
    )
    for key in ("part", "system"):
        _require(isinstance(entry.get(key), str) and entry[key] != "", f"{name}: no {key}")
    _require(_address(entry.get("url")), f"{name}: url is not an https address")
    for key in ("size", "installed_size"):
        _require(_whole(entry.get(key)), f"{name}: {key} is not a number of bytes")
    digest = entry.get("sha256")
    _require(
        isinstance(digest, str) and RE_SHA256.fullmatch(digest) is not None,
        f"{name}: sha256 is not 64 lowercase hexadecimal digits",
    )


def make_list(version: str, sizes: dict[str, tuple[int, str, int]]) -> dict[str, Any]:
    """Return the workflow's list; ``sizes`` gives size, SHA-256 and installed size by name."""
    files = []
    for installer in installers(version):
        size, digest, installed = sizes[installer.name]
        files.append(
            {
                "part": installer.part,
                "system": installer.system,
                "name": installer.name,
                "url": (
                    f"https://github.com/{REPOSITORY}/releases/download/v{version}/{installer.name}"
                ),
                "size": size,
                "sha256": digest,
                "installed_size": installed,
            }
        )
    return {
        "format": FORMAT,
        "program": PROGRAM,
        "version": version,
        "date": None,
        "corrects_results": None,
        "notes": f"https://github.com/{REPOSITORY}/releases/tag/v{version}",
        "files": files,
    }


def write_signature(signature: bytes) -> bytes:
    """Return the content of the signature file: 88 characters of base64 and a line feed."""
    return base64.b64encode(signature) + b"\n"


def read_signature(data: bytes) -> bytes:
    """Return the 64 bytes of a signature file, or raise ``ListError``."""
    try:
        signature = base64.b64decode(data.removesuffix(b"\n"), validate=True)
    except binascii.Error as error:
        msg = f"the signature file is not base64: {error}"
        raise ListError(msg) from error
    if len(signature) != 64 or write_signature(signature) != data:
        msg = "the signature file is not one Ed25519 signature in base64 and a line feed"
        raise ListError(msg)
    return signature


# ----------------------------------------------------------------------------------- assembling
def unpacked_size(archive: Path) -> int:
    """Bytes the files of a ``.wsl`` take on disk, in whole blocks, one more for each entry."""
    total = 0
    with tarfile.open(archive, "r|gz") as entries:
        for entry in entries:
            data = entry.size if entry.isreg() else 0
            total += (-(-data // DISK_BLOCK) + 1) * DISK_BLOCK
    return total


def check_sums(folder: Path, sums: str, needed: str) -> None:
    """Check the files named in the checksum file ``sums``; ``needed`` must be one of them."""
    named = set()
    for line in (folder / sums).read_text(encoding="utf-8").splitlines():
        digest, _, name = line.partition(" ")
        path = folder / name.lstrip(" *")
        if not path.is_file() or file_sha256(path) != digest:
            msg = f"{path.name} is not the file of {sums}"
            raise ListError(msg)
        named.add(path.name)
    _require(needed in named, f"{sums} does not name {needed}")


def checksum_lines(folder: Path, names: Iterable[str]) -> str:
    """Return the lines ``sha256sum`` would write for these files."""
    return "".join(f"{file_sha256(folder / name)}  {name}\n" for name in names)


def installer_notes(version: str, folder: Path) -> str:
    """Return the end of the release notes: how to check the files that have no signature."""
    script = file_sha256(folder / WINDOWS_SCRIPT)
    program = installers(version)[3].name
    return f"""
### Windows installer

`{WINDOWS_SCRIPT}` (unsigned) SHA-256: `{script}`

Check it with `Get-FileHash .\\{WINDOWS_SCRIPT}`. [Code signing policy]({POLICY}).

### Windows installer of the interface

`{program}` (unsigned) SHA-256: `{file_sha256(folder / program)}`

Check it with `Get-FileHash .\\{program}`.

### Where the files come from

The release workflow built every file but `{LIST_NAME}` and its signature, and attested it:
`gh attestation verify <file> --repo {REPOSITORY}`.
"""


def assemble(folder: Path, out: Path, version: str) -> None:
    """Check that ``folder`` has every file of the release and write their lists in ``out``.

    ``folder`` holds the run artifacts of the packages, the engine and the three installers.
    ``out`` gets the checksum file for people, ``Install-Omphys.ps1``, the list still to be signed,
    the checksums of every file (for the attestation) and the end of the release notes.
    """
    _require(
        RE_VERSION.fullmatch(version) is not None, f"version {version!r} is not X.Y.Z or X.Y.ZrcN"
    )
    sums = sums_name(version)
    programs = installers(version)
    built = [name for name in release_files(version) if name != WINDOWS_SCRIPT]
    helpers = [p.size_file for p in programs[1:]] + [p.partial_sums for p in programs]
    present = {path.name for path in folder.iterdir()}
    missing = sorted({*built, *helpers} - present)
    extra = sorted(present - {*built, *helpers})
    _require(not missing, f"missing: {', '.join(missing)}")
    _require(not extra, f"not expected: {', '.join(extra)}")
    for name in built:
        _require((folder / name).stat().st_size > 0, f"{name} is empty")
    for program in programs:
        check_sums(folder, program.partial_sums, program.name)

    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(release.ROOT / "installer/windows" / WINDOWS_SCRIPT, folder / WINDOWS_SCRIPT)
    pairs = [name for program in programs for name in (program.name, program.inventory)]
    # In place of the one that came with the engine, which has only its two files.
    (folder / sums).write_bytes(checksum_lines(folder, pairs).encode())
    sizes = {}
    for program in programs:
        path = folder / program.name
        if program.part == "engine":
            installed = unpacked_size(path)
        else:
            installed = int((folder / program.size_file).read_text(encoding="utf-8").strip())
        sizes[program.name] = (path.stat().st_size, file_sha256(path), installed)
    data = write_list(make_list(version, sizes))
    read_list(data, signed=False)
    (folder / LIST_NAME).write_bytes(data)
    everything = (*release_files(version), LIST_NAME)
    (out / CHECKSUMS_NAME).write_bytes(checksum_lines(folder, everything).encode())
    (out / NOTES_NAME).write_bytes(installer_notes(version, folder).encode())
    for name in (sums, WINDOWS_SCRIPT, LIST_NAME):
        shutil.copyfile(folder / name, out / name)
    print(f"{len(everything)} files of version {version}")
    print(data.decode())


def main(argv: list[str] | None = None) -> int:
    """Run the command named in ``argv``."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("assemble", help="check the files and write their lists")
    command.add_argument("folder", type=Path)
    command.add_argument("out", type=Path)
    command.add_argument("--version", required=True, help="X.Y.Z, X.Y.ZrcN or the tag")
    args = parser.parse_args(argv)
    try:
        assemble(args.folder, args.out, args.version.removeprefix("v"))
    except ListError as error:
        print(f"::error::{error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
