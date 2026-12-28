"""Read the signed list of files of the latest release, and say if it is a newer version.

The list is ``omphys-update.json``, with its Ed25519 signature beside it
(``docs/how-to/maintain-and-update.md`` has the format). Nothing in it is read before the signature
is checked over the bytes as they came. A request carries a fixed name and nothing else.

Nothing here installs anything, shows anything or knows Omphys: a program that may only tell of a
new version takes this module and its own keys.
"""

from __future__ import annotations

import base64
import binascii
import datetime
import json
import queue
import re
import ssl
import threading
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from http.client import HTTPException, HTTPMessage
from typing import IO, Any

FORMAT = 1
MAX_LIST_BYTES = 65536
SIGNATURE_BYTES = 89
"""Of the signature file: 88 characters of base64 and a line feed."""

TIMEOUT = 30.0
"""Seconds to wait for the list and its signature, all included."""

_SILENCE = 10.0
"""Seconds without a byte after which a connection is given up."""

_VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
_BEFORE = re.compile(r"[-_.]?(a|b|c|rc|alpha|beta|pre|preview|dev)")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_ADDRESS = re.compile(r"https://[!-~]+")


class NoticeError(Exception):
    """There is no list to trust; the message says why, in English."""


class NoKeyError(NoticeError):
    """The program has no public key, so no list could be checked."""


class UnreachableError(NoticeError):
    """The list did not come: no network, an error of the server, too slow or too large."""


class NoListError(UnreachableError):
    """The server answered that the latest release has no list."""


class SignatureError(NoticeError):
    """None of the program's keys signed these bytes."""


class FormatError(NoticeError):
    """The signature is right, and the list is not one this program can read."""


@dataclass(frozen=True, slots=True)
class Source:
    """Where a program's list is, and who signs it.

    Parameters
    ----------
    program : str
        What the list must say it is of (``omphys``).
    address : str
        The ``https`` address of the list; its signature is at the same with ``.sig``.
    keys : tuple of bytes
        The public keys (Ed25519, 32 bytes each); the signature of any of them is accepted.
    agent : str
        The name the request gives of itself, the same for every user.
    tls : ssl.SSLContext, optional
        Whom to trust as the server; the system's authorities by default.
    """

    program: str
    address: str
    keys: tuple[bytes, ...]
    agent: str
    tls: ssl.SSLContext | None = None


@dataclass(frozen=True, slots=True)
class File:
    """An installer of the list; sizes in bytes."""

    part: str
    system: str
    name: str
    url: str
    size: int
    sha256: str
    installed_size: int


@dataclass(frozen=True, slots=True)
class Release:
    """What a list says of a version."""

    version: str
    date: datetime.date
    corrects_results: bool
    notes: str
    files: tuple[File, ...]

    def file(self, system: str, *parts: str) -> File | None:
        """Return the installer of one of some parts for a system, or ``None``."""
        return next((f for f in self.files if f.system == system and f.part in parts), None)


# ------------------------------------------------------------------ the signature
def read_keys(text: str) -> tuple[bytes, ...]:
    """Return the public keys in a JSON object, each in base64 by its name, but for ``null``."""
    keys = tuple(
        base64.b64decode(key, validate=True)
        for key in json.loads(text).values()
        if key is not None
    )
    if any(len(key) != 32 for key in keys):
        msg = "a public key has not 32 bytes"
        raise ValueError(msg)
    return keys


def read_signature(data: bytes) -> bytes:
    """Return the 64 bytes of a signature file, or raise :class:`SignatureError`."""
    try:
        signature = base64.b64decode(data.removesuffix(b"\n"), validate=True)
    except binascii.Error as error:
        msg = f"the signature file is not base64: {error}"
        raise SignatureError(msg) from error
    if len(signature) != 64 or base64.b64encode(signature) + b"\n" != data:
        msg = "the signature file is not one signature in base64 and a line feed"
        raise SignatureError(msg)
    return signature


def check_signature(data: bytes, signature_file: bytes, keys: tuple[bytes, ...]) -> None:
    """Raise :class:`SignatureError` unless one of the keys signed exactly these bytes."""
    signature = read_signature(signature_file)
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as error:
        msg = f"the signature cannot be checked: {error}"
        raise SignatureError(msg) from error
    for key in keys:
        try:
            Ed25519PublicKey.from_public_bytes(key).verify(signature, data)
        except InvalidSignature:
            continue
        return
    msg = "the signature is not of this program"
    raise SignatureError(msg)


# ------------------------------------------------------------------ the list
def read(data: bytes, signature_file: bytes, source: Source) -> Release:
    """Return what a list says, once its signature is checked.

    Raises
    ------
    NoKeyError, SignatureError, FormatError
        If the list must not be used.
    """
    if not source.keys:
        msg = "the program has no public key"
        raise NoKeyError(msg)
    check_signature(data, signature_file, source.keys)
    return _read_list(data, source.program)


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise FormatError(message)


def _no_repeated_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    _require(len({key for key, _ in pairs}) == len(pairs), "a key is written twice")
    return dict(pairs)


def _matches(pattern: re.Pattern[str], value: object) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value < 2**53


def _read_list(data: bytes, program: str) -> Release:
    _require(len(data) <= MAX_LIST_BYTES, "the list is too large")
    try:
        content: Any = json.loads(data.decode("utf-8"), object_pairs_hook=_no_repeated_keys)
    except (ValueError, RecursionError) as error:
        msg = f"the list is not JSON: {error}"
        raise FormatError(msg) from error
    if not isinstance(content, dict):
        msg = "the list is not a JSON object"
        raise FormatError(msg)
    number = content.get("format")
    _require(
        _whole(number) and number == FORMAT, f"format {number!r}, this program reads {FORMAT}"
    )
    _require(content.get("program") == program, "the list is of another program")
    version: Any = content.get("version")
    notes: Any = content.get("notes")
    _require(_matches(_VERSION, version), f"version {version!r} is not X.Y.Z")
    _require(_matches(_ADDRESS, notes), "notes is not an https address")
    corrects: Any = content.get("corrects_results")
    _require(isinstance(corrects, bool), "corrects_results is not true or false")
    files = content.get("files")
    if not isinstance(files, list) or not files:
        msg = "the list has no files"
        raise FormatError(msg)
    read_files = tuple(_file(entry) for entry in files)
    places = {(file.part, file.system) for file in read_files}
    _require(len(places) == len(read_files), "two files for the same part and system")
    return Release(version, _date(content.get("date")), corrects, notes, read_files)


def _date(value: object) -> datetime.date:
    _require(_matches(_DATE, value), f"date {value!r} is not YYYY-MM-DD")
    try:
        return datetime.date.fromisoformat(str(value))
    except ValueError as error:
        msg = f"date {value!r} does not exist"
        raise FormatError(msg) from error


def _file(entry: object) -> File:
    if not isinstance(entry, dict):
        msg = "a file of the list is not an object"
        raise FormatError(msg)
    name = entry.get("name")
    _require(_matches(_NAME, name), f"{name!r} is not a plain file name")
    for key in ("part", "system"):
        _require(isinstance(entry.get(key), str) and entry[key] != "", f"{name}: no {key}")
    _require(_matches(_ADDRESS, entry.get("url")), f"{name}: url is not an https address")
    for key in ("size", "installed_size"):
        _require(_whole(entry.get(key)), f"{name}: {key} is not a number of bytes")
    _require(_matches(_SHA256, entry.get("sha256")), f"{name}: sha256 is not one")
    return File(**{key: entry[key] for key in File.__slots__})


# ------------------------------------------------------------------ the network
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
        raise UnreachableError(msg)


def _download(address: str, limit: int, source: Source) -> bytes:
    _only_tls(address)
    secure = urllib.request.HTTPSHandler(context=source.tls or ssl.create_default_context())
    opener = urllib.request.build_opener(secure, _OnlyTls)
    opener.addheaders = []  # Python's own name and version
    request = urllib.request.Request(address, headers={"User-Agent": source.agent})
    try:
        with opener.open(request, timeout=_SILENCE) as answer:
            data: bytes = answer.read(limit + 1)
    except urllib.error.HTTPError as error:
        error.close()
        if error.code == 404:
            msg = "the latest release has no list of files"
            raise NoListError(msg) from error
        msg = f"the server answered {error.code}"
        raise UnreachableError(msg) from error
    except (OSError, HTTPException, ValueError) as error:
        raise UnreachableError(str(error) or type(error).__name__) from error
    if len(data) > limit:
        msg = "the answer is too large"
        raise UnreachableError(msg)
    return data


def latest(source: Source, timeout: float = TIMEOUT) -> Release:
    """Return what the list of the latest release says, once its signature is checked.

    It waits for the network: call it out of the thread of the window. No request is made without
    a key to check the answer with.

    Raises
    ------
    NoticeError
        If there is no list to trust.
    """
    if not source.keys:
        msg = "the program has no public key"
        raise NoKeyError(msg)
    came: queue.SimpleQueue[tuple[bytes, bytes] | NoticeError] = queue.SimpleQueue()

    def bring() -> None:
        try:
            data = _download(source.address, MAX_LIST_BYTES, source)
            came.put((data, _download(f"{source.address}.sig", SIGNATURE_BYTES, source)))
        except NoticeError as error:
            came.put(error)

    # In a thread of its own, left behind when the time is over: a name that is not found and a
    # server that sends a byte now and then pass every limit of the connection itself.
    threading.Thread(target=bring, name="omphys-update-download", daemon=True).start()
    try:
        answer = came.get(timeout=timeout)
    except queue.Empty:
        msg = f"no answer in {timeout:.0f} s"
        raise UnreachableError(msg) from None
    if isinstance(answer, NoticeError):
        raise answer
    return read(*answer, source)


# ------------------------------------------------------------------ what to do with it
def is_newer(offered: str, running: str) -> bool:
    """Say whether a version is newer than the one running, by their numbers.

    Examples
    --------
    >>> is_newer("1.10.0", "1.9.3"), is_newer("1.4.0", "1.4.0"), is_newer("1.5.0", "1.5.0rc1")
    (True, False, True)
    """
    new, now = _VERSION.fullmatch(offered), _VERSION.match(running)
    if new is None or now is None:
        return False
    mine, theirs = _numbers(now), _numbers(new)
    trial = _BEFORE.match(running, now.end()) is not None
    return theirs > mine or (trial and theirs == mine)


def _numbers(version: re.Match[str]) -> list[tuple[int, str]]:
    # Without leading zeros the longer number is the larger; int() refuses very long ones.
    return [(len(part), part) for part in version.groups()]


def is_due(last: str, today: datetime.date) -> bool:
    """Say whether the check of the day is still to be made; ``last`` is the day of the last one.

    Any other day counts, a later one too: a clock that was wrong does not stop the checks.
    """
    return last != today.isoformat()


def turned_off(environ: Mapping[str, str], name: str) -> bool:
    """Say whether an environment variable turns the checks off: set, and not to ``0``."""
    return environ.get(name, "").strip() not in ("", "0")
