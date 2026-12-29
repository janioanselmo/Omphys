"""The commands that an update runs on Windows. No installer and no WSL runs here."""

from __future__ import annotations

import ast
import datetime
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from omphys_gui.update import install_programs as programs
from omphys_gui.update import notice
from omphys_gui.update.install import FAILED_TRIAL, Place, Ran
from omphys_gui.update.install_files import File
from omphys_gui.update.install_programs import Windows

windows = pytest.mark.skipif(sys.platform != "win32", reason="programs of Windows")
ROOT = Path(__file__).resolve().parents[2]
FILE = File("Omphys-1.5.0.wsl", "https://x", 1, "0" * 64, 1)


@pytest.fixture
def pc(tmp_path: Path) -> Windows:
    folder = tmp_path / "José da Silva"
    names = ("updates", "engines", "engine.json", "Documentos", "disk")
    place = Place(*(folder / name for name in names))
    return Windows(place, ROOT / "installer/windows/Install-Omphys.ps1")


def test_the_offer_of_a_signed_list_is_the_two_files_for_windows(tmp_path: Path) -> None:
    files = tuple(
        notice.File(part, system, f"{part}-{system}", "https://x", 1, "0" * 64, 2)
        for system in ("linux-x86_64", "windows-x86_64")
        for part in ("engine", "interface")
    )
    release = notice.Release("1.5.0", datetime.date(2027, 1, 15), False, "https://x", files)
    offer = programs.offer(release, tmp_path)
    assert offer is not None and offer.engine is not None
    assert offer.interface.name == "interface-windows-x86_64"
    assert offer.engine.name == "engine-windows-x86_64"
    assert offer.folder == tmp_path / "omphys-gui-1.5.0"
    only_linux = notice.Release("1.5.0", release.date, False, "https://x", files[:2])
    assert programs.offer(only_linux, tmp_path) is None


def test_the_installer_gets_its_folder_last_and_without_quotes() -> None:
    folder = Path("C:/José da Silva/omphys-gui")
    line = programs.interface_command(Path("C:/a b/x.exe"), folder)
    assert line.startswith('"')
    assert line.endswith(f"/S /InstallationType=JustMe /D={folder}")


def test_the_engine_script_has_the_options_it_is_called_with(pc: Windows) -> None:
    """Read, not run: the CI of the Windows installer runs it, with the real WSL."""
    command = programs.engine_command(
        pc.engine_script, FILE, Path("a.wsl"), "1.5.0", Path("new.json")
    )
    script = pc.engine_script.read_text(encoding="utf-8")
    given = [each for each in command[command.index("-File") + 2 :] if each.startswith("-")]
    assert given == ["-WslFile", "-Version", "-Sha256", "-EngineFile"]
    for name in (*given, "-InstallLocation"):
        assert f"[string]${name[1:]} = ''" in script
    assert f"SmokeFailed    = {FAILED_TRIAL}\n" in script
    assert programs._MUTEX in script


def test_what_a_program_says_is_kept(pc: Windows) -> None:
    code = "print('one'); print('ERROR: two'); print('three'); raise SystemExit(4)"
    assert pc._run([sys.executable, "-c", code], "x") == Ran(4, "ERROR: two")
    assert pc._run([sys.executable, "-c", "print('omphys 1.5.0')"], "x") == Ran(0, "omphys 1.5.0")
    assert pc._run([str(pc.place.updates / "none.exe")], "x").code == -1


def test_a_program_that_takes_too_long_or_a_window_that_closes_is_not_waited_for(
    pc: Windows,
) -> None:
    sleep = [sys.executable, "-c", "import time; time.sleep(5)"]
    assert "did not end" in pc._run(sleep, "x", timeout=0.0).detail
    pc.closing.set()
    assert pc._run(sleep, "y").code == -1


@windows
def test_an_installer_that_runs_is_seen(pc: Windows) -> None:
    pc.place.downloads.mkdir(parents=True)
    program = pc.place.downloads / "Omphys-GUI-1.5.0.exe"
    shutil.copyfile(Path(os.environ["SYSTEMROOT"]) / "System32/PING.EXE", program)
    assert not pc.installing()
    running = subprocess.Popen([program, "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL)
    try:
        assert pc.installing()
    finally:
        running.kill()
        running.wait()


@windows
def test_the_lock_of_the_engine_script_is_seen() -> None:
    import ctypes

    name = "Local\\Omphys.Install.Test"
    assert not programs._mutex_exists(name)
    kernel = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined,unused-ignore]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel.CreateMutexW(None, False, name)
    assert programs._mutex_exists(name)
    kernel.CloseHandle(ctypes.c_void_p(handle))


def test_a_folder_without_uninstaller_is_deleted(pc: Windows, tmp_path: Path) -> None:
    folder = tmp_path / "half"
    (folder / "Lib").mkdir(parents=True)
    (folder / "Lib" / "a.py").touch()
    pc.discard(folder)
    assert not folder.exists()


def test_who_only_tells_does_not_take_the_installation() -> None:
    """ADR 0074 §7: no other part of the updates imports ``install``; none has Qt or Omphys."""
    installation = {"install", "install_files", "install_programs", "install_record"}
    installation |= {"engine_setup"}  # it installs too: who tells must not take it either
    for path in (ROOT / "gui/src/omphys_gui/update").glob("*.py"):
        imported = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                imported |= {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported |= {f"{node.module}.{alias.name}" for alias in node.names}
        ours = {name for name in imported if name.startswith(("omphys", "PySide6"))}
        assert all(name.startswith("omphys_gui.update") for name in ours), path.name
        if path.stem not in installation:
            assert not any(installation & set(name.split(".")) for name in ours), path.name
