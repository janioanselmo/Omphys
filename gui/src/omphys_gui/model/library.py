"""The materials of the library that a model can use: those the check of Omphys would find.

They are the files of ``materials/`` and ``data/materials/`` beside the model and in the current
folder, then those that come with Omphys (``material_search_folders`` of
``omphys.interfaces.api``). Each value there has its reference.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from omphys_gui.model.document import read_yaml
from omphys_gui.model.forms import FieldKind, FieldSpec, FormSpec
from omphys_gui.model.language import later, tr
from omphys_gui.model.library_names import GROUPS, PROPERTY_TITLES
from omphys_gui.model.search import matches
from omphys_gui.model.titles import in_words, plain_letters
from omphys_gui.model.units import convert, split_quantity, unit_sign

_USES = (
    (later("Heat"), ("thermal_conductivity", "density", "heat_capacity")),
    (later("Flow"), ("dynamic_viscosity", "density")),
    (later("Stress"), ("youngs_modulus", "poissons_ratio")),
    (later("Electricity"), ("electrical_conductivity",)),
)
"""What a material serves for, with the properties each use needs."""

_ROOM, _NEAR = 293.15, 10.0
"""Where the check reads a table in the temperature, in K, and how far out of it (ADR 0094)."""

_ID = re.compile(r"[\w-]+(/[\w-]+)*")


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
    varying : frozenset of str
        The properties that need something the model calculates: an expression, or a table with no
        value at 20 degC, which is where a model without a temperature reads it (ADR 0094).
    """

    id: str
    name: str
    description: str
    properties: tuple[tuple[str, str, str], ...]
    references: tuple[tuple[str, str], ...]
    varying: frozenset[str] = frozenset()

    @property
    def title(self) -> str:
        """Its name in the language of the window; one of the user stays as it is written."""
        return tr(self.name)

    @property
    def folder(self) -> str:
        """The folder of the library it is in (``metals``)."""
        return self.id.split("/")[0] if "/" in self.id else ""

    @property
    def group(self) -> str:
        """The subject it is listed under."""
        return tr(GROUPS.get(self.folder, in_words(self.folder)))

    @property
    def uses(self) -> str:
        """What it has the properties for, in a few words (``Heat, Stress``)."""
        has = {name for name, _, _ in self.properties}
        found = [tr(use) for use, needs in _USES if has.issuperset(needs)]
        if "thermal_conductivity" in has and not has.issuperset(_USES[0][1]):
            found.insert(0, tr("Stationary heat"))
        return ", ".join(found)

    def details(self) -> str:
        """Return what the file says of the material, as text."""
        uses = tr("For {0}").format(self.uses) if self.uses else ""
        values = [
            f"{property_title(name)}: {unit_sign(value)}  [{source}]"
            for name, value, source in self.properties
        ]
        sources = [f"[{key}] {text}" for key, text in self.references]
        return "\n".join((self.description, uses, "", *values, "", *sources)).strip()


def property_title(name: str) -> str:
    """Return the name of a property in words, in the language of the window."""
    return tr(PROPERTY_TITLES.get(name, in_words(name)))


def in_groups(materials: Sequence[LibraryMaterial]) -> tuple[LibraryMaterial, ...]:
    """Return the materials by subject, in the order of the list, and by name inside each one.

    The folders of the user come first: they are not in the library of Omphys.
    """
    order = {folder: place for place, folder in enumerate(GROUPS)}
    return tuple(
        sorted(materials, key=lambda m: (order.get(m.folder, -1), m.group, plain_letters(m.title)))
    )


def search_materials(
    materials: Sequence[LibraryMaterial], text: str
) -> tuple[LibraryMaterial, ...]:
    """Return the materials with every word of a text, in the order given.

    A word is looked for at the start of the words of the name, in English and in the language of
    the window, of the subject, of the file's name and of the description. Capitals and accents
    make no difference.
    """
    return tuple(
        material
        for material in materials
        if matches(
            " ".join(
                (
                    material.name,
                    material.title,
                    material.id,
                    GROUPS.get(material.folder, ""),
                    material.group,
                    material.description,
                )
            ),
            text,
        )
    )


def that_have(
    materials: Sequence[LibraryMaterial], properties: Collection[str]
) -> tuple[LibraryMaterial, ...]:
    """Return the materials with every property of some; all of them if none has."""
    found = tuple(m for m in materials if {name for name, _, _ in m.properties} >= {*properties})
    return found or tuple(materials)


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


def library_material(base_folder: Path, name: str) -> LibraryMaterial | None:
    """Return the material that a model in a folder gets by an id; ``None`` when there is none."""
    for folder in library_folders(base_folder) if _ID.fullmatch(name) else ():
        file = folder / f"{name}.yaml"
        if file.is_file():
            return _read(file, name)
    return None


def with_library(spec: FormSpec, material: LibraryMaterial | None) -> FormSpec:
    """Return the form of a material of the library: what is over it says which one it is.

    Its empty properties show the values of the library.
    """
    values = {name: value for name, value, _ in material.properties} if material else {}

    def shown(field: FieldSpec) -> FieldSpec:
        if field.kind is FieldKind.GROUP:
            return replace(field, fields=tuple(map(shown, field.fields)))
        inside = field.path[len(spec.path) : -1] == ("properties",)
        return replace(field, given=values.get(field.key, "")) if inside else field

    kept = (f for f in spec.fields if f.path[len(spec.path) :] not in (("library",), ("name",)))
    return replace(spec, fields=tuple(map(shown, kept)))


def _read(file: Path, name: str) -> LibraryMaterial | None:
    try:
        text = file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    data = read_yaml(text, YAML(typ="safe", pure=True).load)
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
        frozenset(str(name) for name, value in properties.items() if _varies(_map(value))),
    )


def _varies(given: Mapping[Any, Any]) -> bool:
    """Say whether a property has no value in a model that calculates no temperature."""
    if "expression" in given:
        return True
    if "table" not in given:
        return False
    points = _map(given["table"]).get("temperature")
    ends = [_kelvin(points[end]) for end in (0, -1)] if isinstance(points, list) and points else []
    if not ends or None in ends:
        return True
    low, high = (float(end) for end in ends if end is not None)
    return not low - _NEAR <= _ROOM <= high + _NEAR


def _kelvin(point: Any) -> str | None:
    parts = split_quantity(point)
    return convert(parts.number, parts.unit, "K") if parts else None


def _value(value: Any) -> tuple[str, str]:
    """Say the value of a property in a few words, and its reference."""
    if not isinstance(value, Mapping):
        return str(value), ""
    given = value.get("value")
    if given is None:
        given = _ends(value.get("table"))
    if given is None:
        given = next((f"({key})" for key in ("table", "expression") if key in value), "")
    return str(given), str(value.get("reference", ""))


def _ends(table: Any) -> str | None:
    """Say the first and the last value of a table and where they are, or ``None``."""
    columns = {key: column for key, column in _map(table).items() if isinstance(column, list)}
    values = columns.pop("value", None)
    if not values or len(columns) != 1:
        return None
    (at,) = columns.values()
    if not at:
        return None
    return tr("{0} to {1}, from {2} to {3}").format(values[0], values[-1], at[0], at[-1])


def _map(value: Any) -> Mapping[Any, Any]:
    return value if isinstance(value, Mapping) else {}
