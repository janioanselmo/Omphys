"""``MaterialRepository`` adapter: one YAML file per material in one or more folders."""

from __future__ import annotations

import hashlib
import warnings
from collections.abc import Iterable
from pathlib import Path

from pydantic import ValidationError

from omphys.application.dto.convert import to_library_material
from omphys.application.dto.schema import MaterialFileDoc
from omphys.application.ports.documents import DocumentError, DocumentReader, SourceDocument
from omphys.application.use_cases.migrating_reader import migration_warnings
from omphys.domain.materials import Material, MaterialId
from omphys.domain.shared import InvariantViolationError, UnknownEntityError
from omphys.infrastructure.io.yaml_reader import YamlDocumentReader


class YamlMaterialLibrary:
    """Materials stored as ``<root>/<id>.yaml``, e.g. ``data/materials/metals/copper.yaml``.

    Parameters
    ----------
    roots : iterable of Path
        Folders searched in order; the first match wins.
    reader : DocumentReader, optional
        File reader; YAML by default.
    """

    def __init__(self, roots: Iterable[Path], reader: DocumentReader | None = None) -> None:
        """Store the folders and the reader."""
        self._roots = tuple(roots)
        self._reader = reader or YamlDocumentReader()
        self._cache: dict[MaterialId, Material] = {}
        self._files: dict[MaterialId, Path] = {}
        self._hashes: dict[MaterialId, str] = {}

    def get(self, material_id: MaterialId) -> Material:
        """Load a material, checking its file against the schema and RNF-04.

        Raises
        ------
        UnknownEntityError
            If no folder has the file.
        DocumentError
            If the file is malformed or its id does not match its path.
        DomainError
            If it describes an invalid material.
        """
        if material_id in self._cache:
            return self._cache[material_id]
        for root in self._roots:
            path = root.joinpath(*str(material_id).split("/")).with_suffix(".yaml")
            if path.is_file():
                sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
                material = self._load(path, material_id)
                self._cache[material_id] = material
                self._files[material_id] = path
                self._hashes[material_id] = sha256
                return material
        searched = ", ".join(str(r) for r in self._roots) or "(no folder given)"
        msg = f"unknown material {str(material_id)!r}; searched: {searched}"
        raise UnknownEntityError(msg)

    def origin(self, material_id: MaterialId) -> str | None:
        """Return the file a material was read from; ``None`` if this library did not give it."""
        file = self._files.get(material_id)
        return None if file is None else str(file)

    def sha256(self, material_id: MaterialId) -> str | None:
        """Return the SHA-256 of the file named by :meth:`origin`, as it was when it was read."""
        return self._hashes.get(material_id)

    def _load(self, path: Path, material_id: MaterialId) -> Material:
        document = self._reader.read(path)
        for warning in migration_warnings(document):
            warnings.warn(str(warning), stacklevel=2)
        material = material_of(document)
        if material.id != material_id:
            msg = f"file declares id {str(material.id)!r} but lives at {str(material_id)!r}"
            raise DocumentError(msg, document.origin, document.line_of(("id",)))
        return material


def material_of(document: SourceDocument) -> Material:
    """Check a parsed material file against the schema and RNF-04.

    Raises
    ------
    DocumentError
        If the file does not describe a valid material.
    """
    try:
        doc = MaterialFileDoc.model_validate(document.data)
    except ValidationError as error:
        first = error.errors()[0]
        location = tuple(p for p in first["loc"] if isinstance(p, str | int))
        field = ".".join(str(p) for p in location)
        raise DocumentError(
            f"{field}: {first['msg']}", document.origin, document.line_of(location)
        ) from error
    try:
        return to_library_material(doc)
    except InvariantViolationError as error:
        raise DocumentError(str(error), document.origin) from error
