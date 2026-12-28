r"""Find and remove the earlier versions of Omphys on a Windows PC (ADR 0074 §4 and §5).

A version has two parts, each installed apart: the interface, a folder with its uninstaller, and
the engine, a WSL distribution. Both are removed only after looking for files of the user in
them, which are copied to ``Documents\Omphys\from-<version>`` and compared. A part stays if it is
in use, or if a copy fails; :class:`Removal` says which.

``Install-Omphys.ps1`` follows the same rules for the engine, with the same script inside the
distribution (``engine_files.sh``) and the same records of what it installed. That is how a
distribution is known to be ours: see :func:`engines`.

These functions take seconds to minutes: call them out of the thread of the window. They have no
text for the user, only what happened.
"""

from __future__ import annotations

import base64
import csv
import filecmp
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from enum import Enum
from importlib.resources import files
from pathlib import Path
from threading import Event

ENGINE = "Omphys"
"""Name of the engine's distribution up to 1.4.0; then ``Omphys-<version>``."""

INTERFACE = "Omphys GUI"
"""Name in the list of installed programs, before the version."""

UNINSTALLER = "Uninstall-Omphys-GUI.exe"

_UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
_OF_THE_INSTALLER = ("menu/", "share/omphys/", "share/licenses/", "conda-meta/", "pkgs/", "tmp/")
_AT_THE_TOP = frozenset(
    name.lower()
    for name in (
        ".installer.info",
        ".nonadmin",
        "_conda.exe",
        "header.bmp",
        "icon.ico",
        "install.log",
        "LICENSE.txt",
        "main.nsi",
        "OptionsDialog.nsh",
        "StandaloneUninstallerOptions.nsh",
        "UAC.nsh",
        "Utils.nsh",
        "post_install.bat",
        "pre_uninstall.bat",
        "welcome.bmp",
        UNINSTALLER,
    )
)


WSL = ("wsl.exe",)
"""The program; the tests give another."""

STOPPED = "stopped, because the program is closing"

_WSL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Lxss"
_INCOMPLETE = "-incomplete"


@dataclass(frozen=True, slots=True)
class Answer:
    """What ``wsl.exe`` said: its exit code (-1 if it could not start) and its lines."""

    code: int
    lines: tuple[str, ...] = ()


Wsl = Callable[[Sequence[str]], Answer]
"""Runs ``wsl.exe`` with arguments: :func:`run_wsl`, or a fake in the tests."""


@dataclass(frozen=True, slots=True)
class Engine:
    """An engine that ``Install-Omphys.ps1`` installed: a WSL distribution and its version."""

    distribution: str
    version: str


@dataclass(frozen=True, slots=True)
class Interface:
    """An installed interface: its version and folder."""

    version: str
    folder: Path


class Kept(Enum):
    """Why a part was not removed."""

    IN_USE = "in use"
    CANNOT_LOOK = "cannot look for files in it"
    COPY_FAILED = "copy failed"
    NOT_REMOVED = "not removed"


@dataclass(frozen=True, slots=True)
class Removal:
    """What came of removing a part.

    Parameters
    ----------
    part : Engine or Interface
        What was to be removed.
    kept : Kept, optional
        Why it stayed; ``None`` when it is gone.
    detail : str, optional
        What the system said, or what runs in it.
    copies : Path, optional
        Where the files of the user were copied to, if it had any.
    """

    part: Engine | Interface
    kept: Kept | None = None
    detail: str = ""
    copies: Path | None = None


class CopyError(Exception):
    """The files of the user were not all copied; the originals are where they were."""


# ------------------------------------------------------------------ versions
def version_key(version: str) -> tuple[int, int, int, bool, str] | None:
    """Return what orders versions, or ``None`` for one without a number (a development one).

    Examples
    --------
    >>> version_key("1.10.0") > version_key("1.9.3") > version_key("1.9.3rc1")
    True
    >>> version_key("dev-1a2b3c4") is None
    True
    """
    found = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(.*)", version.strip())
    if found is None:
        return None
    major, minor, patch, rest = found.groups()
    return int(major), int(minor), int(patch), not rest, rest


def is_older(version: str, than: str) -> bool:
    """Whether a version came before another; never, if one of them has no number."""
    one, other = version_key(version), version_key(than)
    return one is not None and other is not None and one < other


# ------------------------------------------------------------------ the engine
def run_wsl(arguments: Sequence[str], stop: Event | None = None) -> Answer:
    """Run ``wsl.exe`` without a console window and return its answer.

    Once ``stop`` is set (the program is closing) it starts nothing, ends what it was running and
    answers as a failure. An ``--unregister`` that began is left to end by itself: WSL does it.
    """
    stop = stop or Event()
    if stop.is_set():
        return Answer(-1, (STOPPED,))
    try:
        running = subprocess.Popen(
            [*WSL, *arguments],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env={**os.environ, "WSL_UTF8": "1"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as error:
        return Answer(-1, (str(error),))
    while True:
        try:
            said, _ = running.communicate(timeout=0.2)
            break
        except subprocess.TimeoutExpired:
            if stop.is_set():
                if arguments[0] != "--unregister":
                    running.kill()
                    running.wait()
                return Answer(-1, (STOPPED,))
    text = said.decode("utf-8", errors="replace").replace("\0", "")
    return Answer(running.returncode, tuple(line.strip() for line in text.splitlines()))


def look_inside(
    wsl: Wsl, distribution: str, action: str, target: str = "", *, as_root: bool = True
) -> dict[str, list[str]]:
    """Run ``engine_files.sh`` in a distribution and return its answer.

    Parameters
    ----------
    wsl : callable
        :func:`run_wsl`.
    distribution : str
        The distribution.
    action : str
        ``about``, ``trial``, ``busy``, ``files`` or ``copy``: the script explains them.
    target : str, optional
        The folder of the copies, as the distribution sees it.
    as_root : bool, optional
        As root, who can read every file; not for ``trial``, which runs as the user does.

    Returns
    -------
    dict
        The values of each key. ``done`` is there only if the script got to its end.
    """
    script = files(__package__).joinpath("engine_files.sh").read_text(encoding="utf-8")
    folder = base64.b64encode(target.encode()).decode()
    text = f"root=\naction={action}\ntarget=$(echo {folder} | base64 -d)\n{script}\n"
    code = base64.b64encode(text.replace("\r", "").encode()).decode()
    user = ["-u", "root"] if as_root else []
    command = f"echo {code} | base64 -d | /bin/sh -s"
    said: dict[str, list[str]] = {}
    for line in wsl(["-d", distribution, *user, "--exec", "/bin/sh", "-c", command]).lines:
        found = re.fullmatch(r"([a-z]+)=(.*)", line)
        if found is not None:
            said.setdefault(found[1], []).append(found[2])
    return said


def distributions(wsl: Wsl) -> tuple[str, ...]:
    """Return the names of the WSL distributions of this user.

    Raises
    ------
    OSError
        If WSL cannot tell. It ends with an error also when there are none, and says why in the
        language of Windows, so then the registry decides.
    """
    answer = wsl(["--list", "--quiet"])
    if answer.code == 0:
        return tuple(line for line in answer.lines if line)
    if _registered():
        raise OSError(f"wsl --list: {' '.join(answer.lines)} ({answer.code})")
    return ()


def _registered() -> bool:
    """Whether Windows has any WSL distribution of this user."""
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _WSL_KEY) as key:
                for index in range(winreg.QueryInfoKey(key)[0]):
                    with winreg.OpenKey(key, winreg.EnumKey(key, index)) as one:
                        try:
                            winreg.QueryValueEx(one, "DistributionName")
                        except OSError:
                            continue
                        return True
        except OSError:
            pass  # no such key: WSL was never used
    return False


def record_folder() -> Path:
    r"""Return where ``Install-Omphys.ps1`` records the engines it installs."""
    return Path(os.environ.get("LOCALAPPDATA", "")) / "Omphys" / "engines"


def engines(wsl: Wsl, records: Path, without: Iterable[str] = ()) -> tuple[Engine, ...]:
    """Return the engines that are ours and ready, in use or not.

    A distribution with a version in its name is ours if ``Install-Omphys.ps1`` recorded that it
    installed it. ``Omphys``, the name up to 1.4.0, has no record: it is ours if it holds the
    files of our engine (this starts it). Any other is never touched. The names in ``without`` are
    left out, and not started.
    """
    found = []
    left_out = {name.lower() for name in without}
    for name in distributions(wsl):
        if name.lower() in left_out:
            continue
        if name.lower() == ENGINE.lower():
            said = look_inside(wsl, name, "about")
            version = "".join(said.get("version", [])[:1])
            if "ours" in said and version:
                found.append(Engine(name, re.sub(r"[^0-9A-Za-z._-]", "_", version)))
        elif name.lower().startswith(f"{ENGINE.lower()}-"):
            try:
                record = json.loads((records / f"{name}.json").read_text(encoding="utf-8"))
                if record["state"] == "ready":
                    found.append(Engine(name, str(record["version"])))
            except (OSError, ValueError, KeyError, TypeError):
                continue
    return tuple(found)


def old_engines(
    wsl: Wsl, records: Path, current: str, version: str, also_used: Iterable[str] = ()
) -> tuple[Engine, ...]:
    """Return the engines that may be offered for removal.

    Parameters
    ----------
    wsl, records
        As in :func:`engines`.
    current : str
        The distribution the engine file points to. Without one, or if it is not there, nothing
        is offered: no engine is known to be the one that stays.
    version : str
        The version in the engine file. A newer engine is not offered.
    also_used : iterable of str, optional
        Other distributions to leave out, without starting them: what something is set to use,
        or the user chose to keep.
    """
    present = distributions(wsl)
    if current not in present:
        return ()
    used = {name.lower() for name in (current, *also_used)}
    if not any(
        name.lower().startswith(ENGINE.lower()) and name.lower() not in used for name in present
    ):
        return ()  # without starting any
    return tuple(
        engine for engine in engines(wsl, records, used) if not is_older(version, engine.version)
    )


def remove_engine(wsl: Wsl, engine: Engine, documents: Path, records: Path) -> Removal:
    """Remove an engine, after copying the files of the user that are in it."""
    name = engine.distribution
    blocked = _busy(wsl, engine)
    if blocked is not None:
        return blocked
    found = look_inside(wsl, name, "files")
    if "done" not in found or found.get("errors") != ["0"]:
        return Removal(engine, Kept.CANNOT_LOOK, "; ".join(found.get("error", [])[:3]))
    copies = None
    if found["files"] != ["0"]:
        try:
            copies = _copy_from_engine(wsl, engine, documents, int(found["files"][0]))
        except (CopyError, OSError) as error:
            return Removal(engine, Kept.COPY_FAILED, str(error))
        blocked = _busy(wsl, engine, copies)
        if blocked is not None:
            return blocked
    answer = wsl(["--unregister", name])
    if answer.code != 0:
        return Removal(engine, Kept.NOT_REMOVED, " ".join(answer.lines), copies)
    (records / f"{name}.json").unlink(missing_ok=True)
    return Removal(engine, copies=copies)


def _busy(wsl: Wsl, engine: Engine, copies: Path | None = None) -> Removal | None:
    said = look_inside(wsl, engine.distribution, "busy")
    if "done" not in said:
        return Removal(engine, Kept.CANNOT_LOOK, copies=copies)
    if "busy" in said:
        return Removal(engine, Kept.IN_USE, "; ".join(said["busy"][:3]), copies)
    return None


def _copy_from_engine(wsl: Wsl, engine: Engine, documents: Path, count: int) -> Path:
    if re.match(r"[A-Za-z]:[\\/]", str(documents)) is None:
        raise CopyError(f"{documents}: not on a drive that WSL can write to")
    draft = new_folder(documents, engine.version)
    try:
        path = draft.as_posix()
        said = look_inside(wsl, engine.distribution, "copy", f"/mnt/{path[0].lower()}{path[2:]}")
        # Counted from Windows too: if the drive is not mounted, the copies are inside WSL.
        sizes = [file.stat().st_size for file in _walk(long_path(draft))]
        here = {"files": [str(len(sizes))], "bytes": [str(sum(sizes))], "errors": ["0"]}
        whole = "done" in said and all(said.get(key) == value for key, value in here.items())
        if not whole or len(sizes) < count:
            raise CopyError("; ".join(said.get("error", [])[:3]) or f"{len(sizes)} of {count}")
        return _finished(draft)
    except BaseException:
        shutil.rmtree(long_path(draft), ignore_errors=True)  # only what was copied just now
        raise


# ------------------------------------------------------------------ the interface
def interfaces() -> tuple[Interface, ...]:
    """Return the interfaces in the list of installed programs, for this user or for all."""
    found: list[Interface] = []
    if sys.platform == "win32":
        import winreg

        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                programs = winreg.OpenKey(root, _UNINSTALL_KEY)
            except OSError:
                continue
            with programs:
                for index in range(winreg.QueryInfoKey(programs)[0]):
                    name = winreg.EnumKey(programs, index)
                    if not name.startswith(f"{INTERFACE} "):
                        continue
                    with winreg.OpenKey(programs, name) as program:
                        try:
                            command = str(winreg.QueryValueEx(program, "UninstallString")[0])
                            version = str(winreg.QueryValueEx(program, "DisplayVersion")[0])
                        except OSError:
                            continue
                    uninstaller = Path(command.strip('"'))
                    if uninstaller.name.lower() == UNINSTALLER.lower() and uninstaller.is_file():
                        found.append(Interface(version, uninstaller.parent))
    return tuple(found)


def old_interfaces(
    installed: Iterable[Interface], running: str, folder: Path
) -> tuple[Interface, ...]:
    """Return the interfaces older than the running one, whose version and folder are given."""
    here = os.path.normcase(folder.resolve())
    return tuple(
        item
        for item in installed
        if is_older(item.version, running) and os.path.normcase(item.folder.resolve()) != here
    )


def interface_in_use(folder: Path) -> bool:
    """Whether a program of the folder is running: Windows lets nobody write to its file."""
    programs = (folder / "pythonw.exe", folder / "python.exe", folder / "Scripts" / "omphys.exe")
    return any(program.exists() and is_running(program) for program in programs)


def is_running(program: Path) -> bool:
    """Whether a program is running: Windows then lets nobody write to its file."""
    if sys.platform == "win32":
        import ctypes

        write, share_all, existing, sharing_violation = 0x40000000, 7, 3, 32
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.restype = ctypes.c_void_p
        handle = kernel.CreateFileW(str(program), write, share_all, None, existing, 0, None)
        if handle == ctypes.c_void_p(-1).value:
            return ctypes.get_last_error() == sharing_violation
        kernel.CloseHandle(ctypes.c_void_p(handle))
        return False
    else:
        return False


def interface_files(folder: Path, stop: Event | None = None) -> tuple[Path, ...]:
    """Return the files in the program's folder that did not come with it, or were changed.

    What came with it is in the lists that conda and pip keep there. A file of a Python package
    other than code (an example, a table) counts as changed if it is newer than the package.
    """
    known, packages = _installed(folder)
    found = []
    for file in _walk(long_path(folder)):
        _go_on(stop)
        inside = file.relative_to(long_path(folder)).as_posix()
        key = inside.lower()
        if key in _AT_THE_TOP or key.startswith(_OF_THE_INSTALLER) or "/__pycache__/" in key:
            continue
        if key not in known or (
            key in packages
            and not key.endswith((".py", ".pyi", ".pyd", ".dll", ".exe"))
            and file.stat().st_mtime > packages[key] + 60
        ):
            found.append(folder / inside)
    return tuple(found)


def _installed(folder: Path) -> tuple[set[str], dict[str, float]]:
    """Return the installed files, and the time of the package of those that pip installed."""
    known: set[str] = set()
    for listing in (folder / "conda-meta").glob("*.json"):
        known.update(
            str(name).lower() for name in json.loads(listing.read_text("utf-8")).get("files", [])
        )
    packages: dict[str, float] = {}
    site = folder / "Lib" / "site-packages"
    for record in site.glob("*.dist-info/RECORD"):
        when = record.stat().st_mtime
        with record.open(encoding="utf-8", newline="") as lines:
            for row in csv.reader(lines):
                path = os.path.normpath(f"Lib/site-packages/{row[0]}")
                packages[path.replace("\\", "/").lower()] = when
    if not known or not packages:
        raise OSError(f"{folder}: no list of what was installed")
    return known | set(packages), packages


def remove_interface(
    interface: Interface,
    documents: Path,
    *,
    uninstall: Callable[[Path], None] | None = None,
    timeout: float = 600.0,
    stop: Event | None = None,
) -> Removal:
    """Remove an interface with its own uninstaller, after copying the files of the user in it.

    Parameters
    ----------
    interface : Interface
        One of :func:`old_interfaces`.
    documents : Path
        The Documents folder of the user.
    uninstall : callable, optional
        Starts the uninstaller, without waiting for its end; the tests give a fake.
    timeout : float, optional
        Seconds to wait for the folder to go.
    stop : Event, optional
        Set when the program is closing: before the uninstaller starts, the interface stays and
        what was copied is deleted; after it, the uninstaller ends by itself.
    """
    folder = interface.folder
    if interface_in_use(folder):
        return Removal(interface, Kept.IN_USE)
    copies = None
    try:
        kept = interface_files(folder, stop)
    except (CopyError, OSError, ValueError, IndexError) as error:
        return Removal(interface, Kept.CANNOT_LOOK, str(error))
    if kept:
        try:
            copies = copy_files(kept, folder, documents, interface.version, stop)
        except (CopyError, OSError) as error:
            return Removal(interface, Kept.COPY_FAILED, str(error))
        if interface_in_use(folder):
            return Removal(interface, Kept.IN_USE, copies=copies)
    if stop is not None and stop.is_set():
        return Removal(interface, Kept.NOT_REMOVED, STOPPED, copies)
    try:
        (uninstall or start_uninstaller)(folder / UNINSTALLER)
    except OSError as error:
        return Removal(interface, Kept.NOT_REMOVED, str(error), copies)
    end = time.monotonic() + timeout
    while folder.exists():
        if time.monotonic() > end or (stop is not None and stop.is_set()):
            return Removal(interface, Kept.NOT_REMOVED, str(folder), copies)
        time.sleep(0.5)
    return Removal(interface, copies=copies)


def start_uninstaller(program: Path) -> None:
    """Start an uninstaller without questions; it goes on by itself."""
    # As Explorer does: Windows asks for an administrator if the program is for all users.
    if sys.platform == "win32":
        os.startfile(program, arguments="/S", cwd=tempfile.gettempdir())


# ------------------------------------------------------------------ copies
def new_folder(documents: Path, version: str) -> Path:
    r"""Make and return ``Omphys\from-<version>-incomplete``, with a number if it exists.

    It gets its name without ``-incomplete`` when every copy is compared (``_finished``): a stop
    in the middle, of the PC even, leaves no half copy that looks whole.
    """
    parent = documents / "Omphys"
    parent.mkdir(parents=True, exist_ok=True)
    number = 1
    while True:
        name = f"from-{version}" if number == 1 else f"from-{version}-{number}"
        number += 1
        draft = parent / f"{name}{_INCOMPLETE}"
        if (parent / name).exists():
            continue
        try:
            draft.mkdir()
        except FileExistsError:
            continue
        return draft


def _finished(draft: Path) -> Path:
    """Give the copies their name; an antivirus or WSL may still hold a file for a moment."""
    folder = draft.with_name(draft.name.removesuffix(_INCOMPLETE))
    for _ in range(20):
        try:
            return draft.rename(folder)
        except PermissionError:
            time.sleep(0.5)
    return draft.rename(folder)


def _go_on(stop: Event | None) -> None:
    if stop is not None and stop.is_set():
        raise CopyError(STOPPED)


def copy_files(
    paths: Iterable[Path], base: Path, documents: Path, version: str, stop: Event | None = None
) -> Path:
    """Copy files to a new folder in Documents, as they are under ``base``, and compare them.

    Raises
    ------
    CopyError or OSError
        If a copy is not equal to its original or cannot be made; the new folder is removed.
    """
    draft = new_folder(documents, version)
    try:
        for path in paths:
            _go_on(stop)
            copy = long_path(draft / path.relative_to(base))
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(long_path(path), copy)
            if not filecmp.cmp(long_path(path), copy, shallow=False):
                raise CopyError(str(path))
        return _finished(draft)
    except BaseException:
        shutil.rmtree(long_path(draft), ignore_errors=True)
        raise


def _walk(folder: Path) -> Iterator[Path]:
    def stop(error: OSError) -> None:
        raise error

    for place, _, names in os.walk(folder, onerror=stop):
        for name in names:
            yield Path(place, name)


def long_path(path: Path) -> Path:
    r"""Return a path that may be longer than 260 characters (``\\?\``)."""
    text = str(path.absolute())
    if os.name != "nt" or text.startswith("\\\\"):
        return path
    return Path(f"\\\\?\\{text}")
