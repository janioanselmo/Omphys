r"""Run what an update runs, for real, on a machine that may be changed: the CI only.

The rest of the update is tested with a false PC (gui/tests/test_install.py); here are its own
commands, with Windows PowerShell, WSL and the installer
(.github/workflows/installer-windows.yml)::

    python smoke_update.py engine <Omphys-X.Y.Z.wsl> X.Y.Z
    python smoke_update.py interface <Omphys-GUI-X.Y.Z-Windows-x86_64.exe> <folder>
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

from omphys_gui.update import old_versions as old
from omphys_gui.update.install import Place
from omphys_gui.update.install_files import File
from omphys_gui.update.install_programs import Windows

ROOT = Path(__file__).resolve().parents[3]


def engine(pc: Windows, path: Path, version: str) -> None:
    """Install an engine beside the one in use, which stays so."""
    before = pc.place.engine_file.read_bytes()
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    file = File(path.name, "https://x", path.stat().st_size, digest, 1)
    draft = pc.place.updates / "engine-new.json"

    wrong = File(path.name, "https://x", file.size, "0" * 64, 1)
    ran = pc.install_engine(wrong, path, version, draft)
    print(ran)
    assert ran.code == 6, "another SHA-256"
    assert not draft.exists()

    ran = pc.install_engine(file, path, version, draft)
    print(ran)
    assert ran.code == 0
    assert pc.place.engine_file.read_bytes() == before, "the engine in use changed"
    name = json.loads(draft.read_text(encoding="utf-8"))["wsl_distribution"]
    print(name, old.distributions(pc.wsl))
    assert name == f"Omphys-{version}"
    assert {name, "Omphys"} <= set(old.distributions(pc.wsl))
    assert old.Engine(name, version) in old.engines(pc.wsl, pc.place.engines)
    said = old.look_inside(pc.wsl, name, "trial", as_root=False)
    assert "solved" in said, said
    assert "done" in said, said
    assert not pc.installing()


def interface(pc: Windows, path: Path, folder: Path) -> None:
    """Install an interface, try it, and delete it as if its installer had stopped at the end."""
    ran = pc.install_interface(path, folder)
    print(ran)
    assert ran.code == 0
    assert (folder / old.UNINSTALLER).is_file()
    ran = pc.try_interface(folder)
    print(ran)
    assert ran.code == 0
    # The shortcut is made before the uninstaller: a stop between them leaves this.
    (folder / old.UNINSTALLER).unlink()
    pc.discard(folder)
    assert not folder.exists()


def main() -> None:
    """Do what the first argument says."""
    updates = Path(tempfile.mkdtemp(prefix="omphys update "))
    place = Place(
        updates=updates,
        engines=old.record_folder(),
        engine_file=Path(os.environ["APPDATA"]) / "Omphys" / "engine.json",
        documents=updates,
        engine_disk=updates,
    )
    pc = Windows(place, ROOT / "installer" / "windows" / "Install-Omphys.ps1")
    path = Path(sys.argv[2]).resolve()
    if sys.argv[1] == "engine":
        engine(pc, path, sys.argv[3])
    else:
        interface(pc, path, Path(sys.argv[3]))


if __name__ == "__main__":
    main()
