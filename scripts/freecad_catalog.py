"""Generate the FreeCAD add-on's physics catalog from what the Omphys modules declare (ADR 0039).

The add-on never imports Omphys (FreeCAD's Python is older), so the properties of
its *Omphys physics* object come from a JSON file shipped with it,
``integrations/freecad_workbench/omphys_freecad/physics_catalog.json``, written here
from the complete model schema (``api.model_schema(modules=True)``, ADR 0036) for
``bioheat`` and from the ``pde`` module's coefficient tables (its ``equation`` block is
configured by the model, so the schema leaves it open). The options of a physics made from
FEM constraints (``solid_mechanics``) go under ``solver``: they are properties of the add-on's
solver object.

Usage (from the repository root)::

    uv run python scripts/freecad_catalog.py           # write the catalog
    uv run python scripts/freecad_catalog.py --check   # exit 1 if it is out of date
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "integrations" / "freecad_workbench" / "omphys_freecad" / "physics_catalog.json"

MODULES = {"bioheat": "bio", "pde": "pde"}
"""Physics type of each module the add-on offers through its *Omphys physics* object."""

BASE = {"bioheat": "heat_transfer"}
"""Physics whose FEM constraints and material card keys the add-on already translates."""


SOLVER_OPTIONS = ("solid_mechanics",)
"""Physics made from FEM constraints whose options are properties of the solver object."""


def camel(key: str) -> str:
    """FreeCAD property name of an Omphys key: ``blood_density`` -> ``BloodDensity``."""
    return "".join(part[:1].upper() + part[1:] for part in key.split("_"))


def _physics_entry(schema: dict[str, Any], physics: str) -> dict[str, Any]:
    for entry in schema["$defs"]["PhysicsDoc"]["allOf"]:
        if entry["if"]["properties"]["type"]["const"] == physics:
            then: dict[str, Any] = entry["then"]["properties"]
            return then
    msg = f"the schema has no physics {physics!r}: is its module installed?"
    raise LookupError(msg)


def _setting(key: str, place: str, **given: Any) -> dict[str, Any]:
    setting = {"key": key, "property": camel(key), "place": place}
    setting.update({name: value for name, value in given.items() if value not in ("", None)})
    return setting


def schema_settings(schema: dict[str, Any], physics: str) -> list[dict[str, Any]]:
    """Return the settings of a declared physics: parameters, options, tissue, sources."""
    entry = _physics_entry(schema, physics)
    base = _physics_entry(schema, BASE[physics]) if physics in BASE else {}
    settings: list[dict[str, Any]] = []
    block = entry.get("parameters", {})
    for key, spec in block.get("properties", {}).items():
        settings.append(
            _setting(
                key,
                "parameter",
                unit=spec.get("x-omphys-unit", ""),
                required=key in block.get("required", ()),
                description=spec.get("description", ""),
            )
        )
    base_options = set(base.get("options", {}).get("properties", {}))
    for key, spec in entry.get("options", {}).get("properties", {}).items():
        if key in base_options:
            continue
        settings.append(
            _setting(
                key,
                "option",
                choices=list(spec["enum"]),
                default=spec.get("default", spec["enum"][0]),
                description=spec.get("description", ""),
            )
        )
    materials = schema["$defs"]["MaterialDoc"]["properties"]["properties"]["properties"]
    for key, spec in sorted(materials.items()):
        needed = spec.get("x-omphys-needed-by", {})
        if physics not in needed or BASE.get(physics) in needed:
            continue
        settings.append(
            _setting(
                key,
                "material",
                unit=spec.get("x-omphys-unit", ""),
                required=needed[physics] == "always",
                description=spec.get("description", ""),
            )
        )
    prefix = f"Source.{physics}."
    known = {name.split(".")[-1] for name in schema["$defs"] if name.startswith("Source.")}
    base_sources = {
        name.split(".")[-1]
        for name in schema["$defs"]
        if name.startswith(f"Source.{BASE.get(physics)}.")
    }
    for name in sorted(n for n in schema["$defs"] if n.startswith(prefix)):
        source = name[len(prefix) :]
        if source in base_sources or source not in known:
            continue
        spec = schema["$defs"][name]
        for key, parameter in spec["properties"].items():
            if key in ("type", "regions"):
                continue
            settings.append(
                _setting(
                    key,
                    "source",
                    source=source,
                    unit=parameter.get("x-omphys-unit", ""),
                    description=spec.get("description", ""),
                )
            )
    return settings


def pde_settings() -> list[dict[str, Any]]:
    """Return the settings of ``pde``: the equation block and every coefficient."""
    from omphys_pde.domain import coefficient_form as pde

    settings = [
        _setting(
            "form",
            "equation",
            choices=list(pde.FORMS),
            default=pde.FORMS[0],
            description="coefficient: the coefficient form; general: flux and source "
            "written directly; weak: the weak form's terms (ADR 0026).",
        ),
        _setting("field", "equation", default="u", description="Name of the unknown, [u]."),
        _setting("unit", "equation", default="1", description="Unit of the field, [u]."),
        _setting(
            "source_unit",
            "equation",
            default="1",
            description="Unit of every term of the equation, [f].",
        ),
    ]
    forms: dict[str, list[str]] = {}
    first: dict[str, Any] = {}
    for form, table in pde.TABLES.items():
        for name, coefficient in table.items():
            forms.setdefault(name, []).append(form)
            first.setdefault(name, coefficient)
    for name, coefficient in first.items():
        settings.append(
            _setting(
                name,
                "coefficient",
                unit=coefficient.formula,
                shape=coefficient.shape,
                forms=forms[name],
                description=f"{coefficient.symbol}: {coefficient.description}",
            )
        )
    weak = getattr(pde, "WEAK", None)
    if weak is not None and "weak" in pde.FORMS:
        settings.append(
            _setting(
                "weak",
                "weak",
                unit=weak.formula,
                shape="scalar",
                forms=["weak"],
                description=f"{weak.symbol}: {weak.description} Expressions of the field and "
                "test(field), e.g. -D*inner(grad(u), grad(test(u))); a list sums them.",
            )
        )
    return settings


def build() -> dict[str, Any]:
    """Return the catalog: per physics type, its module and settings; and the solver's options."""
    from omphys.interfaces.api import model_schema

    schema = model_schema(modules=True)
    physics: dict[str, Any] = {
        "bioheat": {"module": MODULES["bioheat"], "settings": schema_settings(schema, "bioheat")},
        "pde": {"module": MODULES["pde"], "settings": pde_settings()},
    }
    return {
        "comment": "Generated by scripts/freecad_catalog.py from the Omphys modules; do not edit.",
        "physics": physics,
        "solver": {
            kind: [s for s in schema_settings(schema, kind) if s["place"] == "option"]
            for kind in SOLVER_OPTIONS
        },
    }


def render(catalog: dict[str, Any]) -> str:
    """Return the catalog as the JSON text written to the file."""
    return json.dumps(catalog, indent=1, ensure_ascii=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Write the catalog, or with ``--check`` tell whether the file is up to date."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if out of date")
    arguments = parser.parse_args(argv)
    text = render(build())
    if arguments.check:
        current = CATALOG.read_text(encoding="utf-8") if CATALOG.is_file() else ""
        if current != text:
            print(f"{CATALOG} is out of date: run scripts/freecad_catalog.py", file=sys.stderr)
            return 1
        return 0
    CATALOG.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {CATALOG}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
