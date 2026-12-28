"""How this Omphys was installed, and the command that updates it (ADR 0074, section 6).

It only looks: an environment that Omphys did not make is never changed.
"""

from __future__ import annotations

import json
import platform
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum, auto
from importlib import metadata
from pathlib import Path

GUI = "omphys-gui"
IMAGE = "ghcr.io/janioanselmo/omphys"

INSTALLER_FILE = Path("share", "omphys", "licences.md")
"""What every installer of Omphys leaves in its folder, and nothing else does."""


class Way(Enum):
    """How the interface was installed."""

    INSTALLER = auto()
    PIP = auto()
    PIPX = auto()
    UV = auto()
    UV_TOOL = auto()
    CONDA = auto()
    SOURCE = auto()
    """From a checkout of the repository: whoever has one knows how to update it."""
    UNKNOWN = auto()


@dataclass(frozen=True, slots=True)
class Installed:
    """How the interface was installed.

    Parameters
    ----------
    way : Way
        By what.
    folder : Path
        The environment.
    packages : tuple of str
        The Omphys packages in it.
    """

    way: Way
    folder: Path
    packages: tuple[str, ...] = (GUI,)

    @property
    def command(self) -> str:
        """The command that updates it, or an empty text when no single one does."""
        names = " ".join(self.packages)
        return {
            Way.PIP: f"python -m pip install --upgrade {names}",
            Way.PIPX: f"pipx upgrade --include-injected {GUI}",
            Way.UV: f"uv pip install --upgrade {names}",
            Way.UV_TOOL: f"uv tool upgrade {GUI}",
            Way.CONDA: f"conda update --channel conda-forge {names}",
        }.get(self.way, "")


def look(
    prefix: Path | None = None, distributions: Iterable[metadata.Distribution] | None = None
) -> Installed:
    """Find how the running interface was installed.

    Parameters
    ----------
    prefix : Path, optional
        The environment; that of this Python by default.
    distributions : iterable of Distribution, optional
        The packages installed in it.
    """
    folder = Path(sys.prefix) if prefix is None else prefix
    found: dict[str, metadata.Distribution] = {}
    for each in metadata.distributions() if distributions is None else distributions:
        name = re.sub(r"[-_.]+", "-", str(each.metadata["Name"])).lower()
        if name == "omphys" or name.startswith("omphys-"):
            found.setdefault(name, each)  # the first is the one that Python imports
    packages = tuple(sorted(found)) or (GUI,)
    return Installed(_way(folder, found.get(GUI)), folder, packages)


def _way(folder: Path, gui: metadata.Distribution | None) -> Way:
    if (folder / INSTALLER_FILE).is_file():
        return Way.INSTALLER
    if gui is None or _from_source(gui):
        return Way.SOURCE
    if (folder / "uv-receipt.toml").is_file():
        return Way.UV_TOOL
    if (folder / "pipx_metadata.json").is_file():
        return Way.PIPX
    tool = (gui.read_text("INSTALLER") or "").strip().lower()
    return {"pip": Way.PIP, "uv": Way.UV, "conda": Way.CONDA}.get(tool, Way.UNKNOWN)


def _from_source(package: metadata.Distribution) -> bool:
    """Whether a package came from a folder or a repository, not from a file (PEP 610)."""
    try:
        origin = json.loads(package.read_text("direct_url.json") or "{}")
    except ValueError:
        return False
    return isinstance(origin, dict) and ("dir_info" in origin or "vcs_info" in origin)


def image_command(version: str) -> str:
    """Return the command that brings the image of an engine that runs in Docker."""
    return f"docker pull {IMAGE}:{version}"


def this_system() -> str:
    """Return the name that the list of files gives to this system, as ``windows-x86_64``."""
    system = {"Darwin": "macos"}.get(platform.system(), platform.system().lower())
    machine = platform.machine().lower()
    return f"{system}-{'x86_64' if machine == 'amd64' else machine}"
