"""Whether the files that a model names are still the ones a finished point of a sweep read.

The fingerprint of a model has the names of its files and library materials, not what is in
them. The run manifest records that: ``geometry`` and ``coupling_data`` the hash of each file,
and ``model.library_sha256`` that of each library material (ADR 0031).
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any

from omphys.application.dto.schema import ModelDoc
from omphys.application.ports.catalogs import MaterialRepository
from omphys.application.ports.sweep import GeometryInputs
from omphys.domain.materials import MaterialId
from omphys.domain.model import SimulationModel


def library_fingerprints(document: ModelDoc, materials: MaterialRepository) -> dict[str, str]:
    """SHA-256 of the properties of each library material that a model uses, by id.

    Names, descriptions and references do not count: they change no result. A property that
    the model replaces counts all the same.
    """
    found = {}
    for name in sorted({m.library for m in document.materials.values() if m.library}):
        properties = materials.get(MaterialId(name)).properties
        # The values are frozen dataclasses in SI, whose repr is all of their content.
        content = sorted((str(p.name), repr(p.model), repr(p.valid_for)) for p in properties)
        found[name] = hashlib.sha256(repr(content).encode("utf-8")).hexdigest()
    return found


def file_changes(
    manifest: Mapping[str, Any],
    geometry: GeometryInputs,
    library: Mapping[str, str],
    model: SimulationModel,
) -> list[str]:
    """Say what is not known to be as a finished point of the same model read it.

    Parameters
    ----------
    manifest : mapping
        The manifest of the point.
    geometry : GeometryInputs
        The files of the geometry of that point, now.
    library : mapping of str to str
        :func:`library_fingerprints` of the model, now.
    model : SimulationModel
        The model, with the data of its couplings as read now.

    Returns
    -------
    list of str
        A sentence for each file that changed, cannot be read or is not in the manifest;
        empty when the results of the point still hold.
    """
    couplings = {str(c.label): c.data.sha256 for c in model.couplings if c.data is not None}
    return [
        *_geometry_changes(manifest.get("geometry"), geometry),
        *_library_changes(manifest.get("model"), library),
        *_coupling_changes(manifest.get("coupling_data"), couplings),
    ]


def _change(what: str, old: object, new: object) -> list[str]:
    """Say why a file or its content is not known to be the one of a finished point, if so."""
    if new is None:
        return [f"{what} cannot be read"]
    if old is None:
        return [f"the earlier run did not record the content of {what}"]
    return [] if old == new else [f"{what} has changed"]


def _recorded(entries: object) -> list[tuple[str, Any]]:
    """File (with ``/``) and hash of each entry of a list of a manifest."""
    if not isinstance(entries, list):
        return []
    return [
        (str(e.get("file", "")).replace("\\", "/"), e.get("sha256"))
        for e in entries
        if isinstance(e, Mapping)
    ]


def _geometry_changes(entry: object, now: GeometryInputs) -> list[str]:
    """Compare the files of a geometry with those in the manifest of a finished point.

    By content and by the names in the model, not by the folder: the results may have been
    moved with the model, or solved on another system.
    """
    if not now.files:
        return []
    entry = entry if isinstance(entry, Mapping) else {}
    old = _recorded(entry.get("files", [entry]))
    if len(old) != len(now.files):
        old = [("", None)] * len(now.files)
    changes = []
    for (_, before), (name, after) in zip(old, now.files, strict=True):
        changes += _change(f"the geometry file {name}", before, after)
    if changes:
        return changes
    data = _recorded(entry.get("data_files"))
    if not data:  # it names files, and which of them the run read is not known
        for name, after in now.data_files:
            changes += _change(f"the data file {name} of the mesh", None, after)
        return changes
    for file, before in data:
        same = [(n, h) for n, h in now.data_files if f"/{file}".endswith(f"/{n}")]
        name, after = max(same, key=lambda found: len(found[0]), default=(file, None))
        changes += _change(f"the data file {name} of the mesh", before, after)
    return changes


def _library_changes(entry: object, now: Mapping[str, str]) -> list[str]:
    """Compare the library materials with those that a finished point used."""
    old = entry.get("library_sha256") if isinstance(entry, Mapping) else None
    old = old if isinstance(old, Mapping) else {}
    return [
        change
        for name, sha256 in now.items()
        for change in _change(f"the library material {name}", old.get(name), sha256)
    ]


def _coupling_changes(entry: object, now: Mapping[str, str]) -> list[str]:
    """Compare the data files of the couplings (ADR 0064) with those a finished point used."""
    entry = entry if isinstance(entry, Mapping) else {}
    old = {k: v.get("sha256") for k, v in entry.items() if isinstance(v, Mapping)}
    return [
        change
        for label, sha256 in now.items()
        for change in _change(f"the data file of coupling {label}", old.get(label), sha256)
    ]
