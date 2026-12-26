"""The materials of the library that a model can use: those the check of Omphys would find.

They are the files of ``materials/`` and ``data/materials/`` beside the model and in the current
folder, then those that come with Omphys (``material_search_folders`` of
``omphys.interfaces.api``). Each value there has its reference.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError


@dataclass(frozen=True, slots=True)
class LibraryMaterial:
    """A material of the library.

    Parameters
    ----------
    id : str
        What a model writes in ``library`` (``metals/copper``).
    name : str
        Its name.
    description : str
        What it is.
    properties : tuple of (str, str, str)
        The name of each property, its value and the key of its reference.
    references : tuple of (str, str)
        The key and the citation of each source.
    """

    id: str
    name: str
    description: str
    properties: tuple[tuple[str, str, str], ...]
    references: tuple[tuple[str, str], ...]

    def details(self) -> str:
        """Return what the file says of the material, as text."""
        values = [f"{name}: {value}  [{source}]" for name, value, source in self.properties]
        sources = [f"[{key}] {text}" for key, text in self.references]
        return "\n".join((self.description, "", *values, "", *sources)).strip()


def library_folders(base_folder: Path) -> tuple[Path, ...]:
    """Return the folders where a model's library materials are looked up, in order."""
    from omphys.interfaces.api import material_search_folders

    folders = material_search_folders(base_folder)
    return tuple(dict.fromkeys(folder.resolve() for folder in folders))


def library_materials(base_folder: Path) -> tuple[LibraryMaterial, ...]:
    """Read the materials a model in a folder can use; a file that is not one is left out.

    As in the check, the first file of a name decides: one that cannot be read hides those of the
    same name in the folders after it.
    """
    seen: set[str] = set()
    found: dict[str, LibraryMaterial] = {}
    for folder in library_folders(base_folder):
        for file in sorted(folder.rglob("*.yaml")) if folder.is_dir() else ():
            name = file.relative_to(folder).with_suffix("").as_posix()
            if name in seen or file.name.startswith("_"):
                continue
            seen.add(name)
            material = _read(file, name)
            if material is not None:
                found[name] = material
    return tuple(found[name] for name in sorted(found))


def _read(file: Path, name: str) -> LibraryMaterial | None:
    try:
        data = YAML(typ="safe", pure=True).load(file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, YAMLError):
        return None
    if not isinstance(data, Mapping) or data.get("id") != name:
        return None
    properties = _map(data.get("properties"))
    references = _map(data.get("references"))
    return LibraryMaterial(
        name,
        str(data.get("name") or name),
        " ".join(str(data.get("description") or "").split()),
        tuple((str(key), *_value(value)) for key, value in properties.items()),
        tuple(
            (str(key), " ".join(str(_map(value).get("citation", "")).split()))
            for key, value in references.items()
        ),
    )


def _value(value: Any) -> tuple[str, str]:
    """Say the value of a property in a few words, and its reference."""
    if not isinstance(value, Mapping):
        return str(value), ""
    given = value.get("value")
    if given is None:
        given = next((f"({key})" for key in ("table", "expression") if key in value), "")
    return str(given), str(value.get("reference", ""))


def _map(value: Any) -> Mapping[Any, Any]:
    return value if isinstance(value, Mapping) else {}
