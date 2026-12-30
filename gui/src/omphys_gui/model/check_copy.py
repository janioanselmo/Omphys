"""The copy of a model that a check of its mesh writes beside it, and those that a crash left.

The copy is beside the file of the user, so nothing is removed by its name alone. Before a window
writes one it writes down, in a folder of the program, where the copy will be and what it will
have, and holds a lock that the system frees when the process ends, however it ends. What is
removed later is only a file that is written down there, that still has exactly what was written,
and whose window has ended.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import secrets
from pathlib import Path
from typing import Any

from omphys_gui.model.recovery import Slot, take_slot
from omphys_gui.model.safe_write import write_whole

FORMAT = 1

_NAME = re.compile(r"omphys-mesh-check-[0-9a-f]{8}\.yaml")


class CheckCopy:
    """The copy of one window, and those that others left.

    Parameters
    ----------
    folder : Path
        Where they are written down; made when there is something to write.
    """

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._slot: Slot | None = None
        self._file: Path | None = None

    def write(self, folder: Path, text: str) -> Path:
        """Write the copy of a model in the folder of the model, and return its file.

        Raises
        ------
        OSError
            If it cannot be written.
        """
        self.remove()
        file = folder.absolute() / f"omphys-mesh-check-{secrets.token_hex(4)}.yaml"
        content = text.encode("utf-8")
        with contextlib.suppress(OSError):  # it can be checked all the same
            self._write_down(file, content)
        self._file = file
        write_whole(file, content)
        return file

    def remove(self) -> None:
        """Remove the copy of this window; one that cannot be removed now is found later."""
        if self._file is not None:
            try:
                self._file.unlink(missing_ok=True)
            except OSError:
                return  # still read by the engine: again at the end
            self._file = None
        if self._slot is not None:
            self._slot.remove()
            self._slot = None

    def close(self) -> None:
        """Remove the copy, or let another window do it."""
        self.remove()
        if self._slot is not None:
            self._slot.lock.close()
        self._slot = self._file = None

    def remove_left(self) -> tuple[Path, ...]:
        """Remove the copies whose window ended without doing it, and return them."""
        self.close()
        try:
            bases = {
                f.with_suffix("") for f in self.folder.iterdir() if f.suffix in (".json", ".lock")
            }
        except OSError:  # nothing was ever written down
            return ()
        removed = []
        for base in sorted(bases):
            slot = take_slot(base)
            if slot is None:  # of a window that is checking a mesh now
                continue
            if not slot.copy.exists():
                slot.remove()
                continue
            try:
                file, digest = _read(slot.copy)
                if not file.parent.is_dir():  # a disk that is not there now: another time
                    slot.lock.close()
                    continue
                if _is_the_copy(file, digest):
                    file.unlink()
                    removed.append(file)
            except (OSError, ValueError, KeyError, TypeError):  # in use, or of a newer version
                slot.lock.close()
                continue
            slot.remove()
        return tuple(removed)

    def _write_down(self, file: Path, content: bytes) -> None:
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._slot = take_slot(self.folder / secrets.token_hex(8))
        if self._slot is not None:
            data = {"format": FORMAT, "file": str(file), "sha256": _digest(content)}
            write_whole(self._slot.copy, json.dumps(data).encode("ascii"))


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _read(record: Path) -> tuple[Path, str]:
    data: Any = json.loads(record.read_bytes())
    if data["format"] != FORMAT:
        raise ValueError(data["format"])
    return Path(str(data["file"])), str(data["sha256"])


def _is_the_copy(file: Path, digest: str) -> bool:
    """Whether a file is still what a check wrote: a change by the user makes it theirs."""
    if not _NAME.fullmatch(file.name) or file.is_symlink() or not file.is_file():
        return False
    return _digest(file.read_bytes()) == digest
