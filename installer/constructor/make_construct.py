r"""Prepare the conda ``constructor`` input of the Omphys installer (ADR 0030, Decision 4).

The installer holds exactly what the engine image holds (``docker/Dockerfile``):

- the conda packages of ``conda-lock.yml`` for one platform, as an explicit list
  (``@EXPLICIT``, URL and MD5 of every file), so constructor installs the lock and
  solves nothing;
- the Omphys wheels of the release and the PyPI dependencies pinned by ``uv.lock``
  (``docker/export-requirements.sh``), as wheel files bundled in the installer and
  installed offline by ``post_install.sh`` (``pip --no-index --no-deps``), until the
  packages are on conda-forge (ADR 0030, note of 2026-12-11);
- ``LICENSE`` plus the licence inventory on the licence page (ADR 0030, section 5), and the
  texts of the LGPL and GPL 3 (``licences/``), which the wheels of Qt for Python leave out.

``win-64`` is the installer of the GUI alone (ADR 0036, PR 14), an ``.exe`` (NSIS): Python from
``gui-windows-lock.yml`` and everything else as wheels; no FEM engine, which runs in WSL.

Usage, from the repository root (the wheels folder holds every ``*.whl`` to bundle)::

    uv run python installer/constructor/make_construct.py --version X.Y.Z \
        --wheels <wheels> --inventory <licences.md> --output <build-folder>
    constructor <build-folder>

Only files are written; nothing is downloaded.
"""

from __future__ import annotations

import argparse
import json
import shutil
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

INSTALLER_NAME = "Omphys"
"""Constructor's ``name``: the installer is ``Omphys-<version>-<OS>-<arch>.sh``."""

GUI_INSTALLER_NAME = "Omphys-GUI"
"""The same for Windows, whose installer has the GUI and no engine."""

PLATFORMS = {
    "linux-64": "Linux-x86_64",
    "osx-arm64": "MacOSX-arm64",
    "win-64": "Windows-x86_64",
}
"""Platforms with an installer, with constructor's suffix for the file name."""

WINDOWS = "win-64"

EXPLICIT_FILE = "explicit.txt"
LICENCE_FILE = "LICENSE.txt"
LICENCE_TEXTS = ("GPL-3.0.txt", "LGPL-3.0.txt")
MENU_FILE = "omphys-gui.json"
ICON_FILE = "omphys.ico"
WHEELS_DIR = "share/omphys/wheels"
"""Where the bundled wheels land inside the installed prefix."""


class InstallerError(ValueError):
    """The installer cannot be prepared from the given inputs."""


def lock_file(platform: str) -> Path:
    """Return the conda-lock file an installer for ``platform`` is built from."""
    return HERE / "gui-windows-lock.yml" if platform == WINDOWS else ROOT / "conda-lock.yml"


def explicit_lines(lock: Mapping[str, Any], platform: str) -> list[str]:
    """Return the explicit specification (``@EXPLICIT``) of ``platform`` in a conda-lock file.

    Parameters
    ----------
    lock : mapping
        The parsed ``conda-lock.yml`` (version 1).
    platform : str
        A conda platform (``linux-64``).

    Returns
    -------
    list of str
        ``@EXPLICIT`` followed by one ``<url>#<md5>`` per conda package, in the lock's order.

    Raises
    ------
    InstallerError
        If the lock is not version 1, does not cover ``platform``, lists PyPI packages
        for it (they would not be installed) or a package lacks its URL or MD5.
    """
    if lock.get("version") != 1:
        msg = f"conda-lock file version {lock.get('version')!r}, expected 1"
        raise InstallerError(msg)
    platforms = lock.get("metadata", {}).get("platforms", [])
    if platform not in platforms:
        msg = f"the lock covers {platforms}, not {platform!r}"
        raise InstallerError(msg)
    lines = ["@EXPLICIT"]
    for package in lock.get("package", []):
        if package.get("platform") != platform or package.get("optional", False):
            continue
        name = package.get("name", "?")
        if package.get("manager") != "conda":
            msg = f"{name} comes from {package.get('manager')!r}; the installer takes conda only"
            raise InstallerError(msg)
        url = package.get("url", "")
        md5 = package.get("hash", {}).get("md5", "")
        if not url or not md5:
            msg = f"{name} has no URL or MD5 in the lock"
            raise InstallerError(msg)
        lines.append(f"{url}#{md5}")
    if len(lines) == 1:
        msg = f"no conda package for {platform} in the lock"
        raise InstallerError(msg)
    return lines


def construct(version: str, wheels: Iterable[str], platform: str = "linux-64") -> dict[str, Any]:
    """Return constructor's ``construct.yaml`` for the Omphys installer.

    Parameters
    ----------
    version : str
        The Omphys version (``1.0.0``).
    wheels : iterable of str
        File names of the wheels to bundle, relative to the build folder's ``wheels/``.
    platform : str, optional
        The conda platform of the installer.

    Returns
    -------
    dict
        The ``construct.yaml`` content; paths are relative to the build folder.
    """
    data: dict[str, Any] = {
        "name": INSTALLER_NAME,
        "version": version,
        "company": "Omphys",
        "installer_type": "sh",
        # The exact lock: constructor creates the environment from the explicit list.
        "environment_file": EXPLICIT_FILE,
        "channels": ["conda-forge"],
        "license_file": LICENCE_FILE,
        # A new prefix per version (ADR 0030, Decision 6): installs side by side.
        "default_prefix": f"$HOME/omphys-{version}",
        "post_install": "post_install.sh",
        "extra_files": [{f"wheels/{name}": f"{WHEELS_DIR}/{name}"} for name in sorted(wheels)]
        + [{"licences.md": "share/omphys/licences.md"}]
        + [{f"licences/{name}": f"share/licenses/qt/{name}"} for name in LICENCE_TEXTS],
        # No conda in the prefix: nothing to initialise, no .condarc to write.
        "initialize_conda": False,
        "initialize_by_default": False,
        "write_condarc": False,
        "keep_pkgs": False,
    }
    if platform == WINDOWS:
        folder = f"omphys-gui-{version}"
        data |= {
            "name": GUI_INSTALLER_NAME,
            "installer_type": "exe",
            "uninstall_name": f"Omphys GUI {version}",
            # Per user, without administrator rights; a folder per version here too.
            "default_prefix": f"%LOCALAPPDATA%\\Programs\\{folder}",
            "default_prefix_domain_user": f"%LOCALAPPDATA%\\Programs\\{folder}",
            "default_prefix_all_users": f"%ALLUSERSPROFILE%\\{folder}",
            # User names have spaces; nothing installed here minds them.
            "check_path_spaces": False,
            "post_install": "post_install.bat",
            # Of the installer, the uninstaller and the entry in the list of programs.
            "icon_image": ICON_FILE,
            # The shortcut is not of a conda package: post_install makes it.
            "menu_packages": [],
            # Leave the user's other Pythons and condas alone.
            "register_python": False,
            "register_envs": False,
            "conclusion_text": CONCLUSION,
        }
        data["extra_files"] += [
            {"post_install.py": "share/omphys/post_install.py"},
            {MENU_FILE: f"Menu/{MENU_FILE}"},
            {ICON_FILE: f"Menu/{ICON_FILE}"},
        ]
    return data


CONCLUSION = """Omphys GUI is installed
Open it from the desktop or the Start menu: Omphys.

To run a model it needs the engine, installed apart in WSL by Install-Omphys.ps1. How to:
https://janioanselmo.github.io/Omphys/how-to/use-on-windows.html
"""
"""The last page of the Windows installer: a title and the text."""


def gui_version(wheels: Iterable[str], default: str) -> str:
    """Return the version in the file name of the ``omphys-gui`` wheel, or ``default``.

    An installer built for a pull request has another name (``dev-<commit>``).
    """
    for name in wheels:
        if name.startswith("omphys_gui-"):
            return name.split("-")[1]
    return default


def menu(version: str, gui: str) -> dict[str, Any]:
    """Return the Start menu entry and the desktop shortcut of the GUI, in menuinst's format.

    ``gui`` is the version of the ``omphys-gui`` package: the program gives Windows the same
    identity (``omphys_gui.qt.icon``), so its window belongs to this shortcut in the taskbar.

    The folder in the Start menu is of this version alone. Up to 1.4.0 all versions shared the
    folder ``Omphys``, and on one PC it was gone, with the shortcut of 1.4.0, after uninstalling
    1.3.1. The cause is not known: menuinst 2.5.2 removes only an empty folder, and on a clean
    Windows the shortcut of 1.4.0 stays. With a folder each, no version depends on another's.

    ``-s`` leaves out the packages the user installed with ``pip install --user`` for another
    Python of the same version, which would come before the installed ones.
    """
    return {
        "$schema": "https://json-schema.org/draft-07/schema",
        "$id": "https://schemas.conda.io/menuinst-1.schema.json",
        "menu_name": f"Omphys {version}",
        "menu_items": [
            {
                "name": f"Omphys {version}",
                "description": "Build, validate and run multiphysics models",
                "activate": False,
                "terminal": False,
                "command": ["{{ PREFIX }}/pythonw.exe", "-s", "-m", "omphys_gui"],
                "icon": f"{{{{ MENU_DIR }}}}/{ICON_FILE}",
                "platforms": {
                    "win": {
                        "desktop": True,
                        "quicklaunch": False,
                        "app_user_model_id": f"Omphys.GUI.{gui}",
                    }
                },
            }
        ],
    }


def ascii_text(text: str) -> str:
    """Return ``text`` in ASCII, which constructor requires of the licence page.

    Accents are dropped (``é`` → ``e``), a few symbols spelled out and anything else
    replaced by ``?``; the full UTF-8 inventory is installed beside it.
    """
    for symbol, spelled in {
        "≥": ">=",
        "≤": "<=",
        "\u2014": "--",
        "\u2013": "-",
        "\u2192": "->",
    }.items():
        text = text.replace(symbol, spelled)
    decomposed = unicodedata.normalize("NFKD", text)
    kept = "".join(char for char in decomposed if not unicodedata.combining(char))
    return kept.encode("ascii", errors="replace").decode("ascii")


def licence_text(licence: str, inventory: str) -> str:
    """Return the licence page (ASCII): Omphys's ``LICENSE``, then the licence inventory."""
    rule = "=" * 79
    return ascii_text(
        f"{licence.rstrip()}\n\n{rule}\n"
        "Third-party software bundled in this installer (licence inventory; the full text,\n"
        "in UTF-8, is installed as <prefix>/share/omphys/licences.md)\n"
        f"{rule}\n\n{inventory.rstrip()}\n"
    )


def prepare(
    version: str,
    wheels: Sequence[Path],
    inventory: Path,
    output: Path,
    lock: Path | None = None,
    platform: str = "linux-64",
) -> Path:
    """Write the build folder for constructor and return its ``construct.yaml``.

    Parameters
    ----------
    version : str
        The Omphys version.
    wheels : sequence of Path
        Every wheel to bundle (the Omphys wheels and their pinned PyPI dependencies).
    inventory : Path
        The licence inventory (Markdown, ``docker/licence_inventory.py --installer``).
    output : Path
        The build folder; created, and emptied first if it exists.
    lock : Path, optional
        The conda-lock file; that of the platform by default.
    platform : str, optional
        The conda platform of the installer.

    Raises
    ------
    InstallerError
        If the platform is not supported, no Omphys wheel is given or the lock is unusable.
    """
    if platform not in PLATFORMS:
        msg = f"no installer for {platform!r}; supported: {sorted(PLATFORMS)}"
        raise InstallerError(msg)
    names = [wheel.name for wheel in wheels]
    if not any(name.startswith("omphys-") for name in names):
        msg = "no omphys-*.whl among the wheels"
        raise InstallerError(msg)
    if len(set(names)) != len(names):
        msg = "two wheels with the same file name"
        raise InstallerError(msg)
    data = yaml.safe_load((lock or lock_file(platform)).read_text(encoding="utf-8"))
    lines = explicit_lines(data, platform)
    if output.exists():
        shutil.rmtree(output)
    (output / "wheels").mkdir(parents=True)
    for wheel in wheels:
        shutil.copy2(wheel, output / "wheels" / wheel.name)
    (output / EXPLICIT_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    inventory_text = inventory.read_text(encoding="utf-8")
    (output / "licences.md").write_text(inventory_text, encoding="utf-8", newline="\n")
    licence = (ROOT / "LICENSE").read_text(encoding="utf-8")
    windows = platform == WINDOWS
    (output / LICENCE_FILE).write_text(
        licence_text(licence, inventory_text),
        encoding="utf-8",
        newline="\r\n" if windows else "\n",
    )
    shutil.copytree(HERE / "licences", output / "licences")
    if windows:
        script = (HERE / "post_install_windows.bat").read_text(encoding="ascii")
        (output / "post_install.bat").write_text(script, encoding="ascii", newline="\r\n")
        shutil.copy2(HERE / "post_install_windows.py", output / "post_install.py")
        shutil.copy2(ROOT / "gui/src/omphys_gui/icons" / ICON_FILE, output / ICON_FILE)
        entry = json.dumps(menu(version, gui_version(names, version)), indent=2)
        (output / MENU_FILE).write_text(entry + "\n", encoding="utf-8", newline="\n")
    else:
        shutil.copy2(HERE / "post_install.sh", output / "post_install.sh")
    target = output / "construct.yaml"
    target.write_text(
        yaml.safe_dump(construct(version, names, platform), sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )
    return target


def main(argv: Sequence[str] | None = None) -> None:
    """Command line: see the module's docstring."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--version", required=True, help="Omphys version (X.Y.Z)")
    parser.add_argument("--wheels", type=Path, required=True, help="Folder with the *.whl")
    parser.add_argument("--inventory", type=Path, required=True, help="Licence inventory")
    parser.add_argument("--output", type=Path, required=True, help="Build folder")
    parser.add_argument("--lock", type=Path, help="Default: the lock of the platform")
    parser.add_argument("--platform", default="linux-64", choices=sorted(PLATFORMS))
    args = parser.parse_args(argv)
    version = args.version.removeprefix("v")
    wheels = sorted(args.wheels.glob("*.whl"))
    target = prepare(version, wheels, args.inventory, args.output, args.lock, args.platform)
    print(f"{target} ({len(wheels)} wheels; installer {installer_file(version, args.platform)})")


def installer_file(version: str, platform: str = "linux-64") -> str:
    """Return the installer's file name, as constructor writes it."""
    if platform == WINDOWS:
        return f"{GUI_INSTALLER_NAME}-{version}-{PLATFORMS[platform]}.exe"
    return f"{INSTALLER_NAME}-{version}-{PLATFORMS[platform]}.sh"


if __name__ == "__main__":
    main()
