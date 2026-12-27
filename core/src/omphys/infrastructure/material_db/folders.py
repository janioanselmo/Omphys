"""Where library materials are looked up: the one rule for every command and for the GUI."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

DEFAULT_MATERIAL_FOLDERS = (Path("materials"), Path("data") / "materials")
"""Folders searched for materials, relative to the model file and then to the current folder."""

_PACKAGE = Path(__file__).resolve().parents[2]


def shipped_library(package: Path | None = None) -> Path:
    """Return the folder of the material library that comes with Omphys.

    Parameters
    ----------
    package : Path, optional
        The folder of the ``omphys`` package; the one running by default.

    Returns
    -------
    Path
        ``data/materials`` in the package. In a checkout (an editable install), whose package
        has no copy, the one at the root of the repository.
    """
    package = package or _PACKAGE
    inside = package / "data" / "materials"
    checkout = package.parents[2] / "data" / "materials"  # <root>/core/src/omphys
    return checkout if checkout.is_dir() and not inside.is_dir() else inside


def material_search_folders(base_folder: Path, given: Iterable[str | Path] = ()) -> list[Path]:
    """Return the folders searched for library materials, in order; the first match wins.

    Parameters
    ----------
    base_folder : Path
        The folder of the model.
    given : iterable of str or Path, optional
        Folders asked for (``--materials``), searched before the others.

    Returns
    -------
    list of Path
        Those given; ``materials/`` and ``data/materials/`` in the model's folder, then in the
        current one; last, the library that comes with Omphys, so that a user's file wins.
    """
    folders = [Path(folder) for folder in given]
    for base in (base_folder, Path.cwd()):
        folders.extend(base / folder for folder in DEFAULT_MATERIAL_FOLDERS)
    folders.append(shipped_library())
    return list(dict.fromkeys(folders))
