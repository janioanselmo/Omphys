"""Build a model's geometry preview in a process of its own and write it as JSON.

``python -m omphys_gui.model.preview_job model.yaml preview.json``: runs ``api.preview`` (Gmsh,
no FEM engine) and, for a CAD or STL source, ``api.cad_entities`` for the selector check, and
writes one JSON object: ``version``, ``problems`` (message, location, line), ``preview`` (the
fields of ``GeometryPreview``, or ``null``), ``geometry_only``, ``inventory``, ``space``,
``source_kind``, ``primitive``, ``report`` (the cells) and ``touching`` (pairs of regions that
touch and have no interface, each with its cells). A model that does not validate yet is
previewed from its ``geometry`` and ``mesh`` alone (``api.preview(..., geometry_only=True)``,
ADR 0036 addendum of 2026-12-13): ``geometry_only`` is then ``true`` and ``problems`` are those
of the geometry.
With ``--mesh`` after the language the preview is the mesh that a run would have (ADR 0075). If the
sizes ask for more than ``MANY_CELLS`` it is not made, and only ``report`` tells how many;
``--many`` makes it anyway.
The GUI runs it as a separate process (:func:`omphys_gui.model.geometry.run_preview`): Gmsh
starts only in a main thread, and its crashes stay out of the GUI.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from itertools import combinations
from pathlib import Path
from typing import Any

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.geometry import add_interfaces, declared, source_kind, write_beside
from omphys_gui.model.language import tr, use
from omphys_gui.model.meshing import MeshFacts

FORMAT_VERSION = 1


def touching(document: ModelDocument, folder: Path, cells: Sequence[Any]) -> list[Any]:
    """Return the pairs of regions that touch and have no interface, with their cells.

    The geometry is previewed once more with an interface declared for each such pair: the
    ones that get faces are the regions that touch, found with the solver's own rule.

    Parameters
    ----------
    document : ModelDocument
        The model.
    folder : Path
        Its folder.
    cells : sequence
        The cells of the preview shown, which the numbers returned are of.
    """
    from omphys.interfaces import api

    regions = declared(document, "regions")
    known = document.value(("geometry", "interfaces"))
    pairs = {
        frozenset(map(str, item.get("between") or ()))
        for item in (known.values() if isinstance(known, Mapping) else ())
        if isinstance(item, Mapping)
    }
    missing = {
        f"omphys_touching_{i}": pair
        for i, pair in enumerate(combinations(regions, 2))
        if frozenset(pair) not in pairs
    }
    if not missing:
        return []
    probe = ModelDocument(document.text)
    add_interfaces(probe, tuple(missing.items()))
    file = write_beside(probe.text, folder)
    try:
        shown = api.preview(file, geometry_only=True).preview
    finally:
        file.unlink(missing_ok=True)
    if shown is None:
        return []
    same = list(map(tuple, shown.cells)) == list(map(tuple, cells))
    found = []
    for name, pair in missing.items():
        tag = shown.interface_tags[name]
        faces = [i for i, t in enumerate(shown.interface) if t == tag]
        if faces:
            found.append([list(pair), faces if same else []])
    return found


def preview_data(model: Path, *, mesh: bool = False, many: bool = False) -> dict[str, Any]:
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
        "touching": [],
        "report": {},
        "space": str(document.value(("geometry", "space")) or ""),
        "source_kind": kind,
        "primitive": str(source.get("primitive", "")) if isinstance(source, Mapping) else "",
    }
    report = api.preview(model)
    if report.preview is None and not report.validation.ok:  # a model being written
        report = api.preview(model, geometry_only=True)
        data["geometry_only"] = True
    if report.preview is not None:
        data["report"] = _cells(report.preview.report, "estimated_cells")
        if mesh:
            if MeshFacts.read(data["report"]).many and not many:
                return data
            report = api.preview(model, geometry_only=data["geometry_only"], full_mesh=True)
            if report.preview is not None:
                data["report"] |= _cells(report.preview.report, "level", "mesh")
                data["is_mesh"] = True
    data["problems"] = [
        {"message": p.message, "location": list(p.location), "line": p.line}
        for p in report.problems
    ]
    shown = report.preview
    if shown is None:
        return data
    data["problems"] += [  # with a preview, these show as warnings
        {"message": w.message, "location": list(w.location), "line": w.line}
        for w in report.validation.warnings
        if w.location[:1] == ("geometry",)
    ]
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
        "faces": [
            {
                "entity": face.entity,
                "sides": list(face.sides),
                "partial": list(face.partial),
                "joint": face.joint,
                "regions": list(face.regions),
            }
            for face in shown.faces
        ],
        "unused": {name: list(entities) for name, entities in shown.unused.items()},
    }
    try:
        data["touching"] = touching(document, model.parent, shown.cells)
    except Exception as error:  # noqa: BLE001 (the preview stands without it)
        data["problems"].append(
            {"message": tr("Regions that touch: {0}").format(error), "location": []}
        )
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
                data["problems"].append(
                    {"message": tr("CAD inventory: {0}").format(error), "location": []}
                )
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


def _cells(report: Mapping[str, Any], *keys: str) -> dict[str, Any]:
    """Return parts of a report: the level of the shape alone is not that of the model."""
    return {key: report[key] for key in keys if key in report}


def main(argv: Sequence[str] | None = None) -> int:
    """Write the preview of ``argv[0]`` to ``argv[1]``; return 0 (problems are in the file)."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    options = {argument for argument in arguments if argument in ("--mesh", "--many")}
    arguments = [argument for argument in arguments if argument not in options]
    if len(arguments) not in (2, 3):
        usage = (
            "python -m omphys_gui.model.preview_job model.yaml out.json [language] "
            "[--mesh [--many]]"
        )
        print(f"usage: {usage}", file=sys.stderr)
        return 2
    if arguments[2:]:
        use(arguments[2])
    model, output = Path(arguments[0]), Path(arguments[1])
    try:
        data = preview_data(model, mesh="--mesh" in options, many="--many" in options)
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
