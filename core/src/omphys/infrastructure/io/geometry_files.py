"""``GeometryFiles`` adapter: the hash of the files a ``geometry.source`` names (ADR 0031)."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from omphys.application.ports.sweep import GeometryInputs
from omphys.infrastructure.io.meshes import MeshFileError

FILE_KEYS = ("cad", "freecad", "mesh")
"""Keys of ``geometry.source`` that name a file, or a list of them."""


class HashedGeometryFiles:
    """Hash the files of a geometry, reading each one once in the life of this object.

    Make one per sweep: a file changed after its first reading is not seen.
    """

    def __init__(self) -> None:
        self._hashes: dict[Path, str | None] = {}

    def inputs(self, source: Mapping[str, Any] | None, base_dir: Path) -> GeometryInputs:
        """Return the files of ``source`` with the hashes that a run records of them.

        For a FreeCAD document, that is the document as saved: the cells that the model
        sets are in the model file.
        """
        files: list[tuple[str, str | None]] = []
        data: list[tuple[str, str | None]] = []
        for key in FILE_KEYS:
            given = (source or {}).get(key)
            for name in given if isinstance(given, list) else [given]:
                if isinstance(name, str):
                    path = base_dir / name
                    files.append((name, self._hash(path)))
                    if key == "mesh" and path.suffix.lower() == ".xdmf":
                        data += self._data_files(path)
        return GeometryInputs(tuple(files), tuple(data))

    def _data_files(self, path: Path) -> list[tuple[str, str | None]]:
        from omphys.infrastructure.io.meshes.xdmf_grid import hdf5_files  # loads the XML modules

        try:
            names = hdf5_files(path)
        except MeshFileError:  # the run says it
            return []
        folder = path.parent.resolve()
        places = [(folder / name).resolve() for name in names]
        return [
            (place.relative_to(folder).as_posix(), self._hash(place))
            for place in places
            if place.is_relative_to(folder)  # a run refuses the others
        ]

    def _hash(self, path: Path) -> str | None:
        path = path.resolve()
        if path not in self._hashes:
            try:
                with path.open("rb") as stream:
                    self._hashes[path] = hashlib.file_digest(stream, "sha256").hexdigest()
            except OSError:
                self._hashes[path] = None
        return self._hashes[path]
