"""Write a file of the user whole or not at all.

The new content goes to a file beside, is flushed to the disk and takes the place of the old one in
one step, so a full disk, a crash or a power cut leaves the old file or the new one, never half.

Where that cannot be done, or would change more than the content, the file is written where it is,
and what it had is put back if that fails (:func:`_write_there`):

- the folder lets one change the file but not create another beside it;
- another program keeps the file open in a way that does not let it be replaced (Windows);
- the file has other names (hard links), is hidden, of the system or encrypted, or has an owner or
  permissions that a new file cannot be given.

There a crash of the computer in the middle can still cut the file short.
"""

from __future__ import annotations

import contextlib
import errno
import os
import secrets
import shutil
import stat
import sys
import time
from pathlib import Path

_TRIES = 10
_PAUSE = 0.1
"""Another program (an antivirus, one that synchronises the folder) may hold a file a moment."""

_SHARING = 32
"""Windows: the file is open in another program."""

_HIDDEN_SYSTEM_ENCRYPTED = 0x2 | 0x4 | 0x4000
"""Windows: attributes that the new file would lose."""


def write_whole(path: str | Path, content: bytes) -> None:
    """Write or replace a file; it is on the disk when this returns.

    A symbolic link stays, and the file it leads to is written. The permissions stay.

    Parameters
    ----------
    path : str or Path
        The file.
    content : bytes
        All it will have.

    Raises
    ------
    OSError
        If it cannot be written: what was there is as it was.
    """
    target = Path(path)
    if target.is_symlink():
        target = Path(os.path.realpath(target))
    try:
        there: os.stat_result | None = target.stat()
    except FileNotFoundError:
        there = None
    if there is not None:
        _try_to_open(target)  # a file that is read-only is not replaced either
        if not _replaceable(there):
            _write_there(target, content)
            return
    # Programs that synchronise folders leave files with such a name alone.
    beside = target.with_name(f"~omphys-{secrets.token_hex(4)}.tmp")
    try:
        file = os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _BINARY, 0o666)
    except OSError:  # not allowed in this folder, or the name is too long
        _write_there(target, content)
        return
    try:
        try:
            same = there is None or _same_access(target, there, beside)
            if same:
                _fill(file, content)
        finally:
            os.close(file)
        if same and _put(beside, target):
            _folder_to_disk(target.parent)
            return
    except OSError as error:
        raise _about(error, target) from error
    finally:
        with contextlib.suppress(OSError):  # the file of the user is there, or the error is said
            beside.unlink(missing_ok=True)
    _write_there(target, content)


_BINARY: int = getattr(os, "O_BINARY", 0)


def _try_to_open(target: Path) -> None:
    """Open a file to write and leave it as it is.

    Raises
    ------
    OSError
        If it is read-only, a folder, or another program does not let it be written.
    """
    for left in reversed(range(_TRIES)):
        try:
            with target.open("r+b"):
                return
        except PermissionError as error:
            if getattr(error, "winerror", None) != _SHARING or not left:
                raise
            time.sleep(_PAUSE)


def _replaceable(there: os.stat_result) -> bool:
    attributes = getattr(there, "st_file_attributes", 0)
    return (
        stat.S_ISREG(there.st_mode)
        and there.st_nlink <= 1
        and not attributes & _HIDDEN_SYSTEM_ENCRYPTED
    )


def _put(new: Path, target: Path) -> bool:
    """Give the new file the name of the old one; ``False`` if another program does not let it."""
    for left in reversed(range(_TRIES)):
        try:
            new.replace(target)
        except PermissionError:
            if left:
                time.sleep(_PAUSE)
        else:
            return True
    return False


def _write_there(target: Path, content: bytes) -> None:
    """Write over a file, or make it, and put back what it had if that fails.

    It is cut only at the end: until then it keeps its place on the disk, so there is room to put
    the old content back when the disk is full.
    """
    if not target.exists():
        with target.open("xb", buffering=0) as raw:
            try:
                _fill(raw.fileno(), content)
                return
            except OSError as error:
                failure = _about(error, target)
        target.unlink(missing_ok=True)
        raise failure
    if not target.is_file():  # a device, a pipe
        with target.open("wb") as stream:
            stream.write(content)
        return
    with target.open("r+b", buffering=0) as raw:
        old = raw.read()
        try:
            _fill(raw.fileno(), content)
        except OSError as error:
            _fill(raw.fileno(), old)
            raise _about(error, target) from error


def _fill(number: int, content: bytes) -> None:
    os.lseek(number, 0, os.SEEK_SET)
    left = memoryview(content)
    while left:
        left = left[os.write(number, left) :]
    os.ftruncate(number, len(content))
    _to_disk(number)


def _to_disk(number: int) -> None:
    try:
        os.fsync(number)
    except OSError as error:
        if error.errno not in (
            errno.EINVAL,
            errno.ENOTSUP,
        ):  # not in this file system
            raise


def _folder_to_disk(folder: Path) -> None:
    """Have the new name on the disk too (Windows does it by itself, and opens no folder)."""
    with contextlib.suppress(OSError):  # the file is whole, with one name or the other
        number = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(number)
        finally:
            os.close(number)


def _about(error: OSError, target: Path) -> OSError:
    """Return the error with the name of the file of the user, not that of the one beside."""
    return type(error)(error.errno, error.strerror or str(error), str(target))


# ---------------------------------------------------------------------- permissions
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _ACCESS_LIST = 0x4
    _INHERITED = 0x400
    _KEEP_INHERITED = 0x100
    _security = ctypes.WinDLL("advapi32", use_last_error=True)
    _security.GetFileSecurityW.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.LPDWORD,
    )
    _security.SetFileSecurityW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.LPVOID)

    def _access_list(file: Path) -> bytes | None:
        """Return who may do what with a file; ``None`` where files have no such list."""
        size = wintypes.DWORD()
        name = str(file.absolute())
        _security.GetFileSecurityW(name, _ACCESS_LIST, None, 0, ctypes.byref(size))
        if not size.value:
            return None
        found = ctypes.create_string_buffer(size.value)
        done = _security.GetFileSecurityW(name, _ACCESS_LIST, found, size, ctypes.byref(size))
        return found.raw if done else None

    def _set_access_list(file: Path, wanted: bytes) -> None:
        control = int.from_bytes(wanted[2:4], "little")
        if control & _INHERITED:  # else Windows forgets which entries come from the folder
            control |= _KEEP_INHERITED
        text = wanted[:2] + control.to_bytes(2, "little") + wanted[4:]
        _security.SetFileSecurityW(str(file.absolute()), _ACCESS_LIST, text)

    def _same_access(target: Path, _there: os.stat_result, new: Path) -> bool:
        """Give a new file the permissions of another; say if it has them now."""
        wanted = _access_list(target)
        if wanted is not None and wanted != _access_list(new):
            _set_access_list(new, wanted)
        return wanted == _access_list(new)

else:

    def _same_access(target: Path, there: os.stat_result, new: Path) -> bool:
        """Give a new file the owner and the permissions of another; say if it has them now."""
        now = new.stat()
        try:
            if (now.st_uid, now.st_gid) != (there.st_uid, there.st_gid):
                os.chown(new, there.st_uid, there.st_gid)
            shutil.copystat(target, new)  # the lists of access of Linux too
        except OSError:
            return False
        return True
