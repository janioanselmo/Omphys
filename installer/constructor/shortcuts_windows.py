r"""The shortcuts of the GUI on Windows, one for whatever version is installed; standard library.

``Omphys`` in the Start menu (folder ``Omphys GUI``) and on the desktop has no version in its
name, so an icon that the user pinned to the taskbar keeps working after an update (ADR 0074).
The installer of each version makes it again, pointing to itself. The uninstaller, then, must not
remove a shortcut that already belongs to another version, which menuinst does: it removes by
name. So before it runs (``pre_uninstall.bat``) this module

1. gives the shortcut to the newest version that remains, if it was of the one that goes;
2. removes what still points to the one that goes;
3. takes away the description that menuinst would follow.

The versions up to 1.4.0 have shortcuts of their own, ``Omphys 1.4.0`` in the folder ``Omphys``,
which their uninstallers remove: nothing here has their names.

    python shortcuts_windows.py installed    # after the shortcuts were made
    python shortcuts_windows.py uninstalling
"""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import sys
import winreg
from collections.abc import Iterator
from ctypes import wintypes
from pathlib import Path

NAME = "Omphys"
FOLDER = "Omphys GUI"
MENU = Path("Menu", "omphys-gui.json")
UNINSTALLER = "Uninstall-Omphys-GUI.exe"
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"

_START, _DESKTOP = 0x02, 0x10  # CSIDL_PROGRAMS, CSIDL_DESKTOPDIRECTORY
_START_ALL, _DESKTOP_ALL = 0x17, 0x19


# ------------------------------------------------------------------ reading a .lnk
class _Guid(ctypes.Structure):
    _fields_ = [("data", ctypes.c_ubyte * 16)]


def _guid(text: str) -> _Guid:
    guid = _Guid()
    ctypes.oledll.ole32.CLSIDFromString(text, ctypes.byref(guid))
    return guid


def _call(this: ctypes.c_void_p, index: int, types: list[type], *arguments: object) -> None:
    """Call a method of a COM object by its place in the interface."""
    table = ctypes.cast(this, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *types)(table[index])(this, *arguments)


def read_link(link: Path) -> tuple[str, str]:
    """Return the program and the arguments of a shortcut; empty if it cannot be read."""
    ole = ctypes.oledll.ole32
    shell, file = ctypes.c_void_p(), ctypes.c_void_p()
    target, arguments = ctypes.create_unicode_buffer(1024), ctypes.create_unicode_buffer(1024)
    try:
        ole.CoInitialize(None)
    except OSError:
        return "", ""
    try:
        ole.CoCreateInstance(
            ctypes.byref(_guid("{00021401-0000-0000-C000-000000000046}")),
            None,
            1,
            ctypes.byref(_guid("{000214F9-0000-0000-C000-000000000046}")),  # IShellLinkW
            ctypes.byref(shell),
        )
        pointer = ctypes.c_void_p
        persist = _guid("{0000010b-0000-0000-C000-000000000046}")  # IPersistFile
        _call(shell, 0, [pointer, pointer], ctypes.byref(persist), ctypes.byref(file))
        _call(file, 5, [wintypes.LPCWSTR, wintypes.DWORD], str(link), 0)  # Load
        path_types = [wintypes.LPWSTR, ctypes.c_int, pointer, wintypes.DWORD]
        _call(shell, 3, path_types, target, 1024, None, 0)  # GetPath
        _call(shell, 10, [wintypes.LPWSTR, ctypes.c_int], arguments, 1024)  # GetArguments
    except OSError:
        return "", ""
    finally:
        for made in (file, shell):
            if made:
                _release(made)
        ole.CoUninitialize()
    return target.value, arguments.value


def _release(this: ctypes.c_void_p) -> None:
    table = ctypes.cast(this, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(this)


def points_into(link: Path, prefix: Path) -> bool:
    """Whether a shortcut starts the GUI of a folder."""
    target = read_link(link)[0]
    return bool(target) and os.path.normcase(target) == os.path.normcase(prefix / "pythonw.exe")


# ------------------------------------------------------------------ places
def _known_folder(number: int) -> Path:
    buffer = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
    ctypes.oledll.shell32.SHGetFolderPathW(None, number, None, 0, buffer)
    return Path(buffer.value)


def shortcuts() -> tuple[Path, ...]:
    """Return where the shortcuts are, for this user and for all: Start menu, desktop."""
    return (
        _known_folder(_START) / FOLDER / f"{NAME}.lnk",
        _known_folder(_DESKTOP) / f"{NAME}.lnk",
        _known_folder(_START_ALL) / FOLDER / f"{NAME}.lnk",
        _known_folder(_DESKTOP_ALL) / f"{NAME}.lnk",
    )


def pins() -> Iterator[Path]:
    """Yield the shortcuts that Windows keeps for the icons pinned to the taskbar."""
    data = Path(os.environ.get("APPDATA", ""))
    place = data / "Microsoft/Internet Explorer/Quick Launch/User Pinned/TaskBar"
    yield from place.glob("*.lnk")


def other_versions(prefix: Path) -> list[Path]:
    """Return the folders of the other installed versions that share the shortcut, newest first."""
    found = []
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            programs = winreg.OpenKey(root, UNINSTALL_KEY)
        except OSError:
            continue
        with programs:
            for index in range(winreg.QueryInfoKey(programs)[0]):
                name = winreg.EnumKey(programs, index)
                if not name.startswith("Omphys GUI "):
                    continue
                with winreg.OpenKey(programs, name) as program:
                    try:
                        command = str(winreg.QueryValueEx(program, "UninstallString")[0])
                    except OSError:
                        continue
                folder = Path(command.strip('"')).parent
                if os.path.normcase(folder) != os.path.normcase(prefix) and shares(folder):
                    numbers = [int(part) for part in re.findall(r"\d+", name)]
                    found.append((numbers, folder))
    return [folder for _, folder in sorted(found, reverse=True)]


def shares(folder: Path) -> bool:
    """Whether the version in a folder uses the shortcut without a number."""
    try:
        return f'"{FOLDER}"' in (folder / MENU).read_text(encoding="utf-8")
    except OSError:
        return False


# ------------------------------------------------------------------ the two moments
def update_pins(link: Path, prefix: Path, leaving: Path | None = None) -> None:
    """Make the pinned icons of the GUI start this version.

    Those are the ones of an installed version, or of one that is gone or ``leaving``, which may
    have no uninstaller. A pinned icon is a copy of a shortcut: the new shortcut takes its
    place, under the name it has.
    """
    for pin in pins():
        target, arguments = read_link(pin)
        program = Path(target)
        if program.name.lower() != "pythonw.exe" or "-m omphys_gui" not in arguments:
            continue
        ours = (program.parent / UNINSTALLER).exists() or not program.parent.exists()
        ours = ours or (leaving is not None and points_into(pin, leaving))
        if ours and program.parent != prefix:
            shutil.copyfile(link, pin)
            updated_item, unicode_path = 0x2000, 5
            shell = ctypes.windll.shell32
            shell.SHChangeNotify(updated_item, unicode_path, ctypes.c_wchar_p(str(pin)), None)
            print(f"Omphys: {pin.name}, pinned to the taskbar, now opens this version")


def installed(prefix: Path, leaving: Path | None = None) -> None:
    """After the installation: the pinned icons follow the shortcut that was just made."""
    for link in shortcuts():
        if points_into(link, prefix):
            update_pins(link, prefix, leaving)
            return


def uninstalling(prefix: Path) -> None:
    """Before the removal: leave no shortcut to this version, nor take one of another."""
    if any(points_into(link, prefix) for link in shortcuts()):
        for other in other_versions(prefix):
            made = subprocess.run(
                [str(other / "_conda.exe"), "constructor", "--prefix", str(other), "--make-menus"],
                check=False,
            )
            if made.returncode == 0:
                installed(other, prefix)
                break
    for link in shortcuts():
        if points_into(link, prefix):
            link.unlink()
            if link.parent.name == FOLDER and not any(link.parent.iterdir()):
                link.parent.rmdir()
    (prefix / MENU).unlink(missing_ok=True)


def main() -> None:
    """Do what the argument says, for the folder of this Python."""
    actions = {"installed": installed, "uninstalling": uninstalling}
    actions[sys.argv[1]](Path(sys.prefix))


if __name__ == "__main__":
    main()
