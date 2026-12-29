"""What the engine needs of a Windows PC, found out by reading only (ADR 0074, engine button).

Nothing here changes a setting, starts WSL or asks for a permission. What cannot be read is
``None``, and stops nobody: the installation itself will tell.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto

OLDEST_BUILD = 19041
"""Windows 10 2004, as in ``Install-Omphys.ps1``."""

_X64 = 9
"""``Win32_Processor.Architecture`` of the Intel and AMD processors of 64 bits."""

_TIMEOUT = 60.0
_LXSS_MSI = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Lxss\MSI"
_VM_SERVICE = r"SYSTEM\CurrentControlSet\Services\vmcompute"
_ASK = (
    "$c = Get-CimInstance Win32_Processor | Select-Object -First 1; "
    "$s = Get-CimInstance Win32_ComputerSystem; "
    "ConvertTo-Json -Compress @{architecture = $c.Architecture; "
    "firmware = $c.VirtualizationFirmwareEnabled; hypervisor = $s.HypervisorPresent}"
)


class Obstacle(Enum):
    """Why the engine cannot be installed on this PC as it is."""

    OLD_WINDOWS = auto()
    OTHER_PROCESSOR = auto()
    VIRTUALIZATION_OFF = auto()


@dataclass(frozen=True, slots=True)
class Pc:
    """What was read.

    Parameters
    ----------
    build : int, optional
        The build of Windows.
    x64 : bool, optional
        Whether the processor is an Intel or AMD one of 64 bits.
    virtualization : bool, optional
        Whether the firmware (BIOS or UEFI) lets the processor run virtual machines.
    has_wsl : bool, optional
        Whether WSL and the part of Windows that runs it are there; if not, Windows asks for
        permission to install them.
    """

    build: int | None = None
    x64: bool | None = None
    virtualization: bool | None = None
    has_wsl: bool | None = None

    def obstacle(self) -> Obstacle | None:
        """Return what stops the engine, or ``None``."""
        if self.build is not None and self.build < OLDEST_BUILD:
            return Obstacle.OLD_WINDOWS
        if self.x64 is False:
            return Obstacle.OTHER_PROCESSOR
        if self.virtualization is False:
            return Obstacle.VIRTUALIZATION_OFF
        return None


def look(run: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run) -> Pc:
    """Read this PC; it takes a second or two."""
    said = _ask_windows(run)
    architecture = said.get("architecture")
    return Pc(
        build=_build(),
        x64=architecture == _X64 if isinstance(architecture, int) else None,
        virtualization=_virtualization(said.get("firmware"), said.get("hypervisor")),
        has_wsl=_has_wsl(),
    )


def _virtualization(firmware: object, hypervisor: object) -> bool | None:
    """Whether virtual machines can run.

    With a hypervisor running, as WSL's own, Windows says that the firmware has it off: one
    ``True`` is enough, and only two ``False`` are a no.
    """
    if firmware is True or hypervisor is True:
        return True
    return False if firmware is False and hypervisor is False else None


def _ask_windows(run: Callable[..., subprocess.CompletedProcess[bytes]]) -> dict[str, object]:
    system = os.environ.get("SYSTEMROOT", r"C:\Windows")
    shell = rf"{system}\System32\WindowsPowerShell\v1.0\powershell.exe"
    variables = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    try:
        answer = run(
            [shell, "-NoProfile", "-NonInteractive", "-Command", _ASK],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=_TIMEOUT,
            env=variables,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
        said = json.loads(answer.stdout.decode("ascii", errors="replace"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    return said if isinstance(said, dict) else {}


def _build() -> int | None:
    if sys.platform == "win32":
        return sys.getwindowsversion().build
    else:
        return None


def _has_wsl() -> bool | None:
    """Whether WSL is installed, from the registry.

    ``wsl.exe`` is not run: where WSL is missing, the one that comes with Windows may offer to
    install it. WSL's own installer writes the first key; the second is the service that starts
    its virtual machine, which WSL looks for too.
    """
    if sys.platform == "win32":
        import winreg

        for key in (_LXSS_MSI, _VM_SERVICE):
            try:
                access = winreg.KEY_READ | winreg.KEY_WOW64_64KEY
                winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0, access).Close()
            except FileNotFoundError:
                return False
            except OSError:
                return None
        return True
    else:
        return None


def seconds_running() -> float | None:
    """Return how long ago Windows started. *Shut down* may not count, *Restart* does."""
    if sys.platform == "win32":
        import ctypes

        count = ctypes.WinDLL("kernel32").GetTickCount64
        count.restype = ctypes.c_uint64
        return float(count()) / 1000
    else:
        return None
