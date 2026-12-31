r"""What an update writes down before each step, so that the next start can finish or undo it.

The folder of the updates (``%LOCALAPPDATA%\Omphys\updates``) holds:

- ``update-1.json``: the record (:class:`Record`), there only while an update is not finished. The
  number is that of the format. A program that finds the record of another format, or one that it
  cannot read, leaves everything as it is;
- ``opened.json``: the new interface saying that it works;
- ``lock``: held by the program that is updating. Windows frees it if that program ends;
- ``downloads``: the installers, and ``*.log``, what they said.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, fields
from enum import Enum
from pathlib import Path
from typing import Any

FORMAT = 1
NAME = f"update-{FORMAT}.json"
OPENED = "opened.json"
LOCK = "lock"

_TRIES = 20
_PAUSE = 0.3
"""Another program (an antivirus, the add-on) may be reading a file, for a moment."""


class Phase(Enum):
    """How far an update went; written before the step begins."""

    DOWNLOAD = "download"
    ENGINE = "engine"
    INTERFACE = "interface"
    TRY = "try"
    OPEN = "open"
    SWITCH = "switch"
    """The new interface said that it works: from here on an update is finished, not undone."""
    CLEAN = "clean"
    """The new version is in use; what is left is to remove the old one."""
    UNDO = "undo"


class RecordError(Exception):
    """There is a record that this version cannot use: of another format, or damaged."""


@dataclass(frozen=True, slots=True)
class Record:
    """An update that is not finished.

    Parameters
    ----------
    version : str
        The new version.
    phase : Phase
        The step that was about to begin.
    old_version, old_interface : str
        The interface that is being replaced, and its folder.
    old_engine, old_engine_version : str
        The distribution that is being replaced; empty if the engine is not updated.
    distributions : tuple of str
        The WSL distributions that were there before: never removed by undoing.
    interface : str
        The folder of the new interface; empty until its installer is about to run.
    made_interface : bool
        Whether this update installs it, or it was there.
    installed : bool
        Whether its installer ended well.
    engine, engine_file : str
        The new distribution, which has solved a model, and the text of its engine file.
    uninstalling : tuple of str
        Folders whose uninstaller was started, after their files of the user were copied.
    tries : int
        Starts that could not finish.
    token : str
        What the new interface repeats to say that it works.
    """

    version: str
    phase: Phase
    old_version: str
    old_interface: str
    old_engine: str = ""
    old_engine_version: str = ""
    distributions: tuple[str, ...] = ()
    interface: str = ""
    made_interface: bool = False
    installed: bool = False
    engine: str = ""
    engine_file: str = ""
    uninstalling: tuple[str, ...] = ()
    tries: int = 0
    token: str = field(default_factory=lambda: secrets.token_hex(8))


def write_whole(path: Path, text: str) -> None:
    """Write or replace a file in one operation, on the disk when this returns.

    A reader sees the old text or the new one, and so does whoever starts after a power cut.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f"{path.name}.new")
    with new.open("w", encoding="utf-8", newline="") as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    for attempt in range(1, _TRIES + 1):
        try:
            new.replace(path)
            return
        except PermissionError:
            if attempt == _TRIES:
                new.unlink(missing_ok=True)
                raise
            time.sleep(_PAUSE)


def read_text(path: Path) -> str:
    """Read a file that another program may be replacing."""
    for _ in range(_TRIES - 1):
        try:
            return path.read_text(encoding="utf-8")
        except PermissionError:  # it is being replaced
            time.sleep(_PAUSE)
    return path.read_text(encoding="utf-8")


def write(folder: Path, record: Record) -> None:
    """Write the record down."""
    content = {"format": FORMAT, **asdict(record), "phase": record.phase.value}
    write_whole(folder / NAME, json.dumps(content, indent=2) + "\n")


def read(folder: Path) -> Record | None:
    """Return the record, or ``None`` if no update is waiting to be finished.

    Raises
    ------
    RecordError
        If there is one that this version cannot use.
    OSError
        If it cannot be opened.
    """
    for other in folder.glob("update-*.json"):
        if other.name != NAME:
            msg = f"{other}: of another version"
            raise RecordError(msg)
    try:
        text = read_text(folder / NAME)
    except FileNotFoundError:
        return None
    except UnicodeDecodeError as error:
        msg = f"{folder / NAME}: {error}"
        raise RecordError(msg) from error
    try:
        return _parse(json.loads(text))
    except (ValueError, KeyError, TypeError) as error:
        msg = f"{folder / NAME}: {error!r}"
        raise RecordError(msg) from error


def _parse(content: Any) -> Record:
    if content["format"] != FORMAT:
        msg = f"format {content['format']!r}"
        raise ValueError(msg)
    values: dict[str, Any] = {}
    for each in fields(Record):
        value = content[each.name]
        if each.name == "phase":
            value = Phase(value)
        elif each.name in ("distributions", "uninstalling"):
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                raise TypeError(each.name)
            value = tuple(value)
        elif type(value).__name__ != each.type:  # the annotations are texts
            raise TypeError(each.name)
        values[each.name] = value
    if re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z._-]*", values["version"]) is None:
        raise ValueError(values["version"])
    return Record(**values)


def forget(folder: Path) -> None:
    """Remove the record: the update is finished, or undone. The rest goes before it."""
    (folder / OPENED).unlink(missing_ok=True)
    (folder / NAME).unlink(missing_ok=True)


def same_folder(one: str | Path, other: str | Path) -> bool:
    """Whether two paths are the same folder; an empty one is none."""
    if not str(one) or not str(other):
        return False
    return os.path.normcase(Path(one).resolve()) == os.path.normcase(Path(other).resolve())


def say_it_works(folder: Path, running: Path) -> bool:
    """Tell the version that opened this one that it works; ``False`` if none is waiting.

    The new interface calls it as soon as its window can be used, whoever opened it. It does not
    wait for the lock, which the old version holds.

    Parameters
    ----------
    folder : Path
        The folder of the updates.
    running : Path
        The folder of the interface that calls it.
    """
    try:
        record = read(folder)
    except (RecordError, OSError):
        return False
    if record is None or not same_folder(record.interface, running):
        return False
    write_whole(folder / OPENED, json.dumps({"token": record.token}) + "\n")
    return True


def said_it_works(folder: Path, record: Record) -> bool:
    """Whether the new interface of this update said that it works."""
    try:
        said = json.loads(read_text(folder / OPENED))
    except (OSError, ValueError):
        return False
    return isinstance(said, dict) and said.get("token") == record.token


@contextmanager
def only_one(folder: Path, wait: float = 0.0) -> Iterator[bool]:
    """Hold the lock of the updates; gives ``False`` if another program has it after ``wait`` s."""
    folder.mkdir(parents=True, exist_ok=True)
    end = time.monotonic() + wait
    with (folder / LOCK).open("a+b") as file:
        while not (mine := take_lock(file.fileno())) and time.monotonic() < end:
            time.sleep(min(_PAUSE, max(0.0, end - time.monotonic())))
        yield mine  # closing the file frees it


def take_lock(number: int) -> bool:
    """Take the lock of an open file, if nobody has it; it is free again when the file closes."""
    try:
        if sys.platform == "win32":
            import msvcrt

            os.lseek(number, 0, os.SEEK_SET)
            msvcrt.locking(number, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(number, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True
