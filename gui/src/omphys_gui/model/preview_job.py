"""Build a model's geometry preview in a process of its own and write it as JSON.

``python -m omphys_gui.model.preview_job model.yaml preview.json``: runs ``api.preview`` (Gmsh,
no FEM engine) and, for a CAD or STL source, ``api.cad_entities`` for the selector check, and
writes one JSON object: ``version``, ``problems`` (message, location, line), ``preview`` (the
fields of ``GeometryPreview``, or ``null``), ``geometry_only``, ``inventory``, ``space``,
``source_kind`` and ``primitive``. A model that does not validate yet is previewed from its
``geometry`` and ``mesh`` alone (``api.preview(..., geometry_only=True)``, ADR 0036 addendum of
2026-12-13): ``geometry_only`` is then ``true`` and ``problems`` are those of the geometry.
The GUI runs it as a separate process (:func:`omphys_gui.model.geometry.run_preview`): Gmsh
starts only in a main thread, and its crashes stay out of the GUI.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.geometry import source_kind

FORMAT_VERSION = 1


def preview_data(model: Path) -> dict[str, Any]:
    """Return what the preview process writes for ``model``."""
    from omphys.interfaces import api

    document = ModelDocument.open(model)
    source = document.value(("geometry", "source"))
    kind = source_kind(source)
    data: dict[str, Any] = {
        "version": FORMAT_VERSION,
        "problems": [],
        "preview": None,
        "geometry_only": False,
        "inventory": [],
        "space": str(document.value(("geometry", "space")) or ""),
        "source_kind": kind,
        "primitive": str(source.get("primitive", "")) if isinstance(source, Mapping) else "",
    }
    report = api.preview(model)
    if report.preview is None and not report.validation.ok:  # a model being written
        report = api.preview(model, geometry_only=True)
        data["geometry_only"] = True
    data["problems"] = [
        {"message": p.message, "location": list(p.location), "line": p.line}
        for p in report.problems
    ]
    shown = report.preview
    if shown is None:
        return data
    data["preview"] = {
        "dimension": shown.dimension,
        "points": [list(p) for p in shown.points],
        "cells": [list(c) for c in shown.cells],
        "cell_dimension": list(shown.cell_dimension),
        "entity": list(shown.entity),
        "region": list(shown.region),
        "boundary": list(shown.boundary),
        "interface": list(shown.interface),
        "region_tags": dict(shown.region_tags),
        "boundary_tags": dict(shown.boundary_tags),
        "interface_tags": dict(shown.interface_tags),
    }
    if kind in ("cad", "stl") and isinstance(source, Mapping):
        cad = source.get("cad")
        file = cad if isinstance(cad, str) else None
        if isinstance(cad, Sequence) and not isinstance(cad, str) and len(cad) == 1:
            file = str(cad[0])
        if file is not None:
            unit = source.get("unit")
            try:
                entities = api.cad_entities(model.parent / file, str(unit) if unit else None)
            except Exception as error:  # noqa: BLE001 (the preview stands without it)
                data["problems"].append({"message": f"CAD inventory: {error}", "location": []})
            else:
                data["inventory"] = [
                    {
                        "dim": e.dim,
                        "tag": e.tag,
                        "name": e.name,
                        "low": list(e.low),
                        "high": list(e.high),
                        "between": list(e.between),
                    }
                    for e in entities
                ]
    return data


def main(argv: Sequence[str] | None = None) -> int:
    """Write the preview of ``argv[0]`` to ``argv[1]``; return 0 (problems are in the file)."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    if len(arguments) != 2:
        print("usage: python -m omphys_gui.model.preview_job model.yaml out.json", file=sys.stderr)
        return 2
    model, output = Path(arguments[0]), Path(arguments[1])
    try:
        data = preview_data(model)
    except Exception as error:  # noqa: BLE001 (reported to the GUI, not raised)
        data = {
            "version": FORMAT_VERSION,
            "problems": [{"message": f"{type(error).__name__}: {error}", "location": []}],
            "preview": None,
        }
    output.write_text(json.dumps(data), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
