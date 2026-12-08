"""Public Python API.

Keep this module small and stable (SemVer, RNF-10): it is what notebooks,
scripts, the CLI and future GUIs rely on.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from omphys import __version__
from omphys.application.use_cases.list_modules import ModuleReport, list_modules
from omphys.application.use_cases.validate_model import ValidationReport, validate_model
from omphys.infrastructure.io.yaml_reader import YamlDocumentReader
from omphys.infrastructure.material_db.yaml_library import YamlMaterialLibrary
from omphys.infrastructure.plugins.entry_points import EntryPointModuleSource
from omphys.infrastructure.plugins.physics_catalog import EntryPointPhysicsCatalog

DEFAULT_MATERIAL_FOLDERS = (Path("materials"), Path("data") / "materials")
"""Folders searched for materials, relative to the model file and then to the current folder."""


def installed_modules() -> ModuleReport:
    """Return the installed modules and any problem found with them.

    Examples
    --------
    >>> from omphys.interfaces.api import installed_modules
    >>> report = installed_modules()
    >>> isinstance(report.ok, bool)
    True
    """
    return list_modules(EntryPointModuleSource(core_version=__version__))


def validate(path: str | Path, material_folders: Iterable[str | Path] = ()) -> ValidationReport:
    """Check a model file completely, without solving it.

    Parameters
    ----------
    path : str or Path
        The model file (YAML).
    material_folders : iterable of str or Path, optional
        Material library folders, searched first. Then ``materials/`` and
        ``data/materials/`` next to the model file and in the current folder.

    Returns
    -------
    ValidationReport
        ``report.ok``, ``report.model`` and ``report.problems``.
    """
    model_file = Path(path)
    folders = [Path(f) for f in material_folders]
    for base in (model_file.parent, Path.cwd()):
        folders.extend(base / folder for folder in DEFAULT_MATERIAL_FOLDERS)
    return validate_model(
        model_file,
        YamlDocumentReader(),
        EntryPointPhysicsCatalog(),
        YamlMaterialLibrary(dict.fromkeys(folders)),
    )


def model_schema() -> dict[str, object]:
    """Return the JSON Schema of the model file, for editor autocompletion (ADR 0004)."""
    from omphys.application.dto.schema import ModelDoc

    return ModelDoc.model_json_schema()
