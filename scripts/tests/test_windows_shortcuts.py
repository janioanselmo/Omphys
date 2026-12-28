"""The shortcut that the versions of the GUI share on Windows, with folders of the test."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

if sys.platform != "win32":
    pytest.skip("shortcuts of Windows", allow_module_level=True)

SCRIPT = Path(__file__).resolve().parents[2] / "installer/constructor/shortcuts_windows.py"


def _make_link(link: Path, program: Path, arguments: str = "-s -m omphys_gui") -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    code = (
        "$l = (New-Object -ComObject WScript.Shell).CreateShortcut($env:L);"
        "$l.TargetPath = $env:T; $l.Arguments = $env:A; $l.Save()"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", code],
        env={**os.environ, "L": str(link), "T": str(program), "A": arguments},
        check=True,
    )


class _Pc:
    """Two versions installed side by side, under a folder with a space and accents."""

    def __init__(self, module: ModuleType, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.module = module
        self.start = folder / "Menu Iniciar" / "Omphys GUI" / "Omphys.lnk"
        self.desktop = folder / "Área de trabalho" / "Omphys.lnk"
        self.pin = folder / "TaskBar" / "Omphys 1.4.0.lnk"
        self.old, self.new = folder / "omphys-gui-1.5.0", folder / "omphys-gui-1.6.0"
        self.listed = [self.old, self.new]
        for prefix in self.listed:
            (prefix / "Menu").mkdir(parents=True)
            (prefix / "Menu/omphys-gui.json").write_text(json.dumps({"menu_name": "Omphys GUI"}))
            for name in ("pythonw.exe", "Uninstall-Omphys-GUI.exe"):
                (prefix / name).write_bytes(b"")
        monkeypatch.setattr(module, "shortcuts", lambda: (self.start, self.desktop))
        monkeypatch.setattr(module, "pins", lambda: self.pin.parent.glob("*.lnk"))
        monkeypatch.setattr(
            module,
            "other_versions",
            lambda prefix: [p for p in reversed(self.listed) if p != prefix],
        )
        monkeypatch.setattr(module, "subprocess", SimpleNamespace(run=self._menuinst))

    def _menuinst(self, command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        """What ``_conda.exe constructor --make-menus`` does."""
        self.make(Path(command[command.index("--prefix") + 1]))
        return subprocess.CompletedProcess(command, 0)

    def make(self, prefix: Path) -> None:
        for link in (self.start, self.desktop):
            _make_link(link, prefix / "pythonw.exe")

    def opens(self) -> set[str]:
        links = (self.start, self.desktop, self.pin)
        return {Path(self.module.read_link(x)[0]).parent.name for x in links if x.exists()}


@pytest.fixture
def pc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Pc:
    spec = importlib.util.spec_from_file_location("omphys_shortcuts_windows", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return _Pc(module, tmp_path / "José da Silva", monkeypatch)


def test_the_new_version_takes_the_shortcut_and_the_pinned_icon(pc: _Pc) -> None:
    _make_link(pc.pin, pc.old / "pythonw.exe")
    other = pc.pin.with_name("Outro.lnk")
    _make_link(other, pc.old / "pythonw.exe", "-m idlelib")
    pc.make(pc.new)
    pc.module.installed(pc.new)
    assert pc.opens() == {"omphys-gui-1.6.0"}
    assert pc.module.points_into(other, pc.old)  # of another program


def test_removing_the_old_version_leaves_the_shortcut_of_the_new(pc: _Pc) -> None:
    pc.make(pc.new)
    pc.module.uninstalling(pc.old)
    assert pc.opens() == {"omphys-gui-1.6.0"}
    assert pc.start.exists() and pc.desktop.exists()
    assert not (pc.old / "Menu/omphys-gui.json").exists()  # nothing for menuinst to remove


def test_removing_the_new_version_gives_the_shortcut_back(pc: _Pc) -> None:
    pc.make(pc.new)
    _make_link(pc.pin, pc.new / "pythonw.exe")
    pc.module.uninstalling(pc.new)
    assert pc.opens() == {"omphys-gui-1.5.0"}


def test_a_version_without_its_uninstaller_gives_the_pinned_icon_back_too(pc: _Pc) -> None:
    """Its installer stopped after the shortcuts, or its uninstaller in the middle (ADR 0074)."""
    pc.make(pc.new)
    _make_link(pc.pin, pc.new / "pythonw.exe")
    (pc.new / "Uninstall-Omphys-GUI.exe").unlink()
    pc.module.uninstalling(pc.new)
    assert pc.opens() == {"omphys-gui-1.5.0"}


def test_removing_the_last_version_removes_the_shortcut(pc: _Pc) -> None:
    pc.make(pc.new)
    pc.listed.remove(pc.old)
    pc.module.uninstalling(pc.new)
    assert not pc.start.parent.exists()
    assert not pc.desktop.exists()


def test_a_file_that_is_no_shortcut_points_nowhere(pc: _Pc, tmp_path: Path) -> None:
    broken = tmp_path / "x.lnk"
    broken.write_bytes(b"no")
    assert pc.module.read_link(broken) == ("", "")
    assert not pc.module.points_into(tmp_path / "none.lnk", pc.new)
