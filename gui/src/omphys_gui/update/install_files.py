"""The files of an update: the room they need, their download and their check (ADR 0074 §3, §5)."""

from __future__ import annotations

import hashlib
import re
import shutil
import ssl
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from http.client import HTTPException, HTTPMessage
from pathlib import Path
from threading import Event
from typing import IO

AGENT = "Omphys"
"""The name a request gives of itself: no version, nothing of the user."""

MARGIN = 1.2
"""Room asked for each installed byte: the list gives the size without a margin."""

_SILENCE = 30.0
"""Seconds without a byte after which a connection is given up."""

_BLOCK = 1 << 20

Report = Callable[[int, int], None]
"""Told of the bytes done and of the total."""


@dataclass(frozen=True, slots=True)
class File:
    """An installer to download, from a list whose signature was checked; sizes in bytes."""

    name: str
    url: str
    size: int
    sha256: str
    installed_size: int

    def __post_init__(self) -> None:
        """Refuse what would leave the folder of the downloads or not be checked."""
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", self.name) is None:
            msg = f"{self.name!r} is not a plain file name"
            raise ValueError(msg)
        if re.fullmatch(r"[0-9a-f]{64}", self.sha256) is None or self.size <= 0:
            msg = f"{self.name}: no size or SHA-256 to check"
            raise ValueError(msg)


class DownloadError(Exception):
    """A file did not come whole: no network, an error of the server, an address without TLS."""


class WrongFileError(Exception):
    """A file is not the one of the list. It was deleted."""


class CancelledError(Exception):
    """The user gave up."""


def missing_space(needs: Iterable[tuple[Path, int]]) -> int:
    """Return how many bytes are missing, in the disk that misses the most; 0 if all fits.

    Parameters
    ----------
    needs : iterable of (Path, int)
        A folder, which may not exist yet, and the bytes that will go to it.
    """
    by_disk: dict[int, tuple[Path, int]] = {}
    for folder, size in needs:
        place = folder.absolute()
        while not place.exists() and place != place.parent:
            place = place.parent
        disk = place.stat().st_dev
        by_disk[disk] = (place, by_disk.get(disk, (place, 0))[1] + size)
    short = [size - shutil.disk_usage(place).free for place, size in by_disk.values()]
    return max([0, *short])


class _OnlyTls(urllib.request.HTTPRedirectHandler):
    """Follow the server to another address (GitHub does so) only if that one is ``https``."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        _only_tls(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _only_tls(address: str) -> None:
    if not address.lower().startswith("https://"):
        msg = f"not an https address: {address}"
        raise DownloadError(msg)


def download(
    file: File,
    folder: Path,
    cancel: Event,
    report: Report,
    tls: ssl.SSLContext | None = None,
) -> Path:
    """Bring a file through ``<name>.partial``, check it and return where it is.

    Raises
    ------
    DownloadError, WrongFileError, CancelledError, OSError
        The part that came is deleted.
    """
    folder.mkdir(parents=True, exist_ok=True)
    partial = folder / f"{file.name}.partial"
    try:
        _bring(file, partial, cancel, report, tls)
        check(file, partial)
        return partial.replace(folder / file.name)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise


def _bring(
    file: File, partial: Path, cancel: Event, report: Report, tls: ssl.SSLContext | None
) -> None:
    _only_tls(file.url)
    secure = urllib.request.HTTPSHandler(context=tls or ssl.create_default_context())
    opener = urllib.request.build_opener(secure, _OnlyTls)
    opener.addheaders = []  # Python's own name and version
    request = urllib.request.Request(file.url, headers={"User-Agent": AGENT})
    done = 0
    with partial.open("wb") as target:
        try:
            answer = opener.open(request, timeout=_SILENCE)
        except (OSError, HTTPException, ValueError) as error:
            raise DownloadError(str(error) or type(error).__name__) from error
        with answer:
            while True:
                if cancel.is_set():
                    raise CancelledError
                try:
                    block = answer.read1(_BLOCK)
                except (OSError, HTTPException, ValueError) as error:
                    raise DownloadError(str(error) or type(error).__name__) from error
                if not block:
                    break
                done += len(block)
                if done > file.size:
                    msg = f"{file.name}: more than the {file.size} bytes of the list"
                    raise WrongFileError(msg)
                target.write(block)
                report(done, file.size)
            told = answer.headers.get("Content-Length")
    if done < file.size and told != str(done):
        msg = f"{file.name}: {done} of {file.size} bytes came"
        raise DownloadError(msg)


def check(file: File, path: Path) -> None:
    """Compare size and SHA-256 with the list, and delete the file if it is another.

    Called again just before a file is run.

    Raises
    ------
    WrongFileError
        If it is not the file of the list.
    """
    size = path.stat().st_size if path.is_file() else -1
    if size == file.size:
        with path.open("rb") as stream:
            found = hashlib.file_digest(stream, "sha256").hexdigest()
        if found == file.sha256:
            return
        msg = f"{file.name}: SHA-256 {found}, not {file.sha256}"
    else:
        msg = f"{file.name}: {size} bytes, not {file.size}"
    path.unlink(missing_ok=True)
    raise WrongFileError(msg)
