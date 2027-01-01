"""What an update runs on Windows: the installers, the uninstaller, the new window, WSL."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event

from omphys_gui.update import old_versions as old
from omphys_gui.update import this_pc
from omphys_gui.update.install import Offer, Opened, Place, Ran
from omphys_gui.update.install_files import File
from omphys_gui.update.notice import Release
from omphys_gui.update.old_versions import Answer, Interface
from omphys_gui.update.uninstaller import Worker, end_those_that_never_ran, start_uninstaller

ENGINE_SCRIPT = Path("share", "omphys", "Install-Omphys.ps1")
"""In the folder of the interface that the Windows installer makes."""

SHORTCUTS_SCRIPT = Path("share", "omphys", "shortcuts_windows.py")

TIMEOUT = 3600.0
"""Seconds for an installer; one that takes longer is left alone, and the next start goes on."""

_MUTEX = "Local\\Omphys.Install"
"""What ``Install-Omphys.ps1`` holds while it runs."""


@dataclass(frozen=True, slots=True)
class Windows:
    """The programs of a Windows PC.

    It is the :class:`~omphys_gui.update.install.Outside` of an update and the
    :class:`~omphys_gui.update.engine_setup.Outside` of a first engine.

    Parameters
    ----------
    place : Place
        Where the installers and what they say go.
    engine_script : Path
        ``Install-Omphys.ps1`` of the running version: :data:`ENGINE_SCRIPT` in its folder.
    arguments : callable, optional
        Returns those of the new window, as the model to open; called when it is about to open.
    engine_location : Path, optional
        Folder for the virtual disks (``-InstallLocation``); that of WSL by default.
    closing : Event, optional
        Set when the program closes.
    """

    place: Place
    engine_script: Path
    arguments: Callable[[], Sequence[str]] = tuple
    engine_location: Path | None = None
    closing: Event = field(default_factory=Event)

    def wsl(self, arguments: Sequence[str]) -> Answer:
        """Run ``wsl.exe``; once the program is closing, nothing more."""
        return old.run_wsl(arguments, self.closing)

    def interfaces(self) -> tuple[Interface, ...]:
        """Return the interfaces in the list of installed programs."""
        return old.interfaces()

    def install_engine(self, file: File, path: Path, version: str, engine_file: Path) -> Ran:
        """Run ``Install-Omphys.ps1``, which leaves the engine in use as it is."""
        command = engine_command(self.engine_script, file, path, version, engine_file)
        if self.engine_location is not None:
            command += ["-InstallLocation", str(self.engine_location)]
        return self._run(command, "engine")

    def look(self) -> this_pc.Pc:
        """Read what the engine needs of the PC."""
        return this_pc.look()

    def seconds_running(self) -> float | None:
        """Return how long ago Windows started."""
        return this_pc.seconds_running()

    def prepare_wsl(self) -> Ran:
        """Install WSL if it is missing; Windows then asks for permission."""
        return self._run([*script_command(self.engine_script), "-PrepareWsl"], "wsl")

    def set_up_engine(self, file: File, path: Path, version: str) -> Ran:
        """Install the engine, try it and use it. It asks nothing: another one stays."""
        command = [*script_command(self.engine_script), "-WslFile", str(path)]
        command += ["-Version", version, "-Sha256", file.sha256, "-KeepOld"]
        if self.engine_location is not None:
            command += ["-InstallLocation", str(self.engine_location)]
        return self._run(command, "engine")

    def install_interface(self, path: Path, folder: Path) -> Ran:
        """Run the installer of the interface, for this user."""
        return self._run(interface_command(path, folder), "interface")

    def installing(self) -> bool:
        """Whether an installer is running, of this update or of the user."""
        programs = self.place.downloads.glob("*.exe")
        return _mutex_exists(_MUTEX) or any(old.is_running(program) for program in programs)

    def try_interface(self, folder: Path) -> Ran:
        """Run ``omphys --version`` of the new interface."""
        return self._run([str(folder / "Scripts" / "omphys.exe"), "--version"], "trial", 300.0)

    def open_interface(self, folder: Path) -> Opened:
        """Open the new window, as the shortcut does."""
        return subprocess.Popen(
            [str(folder / "pythonw.exe"), "-s", "-m", "omphys_gui", *self.arguments()],
            cwd=Path.home(),  # not in the folder of the old one, which is to go
            env=environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def uninstall(self, uninstaller: Path) -> Worker | None:
        """Start the uninstaller of an interface."""
        return start_uninstaller(uninstaller)

    def discard(self, folder: Path) -> None:
        """Delete a folder without its uninstaller, and give its shortcuts to another version."""
        python, script = folder / "python.exe", folder / SHORTCUTS_SCRIPT
        if python.is_file() and script.is_file():
            self._run([str(python), "-E", "-s", str(script), "uninstalling"], "shortcuts", 300.0)
        end_those_that_never_ran(folder / old.UNINSTALLER)
        for _ in range(10):  # an antivirus may be reading a file
            shutil.rmtree(old.long_path(folder), ignore_errors=True)
            if not folder.exists():
                return
            time.sleep(0.5)
        shutil.rmtree(old.long_path(folder))

    def _run(self, command: list[str] | str, name: str, timeout: float = TIMEOUT) -> Ran:
        """Run a program to its end; what it says goes to ``<name>.log``.

        An installer is never killed: half of it would go on, in the service of WSL.
        """
        log = self.place.updates / f"{name}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        try:
            with log.open("wb") as said:
                running = subprocess.Popen(
                    command,
                    cwd=tempfile.gettempdir(),
                    env=environment(),
                    stdin=subprocess.DEVNULL,
                    stdout=said,
                    stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
        except OSError as error:
            return Ran(-1, str(error))
        end = time.monotonic() + timeout
        while True:
            try:
                code = running.wait(0.5)
                break
            except subprocess.TimeoutExpired:
                if self.closing.is_set():
                    return Ran(-1, old.STOPPED)
                if time.monotonic() > end:
                    return Ran(-1, f"it did not end in {timeout:.0f} s")
        return Ran(code, last_words(log))


def offer(release: Release, programs: Path) -> Offer | None:
    """Return what a signed list offers for Windows, or ``None`` if it has no interface for it.

    Parameters
    ----------
    release : Release
        What :func:`omphys_gui.update.notice.latest` gave, with its signature checked.
    programs : Path
        The folder of the installed interfaces: that of the running one is in it.
    """
    files = {
        part: File(found.name, found.url, found.size, found.sha256, found.installed_size)
        for part in ("interface", "engine")
        if (found := release.file("windows-x86_64", part)) is not None
    }
    if "interface" not in files:
        return None
    folder = programs / f"omphys-gui-{release.version}"
    return Offer(release.version, files["interface"], files.get("engine"), folder)


def engine_command(
    script: Path, file: File, path: Path, version: str, engine_file: Path
) -> list[str]:
    """Return the command that installs and tries an engine, and leaves the present one in use."""
    command = [*script_command(script), "-WslFile", str(path), "-Version", version]
    return [*command, "-Sha256", file.sha256, "-EngineFile", str(engine_file)]


def script_command(script: Path) -> list[str]:
    """Return the command that runs ``Install-Omphys.ps1``, without its options."""
    system = os.environ.get("SYSTEMROOT", r"C:\Windows")
    shell = rf"{system}\System32\WindowsPowerShell\v1.0\powershell.exe"
    options = ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass"]
    return [shell, *options, "-File", str(script)]


def interface_command(path: Path, folder: Path) -> str:
    """Return the command line of an NSIS installer: ``/D=`` comes last, and without quotes."""
    return f'"{path}" /S /InstallationType=JustMe /D={folder}'


def environment() -> dict[str, str]:
    """Return the variables for another program: without those meant for this Python.

    ``PSModulePath`` of PowerShell 7, if this program was started from it, would give Windows
    PowerShell modules that it cannot load.
    """
    mine = ("PSMODULEPATH", "PYTHONHOME", "PYTHONPATH")
    return {name: value for name, value in os.environ.items() if name.upper() not in mine}


def last_words(log: Path) -> str:
    """Return the errors in what a program said, or else its last line."""
    lines = log.read_text(encoding="utf-8", errors="replace").replace("\0", "").splitlines()
    lines = [line.strip() for line in lines if line.strip()]
    errors = [line for line in lines if line.startswith("ERROR")]
    return " ".join(errors[-3:] or lines[-1:])[:500]


def _mutex_exists(name: str) -> bool:
    if sys.platform == "win32":
        import ctypes

        synchronize = 0x100000
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenMutexW.restype = ctypes.c_void_p
        handle = kernel.OpenMutexW(synchronize, False, name)
        if handle:
            kernel.CloseHandle(ctypes.c_void_p(handle))
        return bool(handle)
    else:
        return False
