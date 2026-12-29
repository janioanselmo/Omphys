"""Build a report of your own and write it with the writer of ``omphys report`` (ADR 0047).

A :class:`ReportDocument` is plain data: sections with texts, tables and pictures.
:func:`write_report` renders it, as one HTML file with its pictures inside, or as Markdown. The
graphical interface makes its report so. :func:`made_by` and :func:`library_fingerprint` tell
whether what a run used is still what is there.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from omphys.application.ports.documents import DocumentError
from omphys.application.ports.report import (
    Curve,
    Picture,
    Plot,
    ReportDocument,
    Section,
    Table,
    WrittenReport,
)
from omphys.application.use_cases.run_model import model_fingerprint, source_fingerprint
from omphys.application.use_cases.validate_model import ValidationReport
from omphys.domain.materials import MaterialId
from omphys.domain.shared.errors import DomainError
from omphys.infrastructure.io.report import ReportFileWriter
from omphys.infrastructure.material_db.folders import material_search_folders
from omphys.infrastructure.material_db.yaml_library import YamlMaterialLibrary
from omphys.interfaces.documents import document_reader

__all__ = [
    "Curve",
    "Picture",
    "Plot",
    "ReportDocument",
    "Section",
    "Table",
    "WrittenReport",
    "library_fingerprint",
    "made_by",
    "write_report",
]


def write_report(document: ReportDocument, path: str | Path) -> WrittenReport:
    """Write a report: ``.html`` gives one HTML file with its pictures inside, else Markdown.

    Parameters
    ----------
    document : ReportDocument
        What it says.
    path : str or Path
        The file, which is replaced.

    Raises
    ------
    OSError
        If the file cannot be written.
    """
    return ReportFileWriter().write(document, Path(path), plots=True)


def made_by(
    manifest: Mapping[str, Any], model: ValidationReport, *, exactly: bool = False
) -> bool:
    """Whether a model as it is now is the one that gave some results.

    The saved views do not count, nor the comments and the order of the keys. A run with other
    values for the parameters (``--set``) is still of the same model.

    Parameters
    ----------
    manifest : mapping
        The run's ``manifest.json``.
    model : ValidationReport
        What :func:`omphys.interfaces.api.validate` or ``validate_text`` returned.
    exactly : bool, optional
        Also ask for the same values of the parameters.
    """
    run = manifest.get("model")
    if not isinstance(run, Mapping) or model.data is None:
        return False
    if run.get("sha256") == model_fingerprint(model.data):
        return True
    written = run.get("source_sha256")
    return not exactly and written is not None and written == source_fingerprint(model.source)


def library_fingerprint(
    material: str, folder: str | Path, material_folders: Iterable[str | Path] = ()
) -> str | None:
    """Return the SHA-256 of the file of a library material; ``None`` if there is none.

    The manifest of a run has it for each material it used (``library_materials``).

    Parameters
    ----------
    material : str
        Its name in the library, such as ``metals/copper``.
    folder : str or Path
        The model's folder.
    material_folders : iterable of str or Path, optional
        More folders to look in.
    """
    folders = material_search_folders(Path(folder), material_folders)
    library = YamlMaterialLibrary(folders, document_reader())
    try:
        name = MaterialId(material)
        library.get(name)
    except (DomainError, DocumentError):
        return None
    return library.sha256(name)
