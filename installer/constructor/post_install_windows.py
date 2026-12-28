r"""Post-install step of the Windows installer of the GUI (ADR 0036, PR 14); standard library only.

``post_install_windows.bat`` runs it with the installed Python. Offline: everything it installs
is inside the installer.

1. The wheels in ``share/omphys/wheels`` (the Omphys packages and their dependencies pinned by
   ``uv.lock``): ``pip install --no-index --no-deps``, as the other installers do.
2. Licence texts of the conda packages into ``share/licenses/conda/<package>/`` (the package
   cache that holds them is removed at the end).
3. The Start menu shortcut described in ``Menu/omphys-gui.json``, made by the conda-standalone
   that constructor leaves in the folder. ``shortcuts_windows.py`` then makes the icons pinned
   to the taskbar follow it, and runs again before the uninstaller (``pre_uninstall.bat``).

It does not touch the engine file (``%APPDATA%\Omphys\engine.json``): ``Install-Omphys.ps1``
writes it when it installs the engine.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path


def install_wheels(prefix: Path) -> None:
    """Install the bundled wheels with the prefix's pip, offline, and remove the files."""
    wheels = prefix / "share" / "omphys" / "wheels"
    names = sorted(path.name for path in wheels.glob("*.whl"))
    if not names:
        msg = f"no wheel in {wheels}"
        raise SystemExit(msg)
    # A list in a file: the paths of all the wheels do not fit in a Windows command line.
    listing = wheels / "wheels.txt"
    listing.write_text("".join(f"./{name}\n" for name in names), encoding="utf-8")
    options = ["--no-index", "--no-deps", "--no-cache-dir", "--disable-pip-version-check"]
    options += ["--no-warn-script-location", "--quiet", "-r", listing.name]
    subprocess.run(
        [sys.executable, "-E", "-s", "-m", "pip", "--isolated", "install", *options],
        cwd=wheels,
        check=True,
    )
    shutil.rmtree(wheels)
    print(f"Omphys: {len(names)} Python packages installed")


def copy_licences(prefix: Path) -> None:
    """Copy the licence texts of the conda packages out of the package cache."""
    target = prefix / "share" / "licenses" / "conda"
    for folder in sorted((prefix / "pkgs").glob("*/info/licenses")):
        shutil.copytree(folder, target / folder.parents[1].name, dirs_exist_ok=True)


def make_shortcut(prefix: Path) -> None:
    """Create the shortcuts of ``Menu/omphys-gui.json``: Start menu and desktop."""
    subprocess.run(
        [str(prefix / "_conda.exe"), "constructor", "--prefix", str(prefix), "--make-menus"],
        check=True,
    )
    # An icon in the taskbar is not worth a failed installation.
    script = prefix / "share" / "omphys" / "shortcuts_windows.py"
    subprocess.run([sys.executable, "-E", "-s", str(script), "installed"], check=False)


def main() -> None:
    """Run the three steps in the folder of this Python."""
    prefix = Path(sys.prefix)
    install_wheels(prefix)
    copy_licences(prefix)
    make_shortcut(prefix)


if __name__ == "__main__":
    main()
