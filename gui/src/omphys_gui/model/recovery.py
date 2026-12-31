"""Copies of models not saved, to have them back after a crash.

Each window keeps at most one, in a folder of the program and never beside the file of the user. A
copy is three files with the same random name:

- ``.json``: the model (:class:`Snapshot`);
- ``.lock``: held by the window that keeps the copy, or that offers it. The system frees it when
  the process ends, however it ends: a copy whose lock can be taken is one that a window left;
- ``.offered``: empty, made the first time that the copy is offered. A copy is removed
  :data:`KEPT_DAYS` after that, not after it was made: the user may have been away.

Nothing here goes to a log or to a report. The class does no locking between threads: call it
always from the same one.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import secrets
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import IO, Any

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.safe_write import write_whole
from omphys_gui.update.install_record import take_lock

FORMAT = 1
KEPT_DAYS = 30


class OnDisk(Enum):
    """What became of the file of a model since the window last read or saved it."""

    NO_FILE = "no file"
    """The model was never saved."""
    SAME = "same"
    CHANGED = "changed"
    GONE = "gone"


@dataclass(frozen=True, slots=True)
class Snapshot:
    """A model as it was at a moment.

    Parameters
    ----------
    title : str
        Its name.
    path : Path or None
        Its file.
    text : str
        The YAML text, with the changes not saved.
    saved : str
        Which text its file had (:func:`mark`).
    changed : float
        When it last changed, in seconds since 1970.
    """

    title: str
    path: Path | None
    text: str
    saved: str
    changed: float


def mark(text: str) -> str:
    """Return what tells a text from others."""
    return hashlib.sha256(_bytes(text)).hexdigest()


def _bytes(text: str) -> bytes:
    return text.encode("utf-8", "surrogatepass")  # half a character pasted is no reason to fail


@dataclass(frozen=True, slots=True)
class Slot:
    """A copy whose lock this window holds."""

    base: Path
    lock: IO[bytes]

    @property
    def copy(self) -> Path:
        """The file of the copy."""
        return self.base.with_suffix(".json")

    @property
    def offered(self) -> Path:
        """The empty file whose date is that of the first offer."""
        return self.base.with_suffix(".offered")

    def remove(self) -> None:
        """Remove the copy; what cannot be removed now is found at another start."""
        for file in (self.copy, self.offered):
            with contextlib.suppress(OSError):
                file.unlink(missing_ok=True)
        lock = self.base.with_suffix(".lock")
        if os.name != "nt":  # while it is held: nobody takes it in between
            lock.unlink(missing_ok=True)
        self.lock.close()
        with contextlib.suppress(OSError):  # Windows does not remove an open file
            lock.unlink(missing_ok=True)


@dataclass(frozen=True, slots=True, eq=False)
class Left:
    """A copy that a window left when it crashed; no other window offers it while this one does.

    Parameters
    ----------
    snapshot : Snapshot
        The model.
    on_disk : OnDisk
        What became of its file.
    file_text : str
        What its file has now; empty if it cannot be read.
    """

    snapshot: Snapshot
    on_disk: OnDisk
    file_text: str
    slot: Slot

    def document(self) -> ModelDocument:
        """Return the model, changed and not saved; its file is not touched."""
        return ModelDocument.recovered(self.snapshot.text, self.snapshot.path, self.file_text)


class Copies:
    """The copies of one window, and those that others left.

    Parameters
    ----------
    folder : Path
        Where they are; made when there is something to keep.
    """

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._own: Slot | None = None
        self._held: list[Slot] = []

    def keep(self, snapshot: Snapshot) -> None:
        """Keep a model, in place of the one kept before.

        Raises
        ------
        OSError
            If it cannot be; the one before is still there.
        """
        if self._own is None:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            slot = take_slot(self.folder / secrets.token_hex(8))
            if slot is None:
                raise OSError(f"{self.folder}: no lock")
            self._own = slot
        content = {
            "format": FORMAT,
            "title": snapshot.title,
            "path": None if snapshot.path is None else str(snapshot.path.absolute()),
            "saved": snapshot.saved,
            "changed": snapshot.changed,
            "text": snapshot.text,
        }
        write_whole(self._own.copy, json.dumps(content).encode("ascii"))

    def forget(self) -> None:
        """Remove the copy of this window: the model was saved, or the user does not want it.

        Raises
        ------
        OSError
            If it cannot be removed.
        """
        if self._own is not None:
            self._own.copy.unlink(missing_ok=True)

    def left(self) -> tuple[Left, ...]:
        """Take the copies that crashed windows left, the newest first, and remove the old ones."""
        found = []
        mine = {slot.base for slot in (*self._held, self._own) if slot is not None}
        try:
            bases = {file.with_suffix("") for file in self.folder.iterdir() if _ours(file)}
        except OSError:  # nothing was ever kept
            return ()
        for base in sorted(bases - mine):
            slot = take_slot(base)
            if slot is None:  # of a window that is open, or offered by one
                continue
            one = _look_at(slot)
            if one is not None:
                self._held.append(slot)
                found.append(one)
        return tuple(sorted(found, key=lambda each: -each.snapshot.changed))

    def discard(self, left: Left) -> None:
        """Remove a copy that a window left."""
        if left.slot in self._held:
            self._held.remove(left.slot)
            left.slot.remove()

    def close(self, *, keep: bool = False) -> None:
        """Let go of everything; the copy of this window goes too, unless ``keep``."""
        if self._own is not None:
            if keep:
                self._own.lock.close()
            else:
                self._own.remove()
        for slot in self._held:
            slot.lock.close()
        self._own, self._held = None, []


def _ours(file: Path) -> bool:
    return file.suffix in (".json", ".lock", ".offered")


def take_slot(base: Path) -> Slot | None:
    """Take the lock of a copy; ``None`` if another window has it."""
    name = base.with_suffix(".lock")
    try:
        lock = name.open("a+b")
    except OSError:
        return None
    try:
        # Whoever had it may have removed it between the two lines: then this is another file.
        if take_lock(lock.fileno()) and os.path.samestat(os.fstat(lock.fileno()), name.stat()):
            return Slot(base, lock)
    except OSError:
        pass
    lock.close()
    return None


def _look_at(slot: Slot) -> Left | None:
    """Read a copy just taken; remove it, or let it go, if there is nothing to offer."""
    if not slot.copy.exists():
        slot.remove()
        return None
    try:
        snapshot = _read(slot.copy)
    except (OSError, ValueError, KeyError, TypeError):  # damaged, or of a newer version
        if _old(slot.copy):
            slot.remove()
        else:
            slot.lock.close()
        return None
    if _old(slot.offered):
        slot.remove()
        return None
    on_disk, text = _file_now(snapshot)
    if on_disk in (OnDisk.SAME, OnDisk.CHANGED) and text == snapshot.text:  # it was saved
        slot.remove()
        return None
    with contextlib.suppress(OSError):
        slot.offered.touch(exist_ok=False)  # the date is that of the first time
    return Left(snapshot, on_disk, text, slot)


def _old(file: Path) -> bool:
    try:
        return time.time() - file.stat().st_mtime > KEPT_DAYS * 86400
    except OSError:
        return False


def _read(file: Path) -> Snapshot:
    content: Any = json.loads(file.read_bytes())
    if content["format"] != FORMAT:
        raise ValueError(content["format"])
    path = content["path"]
    return Snapshot(
        title=str(content["title"]),
        path=None if path is None else Path(path),
        text=str(content["text"]),
        saved=str(content["saved"]),
        changed=float(content["changed"]),
    )


def _file_now(snapshot: Snapshot) -> tuple[OnDisk, str]:
    if snapshot.path is None:
        return OnDisk.NO_FILE, ""
    try:
        text = ModelDocument.open(snapshot.path).text
    except UnicodeDecodeError:
        return OnDisk.CHANGED, ""
    except OSError:
        return OnDisk.GONE, ""
    return OnDisk.SAME if mark(text) == snapshot.saved else OnDisk.CHANGED, text
