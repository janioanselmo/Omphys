"""What the *Omphys physics* and the solver objects offer, per physics type (ADR 0039).

The settings come from ``physics_catalog.json``, written by
``scripts/freecad_catalog.py`` from what the Omphys modules declare (the complete
model schema, ``api.model_schema(modules=True)``, and the ``pde`` module's
coefficient tables): the add-on never imports Omphys, so it reads that file.
A test regenerates it and fails when it is out of date.

Each setting becomes one FreeCAD property of the object (``BloodDensity``) and
one key of the model file (``blood_density``), placed by its ``place``:

- ``parameter``: ``physics.<label>.parameters`` (a value with its unit);
- ``option``: ``physics.<label>.options`` (one of ``choices``);
- ``material``: ``materials.<name>.properties`` of every material, unless the
  material card has the key (``blood_perfusion_rate`` or ``BloodPerfusionRate``);
- ``source``: one source of type ``source`` on the physics' regions;
- ``equation`` and ``coefficient``: the ``equation`` block of a ``pde``.

The options of a physics made from FEM constraints (``solid_mechanics``) are properties of
the solver object instead; ``solver_catalog.json`` holds them, written the same way by the
add-on's ``scripts/solver_catalog.py`` (:func:`solver_options`).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

CATALOG_FILE = Path(__file__).with_name("physics_catalog.json")
"""The generated catalog, next to this module."""

SOLVER_CATALOG_FILE = Path(__file__).with_name("solver_catalog.json")
"""The generated catalog of the solver object's module options."""


@dataclass(frozen=True, slots=True)
class Setting:
    """One setting of a physics: an Omphys key and the FreeCAD property that holds it.

    Parameters
    ----------
    key : str
        Key in the model file (``blood_density``).
    property : str
        FreeCAD property name (``BloodDensity``).
    place : str
        ``parameter``, ``option``, ``material``, ``source``, ``equation`` or ``coefficient``.
    unit : str, optional
        Unit Omphys expects (``kg/m**3``); for a ``pde`` coefficient, its rule
        (``source_unit * m**2 / unit``).
    description : str, optional
        One line, shown as the property's tooltip.
    required : bool, optional
        Whether the model needs it.
    choices : tuple of str, optional
        The values of an option or of the ``form``.
    default : str, optional
        The value a new object starts with.
    source : str, optional
        The source type a ``source`` setting writes.
    shape : str, optional
        ``scalar``, ``vector`` or ``tensor`` (``pde`` coefficients).
    forms : tuple of str, optional
        The ``pde`` forms a coefficient belongs to.
    """

    key: str
    property: str
    place: str
    unit: str = ""
    description: str = ""
    required: bool = False
    choices: tuple[str, ...] = ()
    default: str = ""
    source: str = ""
    shape: str = "scalar"
    forms: tuple[str, ...] = ()


@cache
def _load(file: Path = CATALOG_FILE) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(file.read_text(encoding="utf-8"))
    return dict(data["physics"])


def physics_types() -> tuple[str, ...]:
    """Physics types the *Omphys physics* object offers (``bioheat``, ``pde``)."""
    return tuple(_load())


def module_of(physics: str) -> str:
    """Return the Omphys module that publishes a physics type (``bioheat`` -> ``bio``)."""
    return str(_load()[physics]["module"])


def settings(physics: str) -> tuple[Setting, ...]:
    """Return the settings of a physics type, in catalog order."""
    return _settings(_load()[physics])


def solver_options(physics: str) -> tuple[Setting, ...]:
    """Return the options of a physics type the solver object offers, in catalog order."""
    return _settings(_load(SOLVER_CATALOG_FILE)[physics])


def _settings(entry: dict[str, Any]) -> tuple[Setting, ...]:
    return tuple(
        Setting(
            key=str(item["key"]),
            property=str(item["property"]),
            place=str(item["place"]),
            unit=str(item.get("unit", "")),
            description=str(item.get("description", "")),
            required=bool(item.get("required", False)),
            choices=tuple(str(c) for c in item.get("choices", ())),
            default=str(item.get("default", "")),
            source=str(item.get("source", "")),
            shape=str(item.get("shape", "scalar")),
            forms=tuple(str(f) for f in item.get("forms", ())),
        )
        for item in entry["settings"]
    )


__all__ = [
    "CATALOG_FILE",
    "SOLVER_CATALOG_FILE",
    "Setting",
    "module_of",
    "physics_types",
    "settings",
    "solver_options",
]
